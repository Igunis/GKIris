"""Static HTML/CSV/JSON view of separate build, device, prediction and observation axes."""
from __future__ import annotations

import csv
import errno
import html
import json
import re
from collections import Counter
from pathlib import Path, PurePosixPath

import ijson

from .model import SCHEMA, digest, identity, read_json, supports_schema, write_json
from .probe import read_catalog

OBSERVATION_STATES = {"SUCCESS", "FAILURE", "TIMEOUT", "SKIPPED", "TOOL_ERROR"}
PREDICTION_STATES = {"ALLOW_IN_MODEL", "DENY_IN_MODEL", "UNKNOWN", "ANALYSIS_ERROR"}
RAW_LIMIT = 16 * 1024 * 1024


def _selected_analysis(path, target_ids):
    if not path or not target_ids:
        return {}
    metadata = {}
    with Path(path).open("rb") as stream:
        for prefix, event, value in ijson.parse(stream):
            if prefix in {"schema", "kind"} and event == "string":
                metadata[prefix] = value
            if len(metadata) == 2:
                break
    if not supports_schema(metadata.get("schema")) or metadata.get("kind") != "analysis":
        raise ValueError("Expected analysis input with the current schema")
    selected = {}
    for collection in ("interfaces", "syscalls"):
        with Path(path).open("rb") as stream:
            for item in ijson.items(stream, collection + ".item"):
                if item.get("id") not in target_ids:
                    continue
                if collection == "interfaces":
                    selected[item["id"]] = {
                        "kind": "interface", "family": item.get("family"),
                        "operation": item.get("operation"), "source": item.get("source"),
                        "source_build_state": item.get("build", {}).get("state", "UNKNOWN"),
                        "registration_state": item.get("registration_state", "UNKNOWN"),
                        "configs": item.get("configs", []),
                    }
                else:
                    selected[item["id"]] = {
                        "kind": "syscall", "abi": item.get("abi"),
                        "entry": item.get("entry"),
                        "source": item.get("source"), "source_build_state": item.get("state", "UNKNOWN"),
                        "registration_state": "NOT_APPLICABLE", "configs": [],
                    }
    return selected


def _raw_evidence(run_path, command, probe_id, observation_status):
    if command is None:
        return {"state": "MISSING_COMMAND", "streams": {}}
    command_number = re.fullmatch(r"command-([0-9]{5})", str(command.get("id")))
    if (command_number is None or command.get("key") != "probe:" + probe_id or
            (observation_status in {"SUCCESS", "FAILURE"} and command.get("status") != "OK")):
        return {"state": "COMMAND_MISMATCH", "streams": {}}
    root = Path(run_path).parent.resolve()
    streams = {}
    for name in ("stdout", "stderr"):
        record = command.get(name)
        if not isinstance(record, dict):
            streams[name] = {"state": "INVALID_RECORD"}
            continue
        value, expected_hash, expected_size = (record.get(key) for key in ("path", "sha256", "size"))
        if (not isinstance(value, str) or not value or "\\" in value or
                not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_hash) or
                type(expected_size) is not int or not 0 <= expected_size <= RAW_LIMIT):
            streams[name] = {"state": "INVALID_RECORD", "path": value}
            continue
        relative = PurePosixPath(value)
        if (relative.is_absolute() or relative.as_posix() != value or
                value != f"raw/{command_number[1]}.{name}"):
            streams[name] = {"state": "INVALID_PATH", "path": value}
            continue
        path = root
        try:
            for part in relative.parts:
                path = path / part
                if path.is_symlink():
                    raise ValueError("Symlink in raw evidence path")
            actual_size = path.stat().st_size
            if not path.is_file():
                streams[name] = {"state": "INVALID_PATH", "path": value}
            elif actual_size != expected_size or digest(path) != expected_hash:
                streams[name] = {"state": "MISMATCH", "path": value}
            else:
                streams[name] = {"state": "VERIFIED", "path": value}
        except FileNotFoundError:
            streams[name] = {"state": "MISSING", "path": value}
        except ValueError:
            streams[name] = {"state": "INVALID_PATH", "path": value}
        except OSError:
            streams[name] = {"state": "UNREADABLE", "path": value}
    states = {item["state"] for item in streams.values()}
    return {"state": "VERIFIED" if states == {"VERIFIED"} else
            next(state for state in ("INVALID_RECORD", "INVALID_PATH", "MISSING",
                                      "UNREADABLE", "MISMATCH") if state in states),
            "streams": streams}


def _comparison(prediction, observation, *, state_changed=False, raw_evidence=None):
    if state_changed:
        return "UNCOMPARABLE_STATE_CHANGED"
    if observation.get("subject_match") != "MATCHED":
        return "UNCOMPARABLE_SUBJECT"
    state = prediction.get("state", "UNKNOWN")
    observed = observation["status"]
    if observed in {"SUCCESS", "FAILURE"} and raw_evidence != "VERIFIED":
        return "UNCOMPARABLE_RAW_EVIDENCE"
    if state in {"ALLOW_IN_MODEL", "DENY_IN_MODEL"}:
        if observed == "SUCCESS":
            return "AGREES_WITH_MODEL" if state == "ALLOW_IN_MODEL" else "DISAGREEMENT_CANDIDATE"
        if observed == "FAILURE":
            actual_errno = (observation.get("result") or {}).get("errno")
            if actual_errno not in {errno.EACCES, errno.EPERM}:
                return "UNCOMPARABLE_FAILURE_ERRNO"
            return "AGREES_WITH_MODEL" if state == "DENY_IN_MODEL" else "DISAGREEMENT_CANDIDATE"
    return "UNCOMPARABLE"


def _compatible_target(operation, target):
    if not target:
        return False
    if operation["kind"] == "openat":
        return target["kind"] == "interface" and target.get("operation") == "open"
    if operation["kind"] == "getpid":
        return (target["kind"] == "syscall" and
                (target.get("entry") or "").split("_")[-1] == "getpid")
    return False


def _running_binary_links(analysis_path, build_path, vmlinux_path, linkage_path,
                          syscall_link_path, snapshot, run, target_ids):
    if not linkage_path and not syscall_link_path:
        return {}, {}
    if not all((analysis_path, build_path, vmlinux_path)):
        raise ValueError("Binary linkage needs analysis, build and vmlinux inputs")
    from .build_match import verify_build_match
    matched = verify_build_match(build_path, vmlinux_path, snapshot)
    if run.get("build_match") != matched["state"] or run.get("build_match_evidence") != matched:
        raise ValueError("Run build-match evidence differs from current inputs")
    analysis_sha, build_sha = digest(Path(analysis_path)), digest(Path(build_path))
    build = read_json(build_path, "build")
    system_maps = [item for item in build.get("artifacts", [])
                   if Path(item.get("path", "")).name == "System.map" and item.get("exists")]
    links = {}
    inputs = {"build": {"path": str(Path(build_path).resolve()), "sha256": build_sha},
              "vmlinux": {"path": str(Path(vmlinux_path).resolve()),
                           "sha256": matched["vmlinux_sha256"]}}
    if linkage_path:
        from .linkage import _build_attestation
        linkage = read_json(linkage_path, "linkage")
        recorded = linkage.get("inputs", {})
        attestation = recorded.get("build_evidence", {})
        evidence_path = attestation.get("path")
        if (recorded.get("analysis", {}).get("sha256") != analysis_sha or
                recorded.get("build", {}).get("sha256") != build_sha or
                attestation.get("state") != "BUILD_INVOCATION_AND_INPUT_HASHES_MATCHED" or
                not isinstance(evidence_path, str) or
                _build_attestation(build, Path(evidence_path)) != attestation or
                len(system_maps) != 1 or
                digest(Path(system_maps[0]["path"])) != system_maps[0]["sha256"]):
            raise ValueError("Module/inventory linkage provenance differs")
        selected = {}
        for item in linkage["interface_links"]:
            if item.get("interface_id") in target_ids:
                selected.setdefault(item["interface_id"], []).append(item)
        for target_id, rows in selected.items():
            if len(rows) != 1:
                continue
            row = rows[0]
            if (row.get("membership_state") == "BUILTIN_COMPILE_CONTEXT" and
                    row.get("build_status") == "BUILTIN_LINKED" and
                    row.get("builtin_handler_symbol", {}).get("state") == "SYSTEM_MAP_SYMBOL_FOUND" and
                    row["builtin_handler_symbol"].get("system_map") ==
                    {"path": system_maps[0]["path"], "sha256": system_maps[0]["sha256"]} and
                    row["builtin_handler_symbol"].get("symbol", {}).get("name") == row.get("handler")):
                links[target_id] = {"state": "HANDLER_SYMBOL_IN_RUNNING_BINARY",
                    "handler_symbol": row["builtin_handler_symbol"]["symbol"],
                    "linkage_sha256": digest(Path(linkage_path))}
        inputs["linkage"] = {"path": str(Path(linkage_path).resolve()),
                             "sha256": digest(Path(linkage_path))}
    if syscall_link_path:
        syscall_link = read_json(syscall_link_path, "syscall-link")
        recorded = syscall_link.get("inputs", {})
        system_map = recorded.get("system_map", {})
        if (recorded.get("analysis", {}).get("sha256") != analysis_sha or
                recorded.get("build", {}).get("sha256") != build_sha or
                recorded.get("vmlinux", {}).get("sha256") != matched["vmlinux_sha256"] or
                not isinstance(system_map.get("path"), str) or
                len(system_maps) != 1 or
                system_map != {"path": system_maps[0]["path"],
                               "sha256": system_maps[0]["sha256"]} or
                digest(Path(system_map["path"])) != system_map["sha256"]):
            raise ValueError("Syscall linkage provenance differs")
        selected = {}
        for slot in syscall_link["slots"]:
            for declaration in slot.get("analysis_number_declarations", []):
                if declaration.get("id") in target_ids:
                    selected.setdefault(declaration["id"], []).append((slot, declaration))
        for target_id, rows in selected.items():
            if len(rows) != 1:
                continue
            slot, declaration = rows[0]
            if (slot.get("state") == "ELF_TABLE_TARGET_CONFIRMED" and
                    declaration.get("entry_matches_target") is True):
                links[target_id] = {"state": "SYSCALL_SLOT_IN_RUNNING_BINARY",
                    "abi": slot["abi"], "number": slot["number"],
                    "target_symbol": slot["target_symbol"],
                    "target_address": slot["target_address"]}
        inputs["syscall_link"] = {"path": str(Path(syscall_link_path).resolve()),
                                  "sha256": digest(Path(syscall_link_path))}
    return (links if matched["state"] == "MATCHED" and run.get("status") == "COMPLETE"
            and not any(item.get("reason") == "STATE_CHANGED" for item in run.get("diagnostics", []))
            else {}), inputs


def compose_report(catalog_path, snapshot_path, run_path, *, analysis_path=None,
                   prediction_path=None, build_path=None, vmlinux_path=None,
                   linkage_path=None, syscall_link_path=None):
    catalog = read_catalog(catalog_path)
    snapshot = read_json(snapshot_path, "device")
    run = read_json(run_path, "probe_run")
    catalog_hash, snapshot_hash = digest(Path(catalog_path)), digest(Path(snapshot_path))
    if (run.get("catalog_sha256") != catalog_hash or
            run.get("snapshot_sha256") != snapshot_hash or
            run.get("snapshot_id") != snapshot.get("id") or
            run.get("serial") != snapshot.get("serial")):
        raise ValueError("Catalog, snapshot and run provenance do not match")
    specs = {spec["id"]: spec for spec in catalog["specs"]}
    observations = {}
    for row in run.get("observations", []):
        if (row.get("probe_id") not in specs or row["probe_id"] in observations or
                row.get("status") not in OBSERVATION_STATES):
            raise ValueError("Unknown, duplicate or invalid probe observation")
        observations[row["probe_id"]] = row
    if set(observations) != set(specs):
        raise ValueError("The run does not cover every catalog probe")
    predictions = {}
    if run.get("prediction_sha256") and not prediction_path:
        raise ValueError("The run requires its frozen prediction file")
    if prediction_path:
        prediction = read_json(prediction_path, "prediction")
        if (prediction.get("catalog_sha256") != catalog_hash or
                prediction.get("snapshot_sha256") != snapshot_hash or
                (run.get("prediction_sha256") and
                 run["prediction_sha256"] != digest(Path(prediction_path)))):
            raise ValueError("Prediction provenance does not match")
        for row in prediction.get("predictions", []):
            if (row.get("probe_id") not in specs or row["probe_id"] in predictions or
                    row.get("state") not in PREDICTION_STATES):
                raise ValueError("Unknown, duplicate or invalid prediction")
            predictions[row["probe_id"]] = row
    target_ids = {spec.get("target_id") for spec in catalog["specs"] if spec.get("target_id")}
    static = _selected_analysis(analysis_path, target_ids)
    analysis_hash = digest(Path(analysis_path)) if analysis_path else None
    binary_links, binary_inputs = _running_binary_links(
        analysis_path, build_path, vmlinux_path, linkage_path, syscall_link_path,
        snapshot, run, target_ids)
    source_inputs = {
        "catalog": {"path": str(Path(catalog_path).resolve()), "sha256": catalog_hash},
        "snapshot": {"path": str(Path(snapshot_path).resolve()), "sha256": snapshot_hash},
        "run": {"path": str(Path(run_path).resolve()), "sha256": digest(Path(run_path))},
    }
    if analysis_path:
        source_inputs["analysis"] = {
            "path": str(Path(analysis_path).resolve()), "sha256": analysis_hash}
    if prediction_path:
        source_inputs["prediction"] = {
            "path": str(Path(prediction_path).resolve()),
            "sha256": digest(Path(prediction_path)),
        }
    source_inputs.update(binary_inputs)
    objects = {row.get("path"): row for row in snapshot.get("objects", [])}
    commands = {row.get("id"): row for row in run.get("commands", [])}
    state_changed = any(item.get("reason") == "STATE_CHANGED"
                        for item in run.get("diagnostics", []))
    rows = []
    for spec in catalog["specs"]:
        operation = spec["operation"]
        path = operation.get("path")
        observed = observations[spec["id"]]
        command = commands.get(observed.get("command_id"))
        raw_evidence = (_raw_evidence(run_path, command, spec["id"], observed["status"])
                        if observed["status"] != "SKIPPED" else
                        {"state": "NOT_APPLICABLE", "streams": {}})
        prediction = predictions.get(spec["id"], {"state": "UNKNOWN", "reasons": ["NO_PREDICTION"]})
        target = static.get(spec.get("target_id"))
        compatible = _compatible_target(operation, target)
        binary_evidence = binary_links.get(spec.get("target_id")) if compatible else None
        if binary_evidence and binary_evidence["state"] == "SYSCALL_SLOT_IN_RUNNING_BINARY":
            expected_abi = {"arm64-v8a": "native", "armeabi-v7a": "compat"}.get(run.get("runner_abi"))
            if (binary_evidence["abi"] != expected_abi or
                    run.get("runner_abi") not in spec["abis"]):
                binary_evidence = None
        obj = objects.get(path) if path else None
        if path:
            presence = obj.get("presence", "UNKNOWN") if obj else "UNKNOWN"
        else:
            presence = "NOT_APPLICABLE"
        rows.append({
            "probe_id": spec["id"], "probe_version": spec["version"], "purpose": spec["purpose"],
            "subject": spec["subject"], "service_name": spec.get("service_name"),
            "operation": operation,
            "evidence": spec["evidence"], "preconditions": spec["preconditions"],
            "source_target_id": spec.get("target_id"),
            "static_mapping": "LINKED" if compatible else "INCOMPATIBLE" if target else "UNKNOWN",
            "static_evidence": target,
            "binary_inclusion": binary_evidence["state"] if binary_evidence else "UNKNOWN",
            "binary_evidence": binary_evidence,
            "runtime_presence": presence, "device_object": obj,
            "access_prediction": prediction, "observation": observed,
            "command": command, "raw_evidence": raw_evidence,
            "comparison": _comparison(prediction, observed, state_changed=state_changed,
                                      raw_evidence=raw_evidence["state"]),
        })
    return {
        "schema": SCHEMA, "kind": "probe_report",
        "id": identity(run["id"], catalog_hash, snapshot_hash, analysis_hash or "",
                       *(row["sha256"] for row in binary_inputs.values())),
        "run_id": run["id"], "run_status": run["status"], "snapshot_id": snapshot["id"],
        "serial": snapshot["serial"], "catalog_sha256": catalog_hash,
        "snapshot_sha256": snapshot_hash, "run_sha256": digest(Path(run_path)),
        "analysis_sha256": analysis_hash,
        "inputs": source_inputs,
        "binary_inputs": binary_inputs,
        "prediction_sha256": digest(Path(prediction_path)) if prediction_path else None,
        "build_match": run.get("build_match", "UNKNOWN"),
        "summary": {
            "probes": len(rows),
            "observations": dict(Counter(row["observation"]["status"] for row in rows)),
            "runtime_presence": dict(Counter(row["runtime_presence"] for row in rows)),
            "static_mapping": dict(Counter(row["static_mapping"] for row in rows)),
            "binary_inclusion": dict(Counter(row["binary_inclusion"] for row in rows)),
            "raw_evidence": dict(Counter(row["raw_evidence"]["state"] for row in rows)),
            "disagreement_candidates": sum(row["comparison"] == "DISAGREEMENT_CANDIDATE" for row in rows),
        },
        "rows": rows,
        "limitations": [
            "Binary inclusion requires matching running-kernel GNU build ID and same-build linkage; a handler symbol alone does not prove its interface field was linked.",
            "Observation results refer to one subject, ABI, operation and moment.",
            "Prediction/observation disagreement is a review candidate, not an attributed cause.",
            "Only EACCES or EPERM failures are compared with access-control predictions; a boot change makes comparison unavailable.",
            "Run command IDs and raw output paths refer to the supplied probe-run directory.",
            "Raw output hashes check bundle consistency, not the authenticity of a separately edited run record.",
        ],
    }


def csv_text(report):
    import io
    stream = io.StringIO(newline="")
    fields = ("probe_id", "probe_version", "subject", "operation", "path",
              "static_mapping", "source_build_state", "binary_inclusion",
              "runtime_presence", "prediction", "observation", "subject_match",
              "errno", "cleanup_status", "raw_evidence", "comparison", "command_id")
    writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for row in report["rows"]:
        result = row["observation"].get("result") or {}
        record = {
            "probe_id": row["probe_id"], "probe_version": row["probe_version"],
            "subject": (row["subject"] + ":" + row["service_name"]
                        if row["service_name"] else row["subject"]),
            "operation": row["operation"]["kind"],
            "path": row["operation"].get("path", ""),
            "static_mapping": row["static_mapping"],
            "source_build_state": (row["static_evidence"] or {}).get("source_build_state", "UNKNOWN"),
            "binary_inclusion": row["binary_inclusion"],
            "runtime_presence": row["runtime_presence"],
            "prediction": row["access_prediction"]["state"],
            "observation": row["observation"]["status"],
            "subject_match": row["observation"].get("subject_match", "UNKNOWN"),
            "errno": result.get("errno", ""),
            "cleanup_status": row["observation"].get("cleanup_status", "UNKNOWN"),
            "raw_evidence": row["raw_evidence"]["state"],
            "comparison": row["comparison"],
            "command_id": row["observation"].get("command_id") or "",
        }
        writer.writerow(record)
    return stream.getvalue()


def html_text(report):
    esc = lambda value: html.escape(str(value), quote=True)
    lines = [
        "<!doctype html>", '<html lang="en"><meta charset="utf-8">',
        "<title>GKI probe evidence</title>",
        "<style>body{font:15px system-ui;max-width:1100px;margin:2rem auto;padding:0 1rem}"
        "table{border-collapse:collapse;width:100%}th,td{border:1px solid #aaa;padding:.35rem;text-align:left}"
        "th{background:#eee}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style>",
        "<h1>GKI probe evidence</h1>",
        f"<p>Snapshot: <code>{esc(report['snapshot_id'])}</code>; "
        f"run: <code>{esc(report['run_id'])}</code>; "
        f"build match: <strong>{esc(report['build_match'])}</strong>.</p>",
        "<p>Each observation covers one operation, subject and time. UNKNOWN means evidence is missing.</p>",
        "<table><thead><tr><th>Probe</th><th>Subject</th><th>Operation</th><th>Static link</th>"
        "<th>Binary</th><th>Device</th><th>Prediction</th><th>Observation</th>"
        "<th>Context</th><th>Raw evidence</th><th>Comparison</th></tr></thead><tbody>",
    ]
    for row in report["rows"]:
        operation = row["operation"]["kind"] + (" " + row["operation"]["path"]
                                                 if row["operation"].get("path") else "")
        subject = row["subject"] + (":" + row["service_name"] if row["service_name"] else "")
        cells = [row["probe_id"], subject, operation, row["static_mapping"],
                 row["binary_inclusion"], row["runtime_presence"],
                 row["access_prediction"]["state"], row["observation"]["status"],
                 row["observation"].get("subject_match", "UNKNOWN"),
                 row["raw_evidence"]["state"], row["comparison"]]
        lines.append("<tr>" + "".join(f"<td>{esc(value)}</td>" for value in cells) + "</tr>")
        detail = json.dumps({
            "purpose": row["purpose"], "spec_evidence": row["evidence"],
            "preconditions": row["preconditions"],
            "static": row["static_evidence"], "binary": row["binary_evidence"],
            "object": row["device_object"],
            "prediction": row["access_prediction"], "observation": row["observation"],
            "command": row["command"], "raw_evidence": row["raw_evidence"],
        }, ensure_ascii=False, indent=2)
        lines.append(f'<tr><td colspan="11"><details><summary>Evidence for {esc(row["probe_id"])}</summary>'
                     f"<pre>{esc(detail)}</pre></details></td></tr>")
    lines.append("</tbody></table><h2>Limitations</h2><ul>")
    lines.extend(f"<li>{esc(item)}</li>" for item in report["limitations"])
    lines.append("</ul></html>")
    return "\n".join(lines) + "\n"


def write_report(catalog_path, snapshot_path, run_path, output_dir, *,
                 analysis_path=None, prediction_path=None, build_path=None,
                 vmlinux_path=None, linkage_path=None, syscall_link_path=None):
    report = compose_report(catalog_path, snapshot_path, run_path,
                            analysis_path=analysis_path, prediction_path=prediction_path,
                            build_path=build_path, vmlinux_path=vmlinux_path,
                            linkage_path=linkage_path, syscall_link_path=syscall_link_path)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / "report.json", report)
    (output / "report.csv").write_text(csv_text(report), encoding="utf-8", newline="")
    (output / "report.html").write_text(html_text(report), encoding="utf-8", newline="")
    return report

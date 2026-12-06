"""Attach build and device evidence without upgrading static source claims."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from .model import digest, read_json


def _input(path: Path, recorded: dict, label: str) -> None:
    if recorded.get("sha256") != digest(path):
        raise ValueError(f"{label} hash differs from the recorded input")


def _current_path(recorded: Path, aliases: list[tuple[Path, Path]]) -> Path:
    recorded = recorded.absolute()
    if recorded.is_file():
        return recorded
    for previous, current in aliases:
        previous, current = previous.resolve(), current.resolve()
        if recorded.is_relative_to(previous):
            mapped = (current / recorded.relative_to(previous)).resolve()
            if not mapped.is_relative_to(current):
                raise ValueError(f"Relocated artifact escapes its new root: {mapped}")
            return mapped
    return recorded


def attach_linkage(analysis: dict, analysis_path: Path, linkage: dict,
                   linkage_path: Path,
                   path_aliases: list[tuple[Path, Path]] | None = None) -> dict:
    """Add matching TU and binary evidence to individual interface candidates."""
    inputs = linkage.get("inputs", {})
    if (linkage.get("kind") != "linkage" or
            linkage.get("source_root") != analysis.get("source_root") or
            linkage.get("config_sha256") != analysis.get("config_sha256")):
        raise ValueError("Linkage source or configuration differs from analysis")
    _input(analysis_path, inputs.get("analysis", {}), "Analysis")
    build_path = Path(inputs["build"]["path"])
    inventory_path = Path(inputs["inventory"]["path"])
    _input(build_path, inputs["build"], "Build")
    _input(inventory_path, inputs["inventory"], "Inventory")
    build = read_json(build_path, "build")
    if (build["source_root"] != analysis["source_root"] or
            build["config"]["sha256"] != analysis["config_sha256"]):
        raise ValueError("Build record differs from analysis")
    attested = False
    if attestation := inputs.get("build_evidence"):
        attestation_path = Path(attestation["path"])
        _input(attestation_path, attestation, "Build attestation")
        from .linkage import _build_attestation
        if _build_attestation(build, attestation_path) != attestation:
            raise ValueError("Build attestation no longer matches its inputs")
        attested = attestation["state"] == "BUILD_INVOCATION_AND_INPUT_HASHES_MATCHED"

    path_aliases = path_aliases or []
    candidates = {row["id"]: row for row in analysis["interfaces"]}
    if len(candidates) != len(analysis["interfaces"]):
        raise ValueError("Analysis has duplicate candidate IDs")
    units = {row["id"]: row for row in linkage["translation_units"]}
    if len(units) != len(linkage["translation_units"]):
        raise ValueError("Linkage has duplicate translation units")
    counts = Counter()
    verified_files = {}

    def verified(path: Path, expected_sha256: str) -> Path:
        current = _current_path(path, path_aliases)
        key = str(current), expected_sha256
        if key not in verified_files:
            verified_files[key] = current.is_file() and digest(current) == expected_sha256
        if not verified_files[key]:
            raise ValueError(f"Current source or artifact differs from recorded hash: {current}")
        return current

    seen = set()
    for row in linkage["interface_links"]:
        candidate_id = row["interface_id"]
        if candidate_id in seen or candidate_id not in candidates:
            raise ValueError("Linkage has duplicate or unknown candidate IDs")
        seen.add(candidate_id)
        candidate = candidates[candidate_id]
        unit = units.get(row["translation_unit_id"])
        if (unit is None or unit["command_id"] != row["command_id"] or
                unit["source"] != row["source"] or
                unit["source_sha256"] != candidate["source"].get("sha256") or
                any(row[key] != candidate[key] for key in
                    ("object", "operation", "handler", "binding_state")) or
                row["source"] != candidate["source"]["path"]):
            raise ValueError(f"Linkage candidate source differs: {candidate_id}")
        current_source = verified(Path(analysis["source_root"]) / row["source"],
                                  unit["source_sha256"])
        module_binary = None
        relation = row.get("module_elf_relation", {})
        if relation.get("state") == "OBJECT_REFERENCES_HANDLER":
            binary = relation["binary"]
            current_binary = verified(Path(binary["path"]), binary["sha256"])
            module_binary = {"path": str(current_binary), "sha256": binary["sha256"],
                             "relation": "OBJECT_REFERENCES_HANDLER"}
        field_confirmed = (module_binary is not None and
                           row.get("field_layout", {}).get("state") == "BTF_FIELD_OFFSET_MATCH" and
                           row["binding_state"] == "CLANG_CONFIRMED")
        if row.get("final_symbol_linkage") == "FIELD_RELOCATION_CONFIRMED" and not field_confirmed:
            raise ValueError(f"Unsubstantiated module field linkage: {candidate_id}")
        handler_symbol = row.get("builtin_handler_symbol", {})
        if handler_symbol.get("state") == "SYSTEM_MAP_SYMBOL_FOUND" and \
                handler_symbol.get("symbol", {}).get("name") != row["handler"]:
            raise ValueError(f"Built-in handler symbol differs: {candidate_id}")
        if attested and row.get("final_symbol_linkage") == "FIELD_RELOCATION_CONFIRMED":
            state = "MODULE_FIELD_RELOCATION_CONFIRMED"
        elif module_binary is not None:
            state = "MODULE_OBJECT_HANDLER_REFERENCE_VERIFIED"
        elif attested and row.get("build_status") == "BUILTIN_LINKED" and \
                handler_symbol.get("state") == "SYSTEM_MAP_SYMBOL_FOUND":
            state = "BUILTIN_HANDLER_SYMBOL_FOUND"
        elif attested:
            state = "SOURCE_IN_ATTESTED_BUILD"
        else:
            state = "COMPILE_COMMAND_RECORDED"
        candidate["compiled_evidence"] = {
            "state": state, "command_id": row["command_id"],
            "membership_state": row["membership_state"],
            "final_symbol_linkage": row.get("final_symbol_linkage", "UNKNOWN"),
            "module_path": row.get("module_path"),
            "source_path": str(current_source),
            "module_binary": module_binary,
        }
        counts[state] += 1
    analysis["summary"]["compiled_evidence_states"] = dict(counts)
    analysis["interface_linkage"] = {"path": str(linkage_path.resolve()),
                                      "sha256": digest(linkage_path),
                                      "build_attested": attested,
                                      "matched_candidates": len(seen),
                                      "note": "A compiled source or handler symbol does not prove a callback field or device was registered."}
    return analysis


def attach_probe_report(analysis: dict, analysis_path: Path, report: dict,
                        report_path: Path, run_path: Path) -> dict:
    """Attach exact-subject direct-open observations; leave other callbacks unproven."""
    if (report.get("kind") != "probe_report" or
            report.get("analysis_sha256") != digest(analysis_path)):
        raise ValueError("Probe report does not match this exact analysis")
    inputs = report.get("inputs")
    required = {"catalog", "snapshot", "run", "analysis"}
    if not isinstance(inputs, dict) or not required <= set(inputs):
        raise ValueError("Probe report lacks the inputs needed for recomputation")
    if (Path(inputs["analysis"].get("path", "")).resolve() != analysis_path.resolve() or
            Path(inputs["run"].get("path", "")).resolve() != run_path.resolve()):
        raise ValueError("Probe report input paths differ from the supplied analysis or run")
    for name, recorded in inputs.items():
        if not isinstance(recorded, dict) or not isinstance(recorded.get("path"), str):
            raise ValueError(f"Probe report has an invalid {name} input")
        _input(Path(recorded["path"]), recorded, f"Probe {name}")
    from .probe_report import compose_report
    recomputed = compose_report(
        Path(inputs["catalog"]["path"]), Path(inputs["snapshot"]["path"]), run_path,
        analysis_path=analysis_path,
        prediction_path=(Path(inputs["prediction"]["path"])
                         if "prediction" in inputs else None),
        build_path=Path(inputs["build"]["path"]) if "build" in inputs else None,
        vmlinux_path=Path(inputs["vmlinux"]["path"]) if "vmlinux" in inputs else None,
        linkage_path=Path(inputs["linkage"]["path"]) if "linkage" in inputs else None,
        syscall_link_path=(Path(inputs["syscall_link"]["path"])
                           if "syscall_link" in inputs else None),
    )
    if recomputed != report:
        raise ValueError("Probe report differs from recomputed source evidence")
    _input(run_path, {"sha256": report.get("run_sha256")}, "Probe run")
    run = read_json(run_path, "probe_run")
    if (report.get("run_id") != run.get("id") or
            report.get("run_status") != run.get("status") or
            report.get("serial") != run.get("serial") or
            report.get("build_match") != run.get("build_match") or
            report.get("snapshot_sha256") != run.get("snapshot_sha256") or
            report.get("catalog_sha256") != run.get("catalog_sha256") or
            report.get("prediction_sha256") != run.get("prediction_sha256")):
        raise ValueError("Probe report and run provenance differ")
    binary_inputs = report.get("binary_inputs", {})
    for name, recorded in binary_inputs.items():
        _input(Path(recorded["path"]), recorded, f"Probe {name}")
    observations = {row["probe_id"]: row for row in run.get("observations", ())}
    commands = {row["id"]: row for row in run.get("commands", ())}
    if (len(observations) != len(run.get("observations", ())) or
            len(commands) != len(run.get("commands", ())) or
            len(report.get("rows", ())) != len(observations)):
        raise ValueError("Probe report and run rows differ")
    from .probe_report import _raw_evidence
    candidates = {row["id"]: row for row in analysis["interfaces"]}
    counts = Counter()
    seen = set()
    for row in report.get("rows", ()):
        probe_id = row["probe_id"]
        if probe_id in seen:
            raise ValueError("Duplicate probe ID in report")
        seen.add(probe_id)
        observation = observations.get(probe_id)
        if observation is None or row["observation"] != observation:
            raise ValueError(f"Probe observation differs from run: {probe_id}")
        command = commands.get(observation.get("command_id"))
        raw = (_raw_evidence(run_path, command, probe_id, observation["status"])
               if observation["status"] != "SKIPPED" else
               {"state": "NOT_APPLICABLE", "streams": {}})
        if row.get("raw_evidence") != raw:
            raise ValueError(f"Probe raw output differs from report: {probe_id}")
        candidate = candidates.get(row.get("source_target_id"))
        if (candidate is None or candidate.get("operation") != "open" or
                row.get("static_mapping") != "LINKED" or
                row.get("operation", {}).get("kind") != "openat"):
            continue
        trusted = (report.get("run_status") == "COMPLETE" and
                   report.get("build_match") == "MATCHED" and
                   run.get("build_match_evidence", {}).get("state") == "MATCHED" and
                   not any(item.get("reason") == "STATE_CHANGED"
                           for item in run.get("diagnostics", ())) and
                   {"build", "vmlinux", "linkage"} <= set(binary_inputs) and
                   row.get("binary_inclusion") == "HANDLER_SYMBOL_IN_RUNNING_BINARY" and
                   row.get("binary_evidence", {}).get("linkage_sha256") ==
                       binary_inputs.get("linkage", {}).get("sha256") and
                   row.get("binary_evidence", {}).get("handler_symbol", {}).get("name") ==
                       candidate["handler"] and
                   row.get("raw_evidence", {}).get("state") == "VERIFIED" and
                   observation.get("subject_match") == "MATCHED")
        if trusted and observation.get("status") == "SUCCESS":
            state = "OPEN_SUCCEEDED_ON_MATCHED_BUILD"
        elif trusted and observation.get("status") == "FAILURE":
            state = "OPEN_FAILED_ON_MATCHED_BUILD"
        else:
            state = "OBSERVATION_NOT_ATTRIBUTED_TO_CANDIDATE"
        candidate.setdefault("runtime_observations", []).append({
            "state": state, "probe_id": probe_id, "serial": report.get("serial"),
            "subject": row.get("subject"), "path": row["operation"].get("path"),
            "status": observation.get("status"),
            "errno": (observation.get("result") or {}).get("errno"),
            "runtime_presence": row.get("runtime_presence"),
        })
        counts[state] += 1
    analysis["summary"]["runtime_observation_states"] = dict(counts)
    analysis["probe_report"] = {"path": str(report_path.resolve()),
                                "sha256": digest(report_path),
                                "matched_open_probes": sum(counts.values()),
                                "note": "An open observation concerns one subject, path and moment; it does not prove read, write, mmap or ioctl success."}
    return analysis

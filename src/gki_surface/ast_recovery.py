"""Read-only, streaming validation of v2 execution records. Never launches work."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import ijson

from .model import digest

TRANSITIONS = {"PENDING": {"PREPARING"}, "PREPARING": {"PREPARED", "FINISHED"},
               "PREPARED": {"STARTING", "FINISHED"}, "STARTING": {"RUNNING", "FINISHED"},
               "RUNNING": {"PROCESS_EXITED", "FINISHED"}, "PROCESS_EXITED": {"FINISHED"}}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def command_update(item, row):
    """Validate a persisted or attempted command event by the same rules."""
    require(type(row.get("selection_index")) is int and type(row.get("build_command_index")) is int and
            row.get("selection_index") == item["selection_index"] and
            row.get("command_id") == item["id"] and row.get("build_command_index") == item["build_command_index"],
            "Invalid command reference")
    phase, delta = row.get("phase"), row.get("delta")
    require(phase in TRANSITIONS.get(item["phase"], set()), "Invalid command phase transition")
    require(isinstance(delta, dict) and not set(delta).intersection(
        {"id", "file", "arguments", "directory", "requested_directory", "selection_index", "build_command_index", "phase"}),
        "Invalid command delta/reference")
    result = dict(item, **delta, phase=phase)
    if phase == "PROCESS_EXITED":
        require(type(result.get("process_returncode")) is int, "Missing observed return code")
    if phase == "FINISHED":
        status = result.get("status")
        require(status in {"OK", "COMPILER_ERROR", "AST_ERROR"}, "Invalid AST status")
        if status in {"OK", "COMPILER_ERROR"}:
            require("process_returncode" in result and
                    (result["process_returncode"] == 0) == (status == "OK"), "Status/exit code mismatch")
    return result


def recover_run(out: Path, on_command=None, on_observation=None):
    """Validate stored bytes and replay one command at a time, without resuming.

    Optional callbacks may retain records at their own memory cost. The reader
    itself retains only metadata, one command and the latest checkpoint.
    Call only on a quiescent output directory: concurrent reads aren't snapshots.
    """
    try:
        return _recover_run(out, on_command, on_observation)
    except (KeyError, TypeError, StopIteration, ijson.JSONError) as error:
        raise ValueError("Malformed v2 execution record") from error


def _recover_run(out, on_command, on_observation):
    out = out.resolve()
    summary = json.loads((out / "run-record.json").read_bytes())
    require(isinstance(summary, dict), "Invalid run summary")
    require(summary.get("format") == "gki-surface/ast-run-record" and summary.get("version") == 2,
            "Unsupported run-record format/version")
    require({"run_id", "state", "initialized", "input", "journal", "manifest", "counts"} <= summary.keys(),
            "Missing required summary fields")
    run_id = summary["run_id"]
    if summary["state"] == "INITIALIZING" or (summary["state"] == "RECORDING_FAILED" and not summary["initialized"]):
        require("active_command" not in summary and "unacknowledged_event" not in summary,
                "Command/event reference before initialization")
        return {"state": summary["state"], "summary": summary, "manifest": summary["manifest"],
                "counts": {}, "completed_count": 0, "last_seq": 0, "valid_bytes": 0, "tail_bytes": 0}
    input_path = out / "run-input.json"
    require(Path(summary["input"]["path"]) == input_path, "Input path mismatch")
    require(digest(input_path) == summary["input"]["sha256"], "Input hash mismatch")
    with input_path.open("rb") as stream:
        header = next(ijson.items(stream, "header"))
    require(isinstance(header, dict) and header.get("format") == "gki-surface/ast-run-input" and header.get("version") == 2,
            "Unsupported input format/version")
    require({"run_id", "started_at", "build_input", "cli_directory", "timeout_seconds",
             "source_root", "config_sha256", "command_count"} <= header.keys(), "Missing required input fields")
    require(header["run_id"] == run_id, "Input run ID mismatch")
    references = []
    active = summary.get("active_command")
    extra = summary.get("unacknowledged_event")
    for key in ("active_command", "unacknowledged_event"):
        if key not in summary:
            continue
        reference = summary[key]
        require(summary["state"] == "RECORDING_FAILED" and isinstance(reference, dict),
                "Invalid failure reference")
        if key == "unacknowledged_event" and reference.get("event") != "COMMAND":
            require(not {"selection_index", "build_command_index", "command_id"}.intersection(reference),
                    "Command reference on non-command event")
            continue
        require(type(reference.get("selection_index")) is int and
                0 <= reference["selection_index"] < header["command_count"] and
                type(reference.get("build_command_index")) is int and reference["build_command_index"] >= 0,
                "Failure command index out of range")
        references.append({"kind": key, "value": reference, "expected": None})
    expected = summary["journal"]
    hasher = hashlib.sha256()
    size = seq = completed = tail = 0
    acknowledged = expected["bytes"] == 0 and expected["seq"] == 0 and expected["sha256"] == hasher.hexdigest()
    acknowledged_counts = {} if acknowledged else None
    acknowledged_current = None
    acknowledged_manifest_count = 0
    current = None
    counts = {}
    manifest = {"path": str(out / "manifest.json"), "state": "NOT_WRITTEN_BY_THIS_RUN", "entry_count": 0}
    pending = None
    ended = None
    command_count = 0
    previous_index = -1
    last_row = None
    tail_raw = b""

    def deliver(item):
        failed = active
        if failed is not None and failed.get("selection_index") == item["selection_index"]:
            require(summary["state"] == "RECORDING_FAILED" and
                    all(failed.get(key) == item[key] for key in ("id", "selection_index", "build_command_index", "directory", "file")),
                    "Invalid failed-command reference")
            item = {**item, **failed}
        if on_command is not None:
            on_command(dict(item))

    def static_command(row):
        nonlocal command_count, previous_index
        require(isinstance(row, dict) and {"selection_index", "build_command_index", "id", "file", "arguments",
                "requested_directory", "directory"} <= row.keys(), "Missing required command fields")
        require(type(row["selection_index"]) is int and type(row["build_command_index"]) is int and
                row["selection_index"] == command_count and row["build_command_index"] > previous_index,
                "Input command order/index mismatch")
        require(isinstance(row["arguments"], list) and all(isinstance(a, str) for a in row["arguments"]),
                "Invalid input arguments")
        require(Path(row["directory"]).is_absolute(), "Input directory must be absolute")
        for reference in references:
            value = reference["value"]
            if value["selection_index"] == row["selection_index"]:
                id_key = "id" if reference["kind"] == "active_command" else "command_id"
                require(value.get(id_key) == row["id"] and value["build_command_index"] == row["build_command_index"],
                        "Failure command ID/index mismatch")
                if reference["kind"] == "active_command":
                    require(value.get("file") == row["file"] and value.get("directory") == row["directory"],
                            "Failure command metadata mismatch")
                reference["expected"] = dict(row, phase="PENDING")
        previous_index = row["build_command_index"]
        command_count += 1
        return dict(row, phase="PENDING")

    with input_path.open("rb") as inputs, (out / "run-events.jsonl").open("rb") as events:
        commands = iter(ijson.items(inputs, "commands.item"))
        for raw in events:
            if not raw.endswith(b"\n"):
                tail = len(raw)
                tail_raw = raw
                break
            try:
                row = json.loads(raw)
            except (ValueError, UnicodeError) as error:
                raise ValueError("Corrupt event JSON") from error
            require(isinstance(row, dict) and type(row.get("seq")) is int and row.get("seq") == seq + 1, "Invalid event sequence")
            require(row.get("run_id") == run_id, "Event run ID mismatch")
            require(isinstance(row.get("observed_at"), str), "Missing event timestamp")
            require(ended is None, "Event after RUN_END")
            event = row.get("event")
            require(event == "COMMAND" or not {"selection_index", "build_command_index", "command_id"}.intersection(row),
                    "Command reference on non-command event")
            if seq == 0:
                require(event == "RUN_START" and row.get("input_sha256") == summary["input"]["sha256"],
                        "Invalid RUN_START/input hash")
            elif event == "COMMAND":
                position = row.get("selection_index")
                if current is None or position != current["selection_index"]:
                    require(current is None or current["phase"] == "FINISHED", "Unfinished previous command")
                    require(manifest["entry_count"] == completed, "Missing previous manifest checkpoint")
                    if current is not None:
                        deliver(current)
                    require(position == command_count, "Invalid command selection order")
                    try:
                        current = static_command(next(commands))
                    except StopIteration as error:
                        raise ValueError("Unexpected command reference") from error
                current = command_update(current, row)
                phase = current["phase"]
                if phase == "FINISHED":
                    status = current["status"]
                    counts[status] = counts.get(status, 0) + 1
                    completed += 1
            elif event == "INPUT_OBSERVED":
                require(current is None and isinstance(row.get("observation"), dict), "Invalid input observation")
                if on_observation:
                    on_observation(row)
            elif event in {"MANIFEST_PENDING", "MANIFEST_COMMITTED"}:
                link = row.get("manifest", {})
                require(link.get("path") == manifest["path"] and link.get("entry_count") == completed and completed > 0,
                        "Invalid manifest command coverage")
                require(isinstance(link.get("sha256"), str) and len(link["sha256"]) == 64 and
                        all(character in "0123456789abcdef" for character in link["sha256"]), "Invalid manifest hash")
                if event == "MANIFEST_PENDING":
                    require(pending is None and completed == manifest["entry_count"] + 1, "Invalid pending manifest order")
                    pending = link
                else:
                    require(pending == link, "Manifest commit/pending mismatch")
                    manifest = dict(link, state="COMMITTED")
                    pending = None
            elif event == "RUN_END":
                ended = row.get("state")
                require(ended in {"FINISHED", "INTERRUPTED", "PREPARATION_FAILED"}, "Invalid RUN_END state")
                if ended == "FINISHED":
                    require(completed == header["command_count"] and pending is None and manifest["entry_count"] == completed,
                            "Incomplete FINISHED run")
            else:
                raise ValueError("Unknown/repeated event type")
            hasher.update(raw)
            last_row = row
            size += len(raw)
            seq += 1
            if size == expected["bytes"]:
                acknowledged = expected["seq"] == seq and expected["sha256"] == hasher.hexdigest()
                acknowledged_counts = dict(counts)
                acknowledged_current = dict(current) if current is not None else None
                acknowledged_manifest_count = manifest["entry_count"]
        if current is not None:
            deliver(current)
        for row in commands:
            deliver(static_command(row))
    require(command_count == header["command_count"], "Input command count mismatch")
    require(all(reference["expected"] is not None for reference in references), "Unmatched failure command reference")
    require(acknowledged, "Summary journal prefix hash/length/sequence mismatch")
    terminal = summary["state"] in {"FINISHED", "INTERRUPTED", "PREPARATION_FAILED"}
    if terminal:
        require(not tail and size == expected["bytes"] and seq == expected["seq"] and ended == summary["state"],
                "Terminal summary/journal mismatch")
        require(summary["counts"] == counts, "Terminal counts mismatch")
        require(summary["manifest"] == manifest, "Terminal manifest mismatch")
    elif summary["state"] == "RECORDING_FAILED":
        require(summary["counts"] == acknowledged_counts, "Failure counts/prefix mismatch")
        attempted = acknowledged_current
        if extra is not None:
            require(extra["run_id"] == run_id and type(extra["seq"]) is int and extra["seq"] == expected["seq"] + 1,
                    "Invalid unacknowledged event reference")
            require(extra.get("event") in {"RUN_START", "INPUT_OBSERVED", "COMMAND", "MANIFEST_PENDING", "MANIFEST_COMMITTED", "RUN_END"}
                    and isinstance(extra.get("observed_at"), str), "Invalid unacknowledged event")
            if extra["event"] == "COMMAND":
                expected_command = next(reference["expected"] for reference in references
                                        if reference["kind"] == "unacknowledged_event")
                if attempted is None or attempted["selection_index"] != expected_command["selection_index"]:
                    require((attempted is None and expected_command["selection_index"] == 0) or
                            (attempted is not None and attempted["phase"] == "FINISHED" and
                             expected_command["selection_index"] == attempted["selection_index"] + 1 and
                             acknowledged_manifest_count == sum(acknowledged_counts.values())),
                            "Unacknowledged command is not the next expected command")
                    attempted = expected_command
                attempted = command_update(attempted, extra)
            encoded = json.dumps(extra, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8") + b"\n"
            if seq > expected["seq"]:
                require(last_row == extra and not tail, "Unacknowledged event content mismatch")
            elif tail:
                require(encoded.startswith(tail_raw), "Partial write bytes mismatch")
        require(seq <= expected["seq"] + (1 if extra else 0), "Unexpected events beyond failure checkpoint")
        if active is not None:
            require(attempted is not None and all(key in attempted and attempted[key] == value for key, value in active.items()),
                    "Active command does not match acknowledged/attempted observations")
    else:
        require(summary["state"] == "RUNNING", "Unknown summary state")
    manifest_state = "NOT_WRITTEN_BY_THIS_RUN"
    path = out / "manifest.json"
    if pending is not None or manifest["state"] == "COMMITTED":
        actual = digest(path) if path.is_file() else None
        if pending and actual == pending["sha256"]:
            manifest_state = "PENDING_MATCH"
        elif manifest["state"] == "COMMITTED" and actual == manifest["sha256"]:
            manifest_state = "COMMITTED"
        elif pending and manifest["state"] != "COMMITTED" and actual is None:
            manifest_state = "NOT_PUBLISHED"
        elif pending and manifest["state"] != "COMMITTED":
            manifest_state = "UNLINKED_EXISTING_MANIFEST"
        else:
            raise ValueError("Current manifest hash mismatch")
    observed_counts = counts
    if summary["state"] == "RECORDING_FAILED":
        counts = acknowledged_counts
        completed = sum(counts.values())
    result = {"state": summary["state"] if terminal or summary["state"] == "RECORDING_FAILED" else "INCOMPLETE",
              "summary": summary, "header": header, "manifest": manifest, "manifest_state": manifest_state,
              "counts": counts, "observed_counts": observed_counts,
              "completed_count": completed, "last_seq": seq, "valid_bytes": size, "tail_bytes": tail}
    if pending is not None:
        result["pending_manifest"] = pending
    result["journal"] = {"seq": seq, "bytes": size, "sha256": hasher.hexdigest()}
    result["end_state"] = ended
    return result

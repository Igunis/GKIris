"""Version 2 execution evidence, separate from the shared AST schema."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .model import SCHEMA, digest, identity, write_json

ENCODER = json.JSONEncoder(ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def timestamp():
    return datetime.now(timezone.utc).isoformat()


class RecordingError(OSError):
    """Recording failed: abort execution rather than marking an AST error."""


def read_ast_build(path: Path, *, output=None, timeout=180, evidence=None):
    reference = {"path": str(path.resolve()), "representation": "FILE_BYTES"}
    try:
        raw = path.read_bytes()
        reference["sha256"] = hashlib.sha256(raw).hexdigest()
        build = json.loads(raw)
        if not isinstance(build, dict) or build.get("schema") != SCHEMA or build.get("kind") != "build":
            raise ValueError("Expected a gki-surface/1 build input")
    except (ValueError, OSError) as error:
        if output is not None:
            output.mkdir(parents=True, exist_ok=True)
            run = AstRunRecord({}, output, [], timeout, reference, evidence)
            run.finish("PREPARATION_FAILED", error)
        raise
    return build, reference


def write_bytes(stream, raw, hasher):
    """Account for actual short writes; the caller acknowledges only after flush."""
    view = memoryview(raw)
    while view:
        written = stream.write(view)
        if written is None or written <= 0 or written > len(view):
            raise OSError("Invalid/zero recording write length")
        hasher.update(view[:written])
        view = view[written:]
    return len(raw)


class AstRunRecord:
    def __init__(self, build, out, selected, timeout, build_input=None, evidence=None):
        self.out = out.resolve()
        self.path = self.out / "run-record.json"
        self.input_path = self.out / "run-input.json"
        self.events_path = self.out / "run-events.jsonl"
        self.stage = "PREPARATION"
        self.current = None
        self.failed_event = None
        # Publish hash/length/sequence together, never as three partial updates.
        self._cursor = (hashlib.sha256(), 0, 0)
        if build_input is None:
            hasher = hashlib.sha256()
            for chunk in ENCODER.iterencode(build):
                hasher.update(chunk.encode("utf-8"))
            build_input = {"representation": "IN_MEMORY_CANONICAL_JSON", "sha256": hasher.hexdigest()}
        header = {"format": "gki-surface/ast-run-input", "version": 2,
                  "run_id": uuid.uuid4().hex, "started_at": timestamp(),
                  "build_input": dict(build_input), "cli_directory": str(Path.cwd()),
                  "timeout_seconds": timeout, "source_root": build.get("source_root"),
                  "config_sha256": build.get("config", {}).get("sha256"), "command_count": len(selected)}
        self.header = header
        self.data = {"format": "gki-surface/ast-run-record", "version": 2,
                     "run_id": header["run_id"], "state": "INITIALIZING",
                     "initialized": False,
                     "input": {"path": str(self.input_path)}, "counts": {},
                     "manifest": {"path": str(self.out / "manifest.json"),
                                  "state": "NOT_WRITTEN_BY_THIS_RUN", "entry_count": 0}}
        # Publish the new run identity before touching old input/journal files.
        self.save()
        try:
            self.data["input"]["sha256"] = self.write_input(header, selected)
            with self.events_path.open("wb"):
                pass
        except OSError as error:
            self.recording_failed(error, "initialize input/journal", self.input_path)
        self.data["state"] = "RUNNING"
        self.data["initialized"] = True
        self.save()
        self.emit("RUN_START", input_sha256=self.data["input"]["sha256"])
        for role, source in (("config", build.get("config")), ("compile_database", build.get("compile_database"))):
            if source and source.get("path"):
                self.emit("INPUT_OBSERVED", role=role, expected_sha256=source.get("sha256"),
                          observation=self.observe(Path(source["path"])))
        for path in evidence or []:
            self.emit("INPUT_OBSERVED", role="provided_evidence", observation=self.observe(path))

    def write_input(self, header, selected):
        hasher = hashlib.sha256()
        temporary = self.input_path.with_name(self.input_path.name + ".tmp")
        with temporary.open("wb", buffering=0) as stream:
            def put(value):
                # Bound serialization to one command/header, avoiding a Python
                # recursive encoder closure for every tiny input fragment.
                write_bytes(stream, ENCODER.encode(value).encode("utf-8"), hasher)
            write_bytes(stream, b'{"header":', hasher)
            put(header)
            write_bytes(stream, b',"commands":[', hasher)
            for position, (number, entry) in enumerate(selected):
                if position:
                    write_bytes(stream, b",", hasher)
                put({"selection_index": position, "build_command_index": number,
                     "id": entry["id"], "file": entry["file"], "arguments": entry["arguments"],
                     "requested_directory": entry["directory"], "directory": str(Path(entry["directory"]).resolve())})
            write_bytes(stream, b"]}\n", hasher)
            stream.flush()
        temporary.replace(self.input_path)
        return hasher.hexdigest()

    def journal(self):
        hasher, size, seq = self._cursor
        return {"seq": seq, "bytes": size, "sha256": hasher.hexdigest()}

    def save(self):
        self.data["journal"] = self.journal()
        try:
            write_json(self.path, self.data)
        except OSError as error:
            self.recording_failed(error, "save run-record", self.path)

    def recording_failed(self, error, operation, path):
        self.data.update(state="RECORDING_FAILED", journal=self.journal())
        self.data.pop("finished_at", None)
        self.data["recording_failure"] = {"stage": self.stage, "operation": operation,
            "path": str(path), "failed_at": timestamp(), "error_type": type(error).__name__, "error": str(error)}
        if self.current is not None:
            self.data["active_command"] = self.current
        if self.failed_event is not None:
            self.data["unacknowledged_event"] = self.failed_event
        message = f"AST recording failed during {self.stage} ({operation}): {error}"
        try:
            write_json(self.path, self.data)
        except OSError as failure_error:
            message += (f"; failure record could not be saved: {failure_error}. "
                        "The last saved evidence may be incomplete or belong to an earlier run.")
        raise RecordingError(message) from error

    def emit(self, event, **fields):
        hasher, size, seq = self._cursor
        row = {"seq": seq + 1, "run_id": self.header["run_id"],
               "event": event, "observed_at": timestamp(), **fields}
        self.failed_event = row
        candidate = hasher.copy()
        try:
            raw = ENCODER.encode(row).encode("utf-8") + b"\n"
            with self.events_path.open("ab", buffering=0) as stream:
                written = write_bytes(stream, raw, candidate)
                stream.flush()
        except (OSError, KeyboardInterrupt) as error:
            self.recording_failed(error, "append/flush event", self.events_path)
        self._cursor = (candidate, size + written, seq + 1)
        self.failed_event = None

    def observe(self, path):
        info = {"path": str(path.resolve()), "observed_at": timestamp()}
        try:
            info.update(sha256=digest(path), state="HASHED")
        except OSError as error:
            info.update(state="UNAVAILABLE", error=str(error))
        info["reference"] = identity(info["path"], info.get("sha256", info.get("error")))
        return info

    def command_event(self, phase, **delta):
        self.current.update(phase=phase, **delta)
        self.emit("COMMAND", selection_index=self.current["selection_index"],
                  build_command_index=self.current["build_command_index"], command_id=self.current["id"],
                  phase=phase, delta=delta)

    def prepare(self, position, entry, number):
        self.stage = "PREPARATION"
        self.current = {"selection_index": position,
                        "build_command_index": number, "id": entry["id"], "file": entry["file"],
                        "directory": str(Path(entry["directory"]).resolve())}
        self.command_event("PREPARING", started_at=timestamp(),
                           source=self.observe(Path(self.header["source_root"]) / entry["file"]),
                           expected_source_sha256=entry.get("source_sha256"))
        return self.current

    def prepared(self, item, command):
        executable = command[0]
        cwd = Path(item["directory"])
        if os.sep in executable:
            path = Path(executable)
            path = path if path.is_absolute() else cwd / path
        else:
            search = os.pathsep.join(str(Path(p) if Path(p).is_absolute() else cwd / p) for p in os.get_exec_path())
            found = shutil.which(executable, path=search)
            path = Path(found) if found else None
        delta = {"ast_command": list(command)}
        if path is not None:
            delta["launcher"] = self.observe(path)
        else:
            delta["launcher_lookup"] = "NOT_FOUND"
        self.command_event("PREPARED", **delta)

    def starting(self, item, stderr):
        self.command_event("STARTING", stderr={"path": str(stderr.resolve()), "state": "OPENED"})

    def running(self, item, pid):
        self.stage = "EXECUTION"
        self.command_event("RUNNING", **({"pid": pid} if isinstance(pid, int) else {}))

    def exited(self, item, code, timed_out=False):
        self.stage = "POST_EXECUTION"
        delta = {"process_returncode": code}
        delta.update({"timed_out": True} if timed_out else {"compiler_status": "OK" if code == 0 else "COMPILER_ERROR"})
        self.command_event("PROCESS_EXITED", **delta)

    def completed(self, item, result, error=None):
        self.stage = "POST_EXECUTION"
        delta = {"status": result["status"], "finished_at": timestamp()}
        if error is not None:
            delta.update(error_type=type(error).__name__, error=str(error))
        if "stderr" in item:
            delta["stderr"] = {**self.observe(Path(item["stderr"]["path"])), "state": "OBSERVED_AFTER_HANDLING"}
        self.command_event("FINISHED", **delta)
        status = result["status"]
        self.data["counts"][status] = self.data["counts"].get(status, 0) + 1

    def checkpoint(self, manifest):
        self.stage = "MANIFEST_CHECKPOINT"
        try:
            fd, name = tempfile.mkstemp(prefix=".manifest-", suffix=".tmp", dir=self.out)
            temporary = Path(name)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(manifest, stream, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                stream.write("\n")
            link = {"path": str(self.out / "manifest.json"), "sha256": digest(temporary), "entry_count": len(manifest["entries"])}
            self.data["pending_manifest"] = link
            self.emit("MANIFEST_PENDING", manifest=link)
            temporary.replace(self.out / "manifest.json")
            self.data["manifest"] = dict(link, state="COMMITTED")
            self.emit("MANIFEST_COMMITTED", manifest=link)
            del self.data["pending_manifest"]
        except RecordingError:
            raise
        except OSError as error:
            self.recording_failed(error, "save manifest checkpoint", self.out / "manifest.json")

    def synchronize_interrupted(self):
        """Reconcile a quiescent journal once on Ctrl+C, not on every event."""
        from .ast_recovery import recover_run
        try:
            progress = recover_run(self.out)
            if progress["state"] != "INCOMPLETE" or progress["end_state"] is not None:
                raise ValueError("Interrupted reconciliation requires an unfinished, valid run")
            hasher = hashlib.sha256()
            remaining = progress["valid_bytes"]
            with self.events_path.open("rb") as stream:
                while remaining:
                    block = stream.read(min(1024 * 1024, remaining))
                    if not block:
                        raise OSError("Journal shortened during interruption recovery")
                    hasher.update(block)
                    remaining -= len(block)
            if hasher.hexdigest() != progress["journal"]["sha256"]:
                raise ValueError("Journal changed during interruption recovery")
            self._cursor = (hasher, progress["valid_bytes"], progress["last_seq"])
            self.data["counts"] = dict(progress["counts"])
            self.data["manifest"] = dict(progress["manifest"])
            self.data.pop("pending_manifest", None)
            if "pending_manifest" in progress:
                self.data["pending_manifest"] = dict(progress["pending_manifest"])
            if progress["tail_bytes"]:
                raise OSError("Incomplete event tail; refusing to append RUN_END")
            self.failed_event = None
        except (OSError, ValueError) as error:
            self.recording_failed(error, "reconcile interrupted journal", self.events_path)

    def finish(self, state, error=None):
        self.stage = "FINALIZATION"
        if state == "INTERRUPTED":
            self.synchronize_interrupted()
        self.emit("RUN_END", state=state)
        self.data.update(state=state, finished_at=timestamp())
        if error is not None:
            self.data.update(error_type=type(error).__name__, error=str(error))
        self.save()

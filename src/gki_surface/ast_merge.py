"""Validate complete v2 runs and stream their AST evidence into a new directory.

No compiler is launched. SQLite is a disposable, bounded-cache spool, not a new
interchange format. Memory is bounded by parser buffers, one record/command and
SQLite's cache; payloads, references and ordering indexes live on disk.
"""
from __future__ import annotations

import ctypes
import errno
import json
import os
import re
import shlex
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

import ijson

from .ast_recovery import recover_run
from .build import ast_command
from .config import Config
from .model import SCHEMA, digest, identity, supports_schema

PROVENANCE_FORMAT = "gki-surface/ast-merge-provenance"
BUILD_FORMAT = "gki-surface/ast-merge-build-evidence"
RUN_FORMAT = "gki-surface/ast-merge-run-evidence"
REPORT_FORMAT = "gki-surface/ast-merge-report"
PROFILE = "local-build-v1"
_MISSING = object()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def items(path, prefix):
    with Path(path).open("rb") as stream:
        yield from ijson.items(stream, prefix, use_float=True)


def value(path, prefix, default=_MISSING):
    iterator = items(path, prefix)
    try:
        result = next(iterator, _MISSING)
    finally:
        iterator.close()
    if result is _MISSING:
        require(default is not _MISSING, f"Missing {prefix}: {path}")
        return default
    return result


def layout(path, arrays=(), fields=()):
    """Check the whole JSON syntax and top-level shape without materializing arrays."""
    keys, pending, depth = set(), None, 0
    with Path(path).open("rb") as stream:
        for event, datum in ijson.basic_parse(stream, use_float=True):
            if depth == 0:
                require(event == "start_map", f"Expected JSON object: {path}")
            if depth == 1 and event == "map_key":
                require(datum not in keys, f"Duplicate JSON field {datum}: {path}")
                keys.add(datum)
                pending = datum
            elif depth == 1 and pending is not None:
                if pending in arrays:
                    require(event == "start_array", f"Expected array {pending}: {path}")
                pending = None
            if event in {"start_map", "start_array"}:
                depth += 1
            elif event in {"end_map", "end_array"}:
                depth -= 1
    require(set(arrays) | set(fields) <= keys, f"Missing required JSON fields: {path}")


def versioned(path, expected):
    require(value(path, "format") == expected and type(value(path, "version")) is int
            and value(path, "version") == 1, f"Unsupported evidence format/version: {path}")


def validate_ast_record(kind, record):
    """Validate one summarize_ast/extract_ast record before the Analyzer boundary.

    Nullable locations and unresolved binding/object-expression values are real
    producer outputs. Extra fields are preserved for gki-surface/1 compatibility;
    the required fields that consumers dereference still have concrete types.
    This never materializes another record or any top-level evidence array.
    """
    require(isinstance(record, dict), "Malformed AST evidence record")
    for field in ("path", "name", "command_id", "translation_unit"):
        require(isinstance(record.get(field), str) and record[field],
                f"Malformed AST evidence {field}")
    sha = record.get("source_sha256")
    require(isinstance(sha, str) and len(sha) == 64
            and all(char in "0123456789abcdef" for char in sha),
            "Invalid evidence source hash")
    require("line" in record and (record["line"] is None or type(record["line"]) is int),
            "Malformed AST evidence line")
    if kind == "facts":
        require(isinstance(record.get("struct"), str) and record["struct"],
                "Malformed AST fact struct")
        bindings = record.get("bindings")
        require(isinstance(bindings, dict)
                and all(isinstance(key, str) and (value is None or isinstance(value, str))
                        for key, value in bindings.items()), "Malformed AST fact bindings")
        return
    require(kind == "functions", "Unsupported AST evidence kind")
    require(type(record.get("trivial_stub")) is bool and isinstance(record.get("calls"), list),
            "Malformed AST function trivial_stub/calls")
    for call in record["calls"]:
        require(isinstance(call, dict) and isinstance(call.get("kind"), str)
                and call["kind"] in {"DIRECT", "TYPED_INDIRECT"},
                "Malformed AST function call kind")
        require("line" in call and (call["line"] is None or type(call["line"]) is int),
                "Malformed AST function call line")
        if call["kind"] == "DIRECT":
            require(isinstance(call.get("function"), str) and call["function"],
                    "Malformed AST DIRECT call function")
        else:
            require(all(isinstance(call.get(field), str) and call[field]
                        for field in ("struct", "field")), "Malformed AST TYPED_INDIRECT call target")
            require("object_expression" in call
                    and (call["object_expression"] is None or isinstance(call["object_expression"], str)),
                    "Malformed AST TYPED_INDIRECT object_expression")


def absolute(path):
    require(isinstance(path, str) and Path(path).is_absolute(), "Evidence path must be absolute")
    return Path(path)


def forced_header_arguments(arguments, executed_arguments):
    """Recognize separate options; refuse opaque forwarding, never search headers."""
    # Check the actual driver options, before the recorder's four AST flags.
    # Dependency-only -Wp options removed by ast_command cannot open headers.
    opaque = ("-Wp,", "-Xpreprocessor", "-Xarch_", "-Xclang", "-Xopenmp-target")
    for option in executed_arguments[1:]:
        require(not option.startswith(opaque), f"Unsupported compiler option forwarding: {option}")
    result = []
    index = 1
    while index < len(arguments):
        option = arguments[index]
        if option in {"-include", "-imacros"}:
            require(index + 1 < len(arguments), "Missing forced-header operand")
            result.append((index, option, arguments[index + 1]))
            index += 2
        else:
            require(not option.startswith(("-include", "-imacros")),
                    f"Unsupported forced-header option: {option}")
            index += 1
    return result


def clang_forced_header_paths(trace, directory, source):
    """Stream Clang -E -dI root directives and their actual file-entry markers.

    This is a deliberately narrow trace grammar, not Clang's search algorithm.
    Ambiguous/unsupported traces fail instead of guessing a pathname. Memory is
    one trace line and a pending directive, independent of preprocessor size.
    """
    quoted = r'"(?:[^"\\]|\\.)*"'
    marker = re.compile(r'^# [0-9]+ (' + quoted + r')((?: [0-9]+)*)\s*$')
    directive = re.compile(r'^#(include|__include_macros) (' + quoted
                           + r') /\* clang -E -dI \*/\s*$')
    current, pending = None, None
    initial, returned = False, False
    source = source.resolve()

    def decode(token):
        try:
            decoded = json.loads(token)
        except ValueError as error:
            raise ValueError("Unsupported forced-header trace filename escape") from error
        require(isinstance(decoded, str) and decoded and "\x00" not in decoded,
                "Invalid forced-header trace filename")
        return decoded

    def resolve(name):
        path = Path(name)
        return (path if path.is_absolute() else directory / path).resolve()

    with Path(trace).open(encoding="utf-8") as stream:
        for line in stream:
            match = marker.fullmatch(line)
            if not initial:
                if not line.strip():
                    continue
                require(match is not None, "Missing primary source initial marker in forced-header trace")
            if match:
                previous, current = current, decode(match[1])
                flags = match[2].split()
                if not initial:
                    require(resolve(current) == source and not flags,
                            "Forced-header trace primary source does not match actual TU")
                    initial = True
                elif not returned and previous == "<built-in>" and "2" in flags and not current.startswith("<"):
                    require(resolve(current) == source and "1" not in flags,
                            "Forced-header trace primary source return does not match actual TU")
                    returned = True
                if pending is not None and "1" in flags and not current.startswith("<"):
                    yield pending, resolve(current)
                    pending = None
                elif pending is not None:
                    require(current == "<built-in>" and not flags,
                            "Ambiguous forced-header resolution marker")
                continue
            if current == "<built-in>" and line.startswith(("#include", "#__include_macros")):
                match = directive.fullmatch(line)
                require(match is not None and pending is None and not returned,
                        "Unsupported/ambiguous forced-header resolution")
                pending = ("-include" if match[1] == "include" else "-imacros", decode(match[2]))
    require(pending is None, "Missing forced-header resolution file entry")
    require(initial and returned, "Missing primary source initial/return marker in forced-header trace")


def launcher_path(executable, cwd):
    if os.sep in executable:
        return (Path(executable) if Path(executable).is_absolute() else Path(cwd) / executable).resolve()
    search = os.pathsep.join(str(Path(p) if Path(p).is_absolute() else Path(cwd) / p) for p in os.get_exec_path())
    found = shutil.which(executable, path=search)
    return Path(found).resolve() if found else None


def publish_directory(stage: Path, output: Path):
    """Linux renameat2(RENAME_NOREPLACE): atomic publication AND no replacement."""
    if not sys.platform.startswith("linux"):
        raise OSError(errno.ENOTSUP, "Atomic no-replace publication requires Linux")
    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, "renameat2", None)
    if rename is None:
        raise OSError(errno.ENOTSUP, "renameat2 is unavailable; no overwrite fallback")
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    # AT_FDCWD = -100, RENAME_NOREPLACE = 1 (Linux UAPI).
    if rename(-100, os.fsencode(stage), -100, os.fsencode(output), 1) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(output))


class CheckedInputs:
    def __init__(self, db):
        self.db = db
        db.execute("CREATE TABLE inputs(path TEXT PRIMARY KEY, resolved TEXT, sha TEXT, stamp TEXT)")
        db.execute("CREATE TABLE unavailable(path TEXT PRIMARY KEY, resolved TEXT)")
        db.execute("CREATE TABLE missing_launchers(executable TEXT, directory TEXT, PRIMARY KEY(executable,directory))")

    @staticmethod
    def stamp(path):
        stat = path.stat()
        return encoded((stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))

    def observe(self, path, expected=None):
        path = Path(path).absolute()
        require(path.is_file(), f"Required input file is unavailable: {path}")
        resolved, before = str(path.resolve()), self.stamp(path)
        row = self.db.execute("SELECT resolved,sha,stamp FROM inputs WHERE path=?", (str(path),)).fetchone()
        if row is None:
            actual = digest(path)
            require(self.stamp(path) == before and str(path.resolve()) == resolved,
                    f"Input changed while hashing: {path}")
            self.db.execute("INSERT INTO inputs VALUES(?,?,?,?)", (str(path), resolved, actual, before))
        else:
            require((resolved, before) == (row[0], row[2]), f"Input changed: {path}")
            actual = row[1]
        if expected is not None:
            require(isinstance(expected, str) and actual == expected, f"Input hash mismatch: {path}")
        return {"path": str(path), "sha256": actual}

    def reference(self, reference):
        require(isinstance(reference, dict) and {"path", "sha256"} <= reference.keys(), "Invalid evidence reference")
        require(isinstance(reference["sha256"], str) and len(reference["sha256"]) == 64,
                "Missing evidence SHA-256")
        return self.observe(absolute(reference["path"]), reference["sha256"])

    def verify(self):
        for path, resolved, expected, stamp in self.db.execute("SELECT * FROM inputs"):
            p = Path(path)
            require(p.is_file() and str(p.resolve()) == resolved and self.stamp(p) == stamp
                    and digest(p) == expected and self.stamp(p) == stamp, f"Input changed before publication: {path}")
        for path, resolved in self.db.execute("SELECT * FROM unavailable"):
            require(not Path(path).is_file() and str(Path(path).resolve()) == resolved,
                    f"Unavailable input appeared/changed: {path}")
        for executable, directory in self.db.execute("SELECT * FROM missing_launchers"):
            require(launcher_path(executable, directory) is None, "Previously missing launcher appeared in PATH")

    def unavailable(self, path):
        path = absolute(str(path))
        require(not path.is_file(), f"Previously unavailable input is now present: {path}")
        self.db.execute("INSERT OR IGNORE INTO unavailable VALUES(?,?)", (str(path), str(path.resolve())))


class Merger:
    def __init__(self, db, checked):
        self.db, self.checked = db, checked
        self.bytes_written = 0
        self.counts = {"OK": 0, "COMPILER_ERROR": 0, "AST_ERROR": 0}
        self.records = {"entries": 0, "facts": 0, "functions": 0}
        db.executescript("""
            CREATE TABLE commands(idx INTEGER PRIMARY KEY, id TEXT UNIQUE, original TEXT,
                                  run INTEGER, recovered TEXT, entry TEXT);
            CREATE TABLE observations(run INTEGER, role TEXT, payload TEXT);
            CREATE TABLE records(kind TEXT, idx INTEGER, seq INTEGER, payload TEXT);
            CREATE INDEX ordering ON records(kind,idx,seq);
            CREATE TABLE diagnostics(idx INTEGER PRIMARY KEY, payload TEXT, seen INTEGER DEFAULT 0);
            CREATE TABLE runs(idx INTEGER PRIMARY KEY, directory TEXT UNIQUE, run_id TEXT UNIQUE, payload TEXT);
            CREATE TABLE evidence_runs(directory TEXT PRIMARY KEY, run_id TEXT, reference TEXT);
            CREATE TABLE header_inventory(path TEXT PRIMARY KEY);
        """)

    def payload(self, data):
        result = encoded(data)
        self.bytes_written += len(result.encode("utf-8"))
        return result

    def read_build(self, path):
        self.build_ref = self.checked.observe(path)
        layout(path, ("commands", "diagnostics", "artifacts"), ("schema", "kind", "source_root", "config", "compile_database", "target"))
        require(supports_schema(value(path, "schema")) and value(path, "kind") == "build", "Expected original build file")
        self.source = absolute(value(path, "source_root")).resolve()
        self.config = value(path, "config")
        self.compdb = value(path, "compile_database")
        self.target = value(path, "target")
        self.checked.reference(self.config)
        self.checked.reference(self.compdb)
        require(Config.load(Path(self.config["path"]), complete=self.config.get("kind") == "final").values == self.config.get("values"),
                "Build config values differ from the referenced config file")
        self.build_path = path
        for number, command in enumerate(items(path, "commands.item")):
            require(isinstance(command, dict) and {"id", "file", "directory", "arguments", "source_sha256", "module"} <= command.keys(), "Malformed build command")
            require(isinstance(command["id"], str) and isinstance(command["file"], str)
                    and isinstance(command["arguments"], list) and command["arguments"]
                    and all(isinstance(a, str) for a in command["arguments"]), "Invalid original command arguments")
            source = (self.source / command["file"]).resolve()
            require(source.is_relative_to(self.source), "Build source outside source_root")
            absolute(command["directory"])
            require(type(command["module"]) is bool, "Invalid build module flag")
            require(command["id"] == identity(str(source), command["arguments"]), "Build command ID mismatch")
            if command["source_sha256"] is not None:
                self.checked.observe(source, command["source_sha256"])
            try:
                self.db.execute("INSERT INTO commands(idx,id,original) VALUES(?,?,?)", (number, command["id"], self.payload(command)))
            except sqlite3.IntegrityError as error:
                raise ValueError("Duplicate expected command ID") from error
        self.command_count = self.db.execute("SELECT count(*) FROM commands").fetchone()[0]
        require(self.command_count > 0, "No original build commands")
        for row in items(path, "diagnostics.item"):
            require(type(row.get("entry")) is int and row["entry"] >= 0, "Invalid import diagnostic index")
            try:
                self.db.execute("INSERT INTO diagnostics(idx,payload) VALUES(?,?)", (row["entry"], self.payload(row)))
            except sqlite3.IntegrityError as error:
                raise ValueError("Duplicate import diagnostic") from error
        self.reconcile_database()

    def reconcile_database(self):
        imported = total = 0
        path = Path(self.compdb["path"])
        # The compilation database itself is an array, unlike the other files.
        with path.open("rb") as stream:
            first = next(ijson.basic_parse(stream), None)
        require(first == ("start_array", None), "Compilation database must be an array")
        for index, raw in enumerate(items(path, "item")):
            total += 1
            reason, outside = None, None
            try:
                require(isinstance(raw, dict), "entry must be an object")
                require(all(isinstance(raw[k], str) for k in ("directory", "file")), "path must be a string")
                cwd = Path(raw["directory"])
                cwd = (cwd if cwd.is_absolute() else path.parent / cwd).resolve()
                source = Path(raw["file"])
                source = (source if source.is_absolute() else cwd / source).resolve()
                if not source.is_relative_to(self.source):
                    reason, outside = "OUTSIDE_COMMON_SOURCE", str(source)
                else:
                    args = raw.get("arguments") or shlex.split(raw["command"])
                    require(isinstance(args, list) and all(isinstance(a, str) for a in args), "Invalid command arguments")
                    output = args[args.index("-o") + 1] if "-o" in args else raw.get("output")
                    normalized = {"id": identity(str(source), args), "file": source.relative_to(self.source).as_posix(),
                                  "directory": str(cwd), "arguments": args, "output": output,
                                  "module": any(a == "-DMODULE" or a.startswith("-DMODULE=") for a in args),
                                  "source_sha256": self.checked.observe(source)["sha256"] if source.is_file() else None}
            except (KeyError, ValueError, IndexError, OSError):
                reason = "INVALID_COMPILE_COMMAND"
            if reason:
                found = self.db.execute("SELECT payload FROM diagnostics WHERE idx=?", (index,)).fetchone()
                require(found is not None, f"Unreported compilation database exclusion: {index}")
                diagnostic = json.loads(found[0])
                require(diagnostic["reason"] == reason and (outside is None or diagnostic.get("file") == outside),
                        "Compilation database exclusion mismatch")
                self.db.execute("UPDATE diagnostics SET seen=1 WHERE idx=?", (index,))
            else:
                found = self.db.execute("SELECT original FROM commands WHERE idx=?", (imported,)).fetchone()
                require(found is not None and json.loads(found[0]) == normalized, "Original database/build command mismatch")
                imported += 1
        require(imported == self.command_count and not self.db.execute("SELECT 1 FROM diagnostics WHERE seen=0").fetchone(),
                "Original database/build counts mismatch")
        self.database_count = total

    def recover(self, runs):
        for number, path in enumerate(runs):
            require(path.is_dir(), f"Missing run directory: {path}")
            refs = {name: self.checked.observe(path / name) for name in
                    ("run-input.json", "run-events.jsonl", "run-record.json", "manifest.json")}

            def command_callback(command):
                index = command.get("build_command_index")
                require(type(index) is int, "Invalid original command index")
                row = self.db.execute("SELECT original,run FROM commands WHERE idx=?", (index,)).fetchone()
                require(row is not None, "Unexpected command index")
                expected = json.loads(row[0])
                require(row[1] is None, "Duplicate command across runs")
                require(all(command.get(k) == expected[k] for k in ("id", "file", "arguments"))
                        and command.get("requested_directory") == expected["directory"]
                        and command.get("directory") == str(Path(expected["directory"]).resolve()), "Command metadata/reference mismatch")
                self.db.execute("UPDATE commands SET run=?,recovered=? WHERE idx=?", (number, self.payload(command), index))

            def observation_callback(row):
                self.db.execute("INSERT INTO observations VALUES(?,?,?)", (number, row["role"], self.payload(row)))

            restored = recover_run(path, on_command=command_callback, on_observation=observation_callback)
            require(restored["state"] == "FINISHED" and restored["tail_bytes"] == 0
                    and restored["manifest_state"] == "COMMITTED", "Run is not FINISHED/COMMITTED with a complete journal")
            header = restored["header"]
            require(restored["completed_count"] == header["command_count"], "Incomplete selected commands")
            require(header["build_input"].get("representation") == "FILE_BYTES"
                    and header["build_input"].get("sha256") == self.build_ref["sha256"], "Original build FILE_BYTES hash mismatch")
            require(header["source_root"] == str(self.source) and header["config_sha256"] == self.config["sha256"], "Run config/source mismatch")
            try:
                self.db.execute("INSERT INTO runs VALUES(?,?,?,?)", (number, str(path), header["run_id"], self.payload({
                    "directory": str(path), "run_id": header["run_id"], "records": refs,
                    "cli_directory": header["cli_directory"],
                    "counts": restored["counts"], "completed_count": restored["completed_count"],
                    "journal": restored["journal"]})))
            except sqlite3.IntegrityError as error:
                raise ValueError("Duplicate run directory or run ID") from error
        missing = self.db.execute("SELECT idx,id FROM commands WHERE run IS NULL LIMIT 1").fetchone()
        require(missing is None, f"Missing expected commands from original build; first missing: {missing}")

    def same_reference(self, ref, expected):
        actual = self.checked.reference(ref)
        wanted = self.checked.reference(expected)
        require(actual == wanted, "Evidence reference does not match original build")

    def provenance(self, path):
        self.provenance_ref = self.checked.observe(path)
        layout(path, ("runs",), ("format", "version", "profile", "build", "build_evidence"))
        versioned(path, PROVENANCE_FORMAT)
        require(value(path, "profile") == PROFILE, "Unsupported provenance profile")
        self.same_reference(value(path, "build"), self.build_ref)
        build_ref = value(path, "build_evidence")
        proof = Path(self.checked.reference(build_ref)["path"])
        layout(proof, ("artifacts",), ("format", "version", "source_root", "target", "config", "compile_database", "invocation"))
        versioned(proof, BUILD_FORMAT)
        require(value(proof, "source_root") == str(self.source) and value(proof, "target") == self.target,
                "Build provenance source/target mismatch")
        self.same_reference(value(proof, "config"), self.config)
        self.same_reference(value(proof, "compile_database"), self.compdb)
        invocation = value(proof, "invocation")
        require(isinstance(invocation, dict) and type(invocation.get("exit_code")) is int and invocation["exit_code"] == 0
                and isinstance(invocation.get("argv"), list) and invocation["argv"]
                and all(isinstance(a, str) for a in invocation["argv"]) and Path(invocation.get("cwd", "")).is_absolute(),
                "Missing successful build invocation evidence")
        original = iter(items(self.build_path, "artifacts.item"))
        for artifact in items(proof, "artifacts.item"):
            expected = next(original, None)
            require(expected is not None, "Unexpected build artifact evidence")
            self.same_reference(artifact, expected)
        require(next(original, None) is None, "Missing build artifact evidence")
        for row in items(path, "runs.item"):
            require(isinstance(row, dict) and {"directory", "run_id", "evidence"} <= row.keys(), "Malformed provenance run")
            directory = str(absolute(row["directory"]).resolve())
            require(self.db.execute("SELECT 1 FROM runs WHERE directory=? AND run_id=?", (directory, row["run_id"])).fetchone(),
                    "Unexpected provenance run reference")
            try:
                self.db.execute("INSERT INTO evidence_runs VALUES(?,?,?)", (directory, row["run_id"], self.payload(row["evidence"])))
            except sqlite3.IntegrityError as error:
                raise ValueError("Duplicate provenance run") from error
        require(self.db.execute("SELECT count(*) FROM evidence_runs").fetchone()[0] == self.db.execute("SELECT count(*) FROM runs").fetchone()[0],
                "Missing run provenance")
        tool_identity = None
        for number, directory, _, _ in self.db.execute("SELECT * FROM runs ORDER BY idx"):
            ref = json.loads(self.db.execute("SELECT reference FROM evidence_runs WHERE directory=?", (directory,)).fetchone()[0])
            evidence = Path(self.checked.reference(ref)["path"])
            # A new locator cannot fabricate an observation that did not exist at AST time.
            linked = False
            for payload, in self.db.execute("SELECT payload FROM observations WHERE run=? AND role='provided_evidence'", (number,)):
                observed = json.loads(payload)["observation"]
                if observed.get("path") == str(evidence) and observed.get("sha256") == ref["sha256"]:
                    linked = observed.get("state") == "HASHED"
            require(linked, "Run provenance evidence was not observed before AST execution")
            layout(evidence, ("tools", "generated_roots", "generated_headers", "commands"),
                   ("format", "version", "build", "build_evidence", "source_root", "config", "compile_database"))
            versioned(evidence, RUN_FORMAT)
            self.same_reference(value(evidence, "build"), self.build_ref)
            self.same_reference(value(evidence, "build_evidence"), build_ref)
            self.same_reference(value(evidence, "config"), self.config)
            self.same_reference(value(evidence, "compile_database"), self.compdb)
            require(value(evidence, "source_root") == str(self.source), "Run provenance source mismatch")
            for role, expected in (("config", self.config), ("compile_database", self.compdb)):
                found = 0
                for payload, in self.db.execute("SELECT payload FROM observations WHERE run=? AND role=?", (number, role)):
                    observed = json.loads(payload)
                    require(observed.get("expected_sha256") == expected["sha256"], "Input observation expected hash mismatch")
                    self.observation(observed["observation"], expected)
                    found += 1
                require(found == 1, f"Missing/duplicate {role} observation")
            tools = {}
            for tool in items(evidence, "tools.item"):
                require(isinstance(tool, dict) and {"launcher", "real_binary", "version"} <= tool.keys(), "Malformed tool evidence")
                launcher = self.checked.reference(tool["launcher"])
                real = self.checked.reference(tool["real_binary"])
                require(os.access(launcher["path"], os.X_OK) and os.access(real["path"], os.X_OK), "Tool is not executable")
                candidate = Path(launcher["path"]).with_name(Path(launcher["path"]).name + ".real")
                expected_real = candidate.resolve() if candidate.is_file() else Path(launcher["path"]).resolve()
                require(Path(real["path"]).resolve() == expected_real, "Tool real_binary is unrelated to launcher")
                if candidate.is_file():
                    self.checked.observe(candidate, real["sha256"])
                else:
                    self.checked.unavailable(candidate)
                version = tool["version"]
                require(isinstance(version, dict) and type(version.get("exit_code")) is int and version["exit_code"] == 0
                        and isinstance(version.get("stdout"), str) and version["stdout"].strip(), "Invalid tool version evidence")
                require(launcher["path"] not in tools, "Duplicate tool evidence")
                tools[launcher["path"]] = (launcher, real, version["stdout"])
            signature = encoded(sorted((a["sha256"], b["sha256"], version) for a, b, version in tools.values()))
            if tools:
                if tool_identity is None:
                    tool_identity = signature
                require(signature == tool_identity, "Tool provenance mismatch across runs")
            self.generated_headers(evidence, number)
            expected_rows = self.db.execute("SELECT idx,original,recovered FROM commands WHERE run=? ORDER BY idx", (number,))
            count = 0
            for declared in items(evidence, "commands.item"):
                require(isinstance(declared, dict), "Malformed run evidence command")
                row = next(expected_rows, None)
                require(row is not None, "Unexpected run evidence command")
                index, original_json, recovered_json = row
                original, recovered = json.loads(original_json), json.loads(recovered_json)
                require(type(declared.get("build_command_index")) is int and declared["build_command_index"] == index
                        and all(declared.get(k) == original[k] for k in ("id", "file", "source_sha256"))
                        and declared.get("directory") == recovered["directory"] and "compiler_override" in declared,
                        "Run evidence command mismatch")
                override = declared["compiler_override"]
                require(override is None or isinstance(override, str), "Invalid compiler override")
                if "ast_command" in recovered:
                    require(recovered["ast_command"] == ast_command(original, override), "Actual AST command mismatch")
                else:
                    require(recovered.get("status") == "AST_ERROR" and "process_returncode" not in recovered
                            and "pid" not in recovered, "Missing actual AST command for an executed process")
                if "launcher" in recovered:
                    observed = recovered["launcher"]
                    argv = recovered["ast_command"]
                    executable = argv[0]
                    cwd = Path(recovered["directory"])
                    resolved = launcher_path(executable, cwd)
                    if observed.get("state") == "UNAVAILABLE":
                        require(recovered.get("status") == "AST_ERROR" and "process_returncode" not in recovered
                                and "pid" not in recovered and resolved is not None
                                and observed.get("path") == str(resolved), "Invalid unavailable launcher observation")
                        self.checked.unavailable(resolved)
                    else:
                        require(resolved is not None and observed.get("path") == str(resolved)
                                and observed.get("path") in tools, "Missing/mismatched launcher tool evidence")
                        self.observation(observed, tools[observed["path"]][0])
                else:
                    require(recovered.get("status") == "AST_ERROR" and "process_returncode" not in recovered,
                            "Missing launcher observation for executed command")
                    require("pid" not in recovered, "Unexplained PID without launcher observation")
                    if "ast_command" in recovered:
                        executable = recovered["ast_command"][0]
                        require(recovered.get("launcher_lookup") == "NOT_FOUND"
                                and launcher_path(executable, recovered["directory"]) is None,
                                "Unexplained missing launcher observation")
                        self.db.execute("INSERT OR IGNORE INTO missing_launchers VALUES(?,?)", (executable, recovered["directory"]))
                if original["source_sha256"] is not None:
                    self.observation(recovered.get("source", {}), {"path": str(self.source / original["file"]), "sha256": original["source_sha256"]})
                else:
                    observed = recovered.get("source", {})
                    source = (self.source / original["file"]).resolve()
                    require(recovered.get("status") == "AST_ERROR" and observed.get("state") == "UNAVAILABLE"
                            and observed.get("path") == str(source), "Invalid unavailable source observation")
                    self.checked.unavailable(source)
                require(recovered.get("expected_source_sha256") == original["source_sha256"], "Expected source hash mismatch")
                self.forced_headers(original, recovered, number, declared)
                count += 1
            require(next(expected_rows, None) is None and count > 0, "Missing run evidence commands")

    def observation(self, observed, reference):
        require(isinstance(observed, dict) and observed.get("path") == str(Path(reference["path"]).resolve())
                and observed.get("sha256") == reference["sha256"]
                and observed.get("state") in {"HASHED", "OBSERVED_AFTER_HANDLING"}, "Observation provenance mismatch")
        self.checked.reference(reference)

    def generated_headers(self, evidence, run):
        self.db.execute("DELETE FROM header_inventory")
        roots = []
        for name in items(evidence, "generated_roots.item"):
            root = absolute(name).resolve()
            require(root.is_dir(), "Missing generated header root")
            require(not any(root == other or root.is_relative_to(other) or other.is_relative_to(root) for other in roots), "Overlapping generated roots")
            roots.append(root)
            for path in root.rglob("*.h"):
                require(path.is_file(), "Invalid generated header")
                self.db.execute("INSERT INTO header_inventory VALUES(?)", (str(path.absolute()),))
        for reference in items(evidence, "generated_headers.item"):
            observed = self.checked.reference(reference)
            require(any(Path(observed["path"]).is_relative_to(root) for root in roots), "Generated header outside declared roots")
            result = self.db.execute("DELETE FROM header_inventory WHERE path=?", (observed["path"],))
            require(result.rowcount == 1, "Unexpected/duplicate generated header")
        require(not self.db.execute("SELECT 1 FROM header_inventory").fetchone(), "Missing generated header inventory evidence")
        # Keep roots for re-enumeration at the end; files added during the merge must be detected too.
        for root in roots:
            self.db.execute("INSERT INTO observations VALUES(?,?,?)", (run, "merge_generated_root", self.payload(str(root))))

    def forced_headers(self, original, recovered, run, declared):
        args = original["arguments"]
        # A preparation/launch failure has not opened headers; do not invent
        # historical observations for it. All executed statuses need evidence.
        if "pid" in recovered or "process_returncode" in recovered:
            options = forced_header_arguments(args, recovered["ast_command"][:-4])
            headers = declared.get("forced_headers", [])
            require(isinstance(headers, list) and len(headers) == len(options),
                    "Missing/unexpected pre-run forced-header evidence")
            if options:
                scan = declared.get("forced_header_scan")
                expected_argv = ast_command(original, declared["compiler_override"])[:-4] + ["-E", "-dI", "-Wno-error"]
                require(isinstance(scan, dict) and scan.get("format") == "gki-surface/clang-forced-header-scan"
                        and type(scan.get("version")) is int and scan["version"] == 1
                        and scan.get("argv") == expected_argv
                        and scan.get("directory") == recovered["directory"]
                        and type(scan.get("exit_code")) is int and scan["exit_code"] == 0,
                        "Missing/invalid pre-run forced-header scan invocation")
                trace = self.checked.reference(scan["stdout"])
                self.checked.reference(scan["stderr"])
                expected = {}
                for header, (index, option, spelling) in zip(headers, options):
                    require(isinstance(header, dict) and type(header.get("argument_index")) is int
                            and header["argument_index"] == index and header.get("option") == option
                            and header.get("spelling") == spelling,
                            "Forced-header argument evidence mismatch")
                    require((option, spelling) not in expected, "Ambiguous duplicate forced-header option")
                    reference = self.checked.reference(header["resolved"])
                    expected[(option, spelling)] = Path(reference["path"]).resolve()
                for key, resolved in clang_forced_header_paths(
                        trace["path"], Path(recovered["directory"]), self.source / original["file"]):
                    require(key in expected and expected.pop(key) == resolved,
                            "Forced-header resolution does not match pre-run evidence")
                require(not expected, "Missing forced-header resolution evidence")
            else:
                require("forced_header_scan" not in declared, "Unexpected forced-header scan evidence")
        # Known generated include directories in the real invocation cannot be silently omitted.
        for i, arg in enumerate(args):
            name = args[i + 1] if arg in {"-I", "-isystem", "-iquote"} and i + 1 < len(args) else arg[2:] if arg.startswith("-I") else None
            if name:
                path = Path(name)
                path = (path if path.is_absolute() else Path(recovered["directory"]) / path).resolve()
                if path.is_dir() and "generated" in path.parts:
                    require(self.db.execute("SELECT 1 FROM observations WHERE run=? AND role='merge_generated_root' AND payload=?", (run, encoded(str(path)))).fetchone()
                            or any(path.is_relative_to(Path(json.loads(row[0]))) for row in self.db.execute("SELECT payload FROM observations WHERE run=? AND role='merge_generated_root'", (run,))),
                            "Generated include directory lacks declared evidence")

    def manifests(self):
        for number, directory, _, run_payload in self.db.execute("SELECT * FROM runs ORDER BY idx"):
            path = Path(directory) / "manifest.json"
            cli_directory = absolute(json.loads(run_payload)["cli_directory"])
            layout(path, ("entries", "facts", "functions"), ("schema", "kind", "source_root", "config_sha256"))
            require(supports_schema(value(path, "schema")) and value(path, "kind") == "ast", "Incompatible AST schema/kind")
            require(value(path, "source_root") == str(self.source) and value(path, "config_sha256") == self.config["sha256"], "Manifest config/source mismatch")
            selected = self.db.execute("SELECT idx,original,recovered FROM commands WHERE run=? ORDER BY idx", (number,))
            for entry in items(path, "entries.item"):
                row = next(selected, None)
                require(row is not None, "Unexpected manifest entry")
                index, original_json, recovered_json = row
                original, recovered = json.loads(original_json), json.loads(recovered_json)
                require(isinstance(entry, dict) and not set(entry) - {"id", "file", "source_sha256", "module", "status", "command", "returncode", "stderr", "error"}, "Unexpected manifest entry fields")
                require(type(entry.get("module")) is bool and all(entry.get(k) == original[k] for k in ("id", "file", "source_sha256", "module")), "Manifest command metadata mismatch")
                require(entry.get("status") == recovered["status"], "Manifest/journal status mismatch")
                require(("command" in entry) == ("ast_command" in recovered)
                        and entry.get("command") == recovered.get("ast_command"), "Manifest/journal AST command mismatch")
                if "returncode" in entry:
                    require(type(entry["returncode"]) is int and entry["returncode"] == recovered.get("process_returncode"), "Manifest/journal return code mismatch")
                else:
                    require(entry["status"] == "AST_ERROR" and ("process_returncode" not in recovered or recovered.get("timed_out") is True), "Missing compiler return code")
                if entry["status"] in {"OK", "COMPILER_ERROR"}:
                    require("returncode" in entry and (entry["returncode"] == 0) == (entry["status"] == "OK"), "Compiler status mismatch")
                    require(recovered.get("compiler_status") == entry["status"] and not recovered.get("timed_out"),
                            "Missing/inconsistent observed compiler status")
                    require("stderr" in recovered and "stderr" in entry, "Missing observed stderr reference")
                if "error" in recovered:
                    require(entry.get("error") == recovered["error"], "Manifest/journal error mismatch")
                else:
                    require("error" not in entry, "Invented manifest error")
                stderr = recovered.get("stderr")
                if stderr is not None:
                    ref = {"path": stderr["path"], "sha256": stderr.get("sha256")}
                    require(stderr.get("state") == "OBSERVED_AFTER_HANDLING", "Unobserved stderr")
                    self.checked.reference(ref)
                    if "stderr" in entry:
                        stderr_path = Path(entry["stderr"])
                        stderr_path = (stderr_path if stderr_path.is_absolute() else cli_directory / stderr_path).resolve()
                        require(stderr_path == Path(ref["path"]).resolve(), "Manifest/journal stderr mismatch")
                        # A relative source reference must still work from the merged output's reader.
                        entry["stderr"] = str(stderr_path)
                    if entry["status"] in {"OK", "COMPILER_ERROR"}:
                        require("stderr" in entry, "Missing manifest stderr reference")
                else:
                    require("stderr" not in entry, "Invented stderr reference")
                self.db.execute("UPDATE commands SET entry=? WHERE idx=?", (self.payload(entry), index))
                self.counts[entry["status"]] += 1
                self.records["entries"] += 1
            require(next(selected, None) is None, "Missing manifest entries")
            for kind in ("facts", "functions"):
                for sequence, fact in enumerate(items(path, kind + ".item")):
                    validate_ast_record(kind, fact)
                    row = self.db.execute("SELECT idx,original,recovered FROM commands WHERE id=? AND run=?", (fact.get("command_id"), number)).fetchone()
                    require(row is not None, "Orphan evidence reference")
                    index, original_json, recovered_json = row
                    original = json.loads(original_json)
                    require(fact.get("translation_unit") == original["file"], "Translation unit mismatch")
                    recovered = json.loads(recovered_json)
                    require(recovered.get("process_returncode") == 0 and recovered.get("compiler_status") == "OK",
                            "Evidence attached to command without successful compiler processing")
                    source = self.source / fact.get("path", "")
                    require(source.resolve().is_relative_to(self.source) and isinstance(fact.get("source_sha256"), str), "Invalid evidence source path/hash")
                    self.checked.observe(source, fact["source_sha256"])
                    self.db.execute("INSERT INTO records VALUES(?,?,?,?)", (kind, index, sequence, self.payload(fact)))
                    self.records[kind] += 1

    def verify_roots(self):
        for root_json, in self.db.execute("SELECT DISTINCT payload FROM observations WHERE role='merge_generated_root'"):
            root = Path(json.loads(root_json))
            require(root.is_dir(), "Generated header root disappeared")
            for path in root.rglob("*.h"):
                require(self.db.execute("SELECT 1 FROM inputs WHERE path=?", (str(path.absolute()),)).fetchone(), "Generated header inventory changed")

    def write_output(self, directory, elapsed):
        def write_file(path, header, arrays):
            with path.open("w", encoding="utf-8", newline="\n") as stream:
                stream.write(encoded(header)[:-1])
                for key, rows in arrays:
                    stream.write("," + encoded(key) + ":[")
                    separator = ""
                    for row in rows:
                        stream.write(separator + row)
                        separator = ","
                    stream.write("]")
                stream.write("}\n")
            self.bytes_written += path.stat().st_size

        manifest = directory / "manifest.json"
        write_file(manifest, {"schema": SCHEMA, "kind": "ast", "source_root": str(self.source), "config_sha256": self.config["sha256"]}, [
            ("entries", (r[0] for r in self.db.execute("SELECT entry FROM commands ORDER BY idx"))),
            ("facts", (r[0] for r in self.db.execute("SELECT payload FROM records WHERE kind='facts' ORDER BY idx,seq"))),
            ("functions", (r[0] for r in self.db.execute("SELECT payload FROM records WHERE kind='functions' ORDER BY idx,seq"))),
        ])
        excluded = self.db.execute("SELECT count(*) FROM diagnostics").fetchone()[0]
        report = {"format": REPORT_FORMAT, "version": 1, "profile": PROFILE, "validation_status": "VALID",
                  "build": self.build_ref, "provenance": self.provenance_ref,
                  "build_evidence": value(Path(self.provenance_ref["path"]), "build_evidence"),
                  "manifest": {"path": "manifest.json", "sha256": digest(manifest)},
                  "counts": self.counts, "build_command_count": self.command_count,
                  "original_database_count": self.database_count, "excluded_count": excluded,
                  "all_build_commands_ok": self.counts["OK"] == self.command_count,
                  "original_database_complete": excluded == 0 and self.counts["OK"] == self.command_count,
                  "scope": {"tools": "Declared launcher and real binary hashes and recorded version only; not all runtime libraries",
                            "headers": "Declared generated roots and referenced source/header files; not all transitive includes",
                            "stderr": "Original files remain required; relative references resolved against original cli_directory; no distribution copy",
                            "consistency": "Quiescent input required; before/after hashes are not a multi-file transaction",
                            "durability": "No fsync/power-loss guarantee", "analyzer_memory": "Unchanged"},
                  "metrics": {"bytes_written": self.bytes_written, "elapsed_seconds": elapsed,
                              "elapsed_seconds_scope": "Validation/spooling before output write, final input recheck and publication",
                              "records": self.records}}

        def mappings():
            for index, original_json, run, recovered_json in self.db.execute("SELECT idx,original,run,recovered FROM commands ORDER BY idx"):
                original, restored = json.loads(original_json), json.loads(recovered_json)
                result = {"build_command_index": index, "id": original["id"], "file": original["file"],
                          "run_index": run, "selection_index": restored["selection_index"], "status": restored["status"]}
                for key in ("process_returncode", "error_type", "error", "stderr"):
                    if key in restored:
                        result[key] = restored[key]
                yield self.payload(result)

        # Report bytes are excluded from this pre-report counter; state that precisely.
        report["metrics"]["bytes_written_scope"] = "Logical staged SQLite JSON payloads plus manifest bytes; excludes report, SQLite pages, source reads"
        write_file(directory / "merge-report.json", report, [
            ("runs", (r[0] for r in self.db.execute("SELECT payload FROM runs ORDER BY idx"))),
            ("run_evidence", (encoded({"directory": d, "run_id": r, "evidence": json.loads(ref)})
                              for d, r, ref in self.db.execute("SELECT * FROM evidence_runs ORDER BY directory"))),
            ("commands", mappings()),
            ("excluded", (encoded(dict(json.loads(r[0]), ast_status="NOT_SCHEDULED")) for r in self.db.execute("SELECT payload FROM diagnostics ORDER BY idx"))),
            ("checked_inputs", (encoded({"path": p, "resolved_path": r, "sha256": h, "observation_stage": "MERGE_VALIDATION"})
                                for p, r, h in self.db.execute("SELECT path,resolved,sha FROM inputs ORDER BY path"))),
            ("unavailable_inputs", (encoded({"path": p, "resolved_path": r, "state": "UNAVAILABLE", "observation_stage": "MERGE_VALIDATION"})
                                    for p, r in self.db.execute("SELECT * FROM unavailable ORDER BY path"))),
        ])
        return report


def protected_input_paths(build_path, runs, provenance_path):
    """Read safety metadata before creating a spool anywhere near an input.

    These paths are conservative protections, not evidence approval. Full hash,
    contents and provenance validation still happens later. Arrays/journals are
    streamed so the safety pass does not materialize all commands or records.
    """
    yield build_path
    yield provenance_path
    yield absolute(value(build_path, "source_root"))
    for key in ("config.path", "compile_database.path", "artifacts.item.path"):
        for path in items(build_path, key):
            yield absolute(path)
    build_evidence = absolute(value(provenance_path, "build_evidence.path"))
    yield build_evidence
    for row in items(provenance_path, "runs.item"):
        require(isinstance(row, dict) and isinstance(row.get("evidence"), dict),
                "Malformed provenance run safety metadata")
        evidence = absolute(row["evidence"]["path"])
        yield evidence
        for path in items(evidence, "generated_roots.item"):
            yield absolute(path)
        for path in items(evidence, "generated_headers.item.path"):
            yield absolute(path)
        for command in items(evidence, "commands.item"):
            require(isinstance(command, dict), "Malformed command safety metadata")
            forced = command.get("forced_headers", [])
            require(isinstance(forced, list), "Malformed forced-header safety metadata")
            for header in forced:
                require(isinstance(header, dict) and isinstance(header.get("resolved"), dict),
                        "Malformed forced-header path safety metadata")
                yield absolute(header["resolved"]["path"])
            scan = command.get("forced_header_scan")
            if scan is not None:
                require(isinstance(scan, dict), "Malformed header-scan safety metadata")
                for name in ("stdout", "stderr"):
                    yield absolute(scan[name]["path"])
        for tool in items(evidence, "tools.item"):
            require(isinstance(tool, dict), "Malformed tool safety metadata")
            launcher = absolute(tool["launcher"]["path"])
            yield launcher
            yield absolute(tool["real_binary"]["path"])
            # An absent .real candidate is an observed input too. Publishing a
            # directory at/below it must not change the meaning of UNAVAILABLE.
            yield launcher.with_name(launcher.name + ".real")
    for run in runs:
        yield run
        with (run / "run-events.jsonl").open("rb") as stream:
            for raw in stream:
                # The recovery pass will validate event shape and transitions.
                # Here we only protect paths explicitly observed as absent.
                event = json.loads(raw)
                require(isinstance(event, dict), "Malformed journal safety metadata")
                delta = event.get("delta", {})
                if isinstance(delta, dict):
                    for role in ("source", "launcher", "stderr"):
                        observed = delta.get(role)
                        if isinstance(observed, dict) and observed.get("state") == "UNAVAILABLE":
                            yield absolute(observed["path"])
                observed = event.get("observation")
                if isinstance(observed, dict) and observed.get("state") == "UNAVAILABLE":
                    yield absolute(observed["path"])


def ensure_output_is_separate(out, paths):
    for path in paths:
        path = Path(path).resolve()
        require(not out.is_relative_to(path) and not path.is_relative_to(out),
                f"Output overlaps an input: {path}")


def merge_ast(build_path: Path, runs: list[Path], provenance_path: Path, out: Path) -> dict:
    """Merge complete, disjoint v2 runs; return small report metadata, never AST arrays."""
    started = time.monotonic()
    build_path, provenance_path = Path(build_path).absolute(), Path(provenance_path).absolute()
    out = Path(out).absolute()
    require(not os.path.lexists(out), f"Output already exists: {out}")
    require(out.parent.is_dir(), "Output parent directory must already exist")
    out = out.parent.resolve() / out.name
    runs = [Path(p).resolve() for p in runs]
    require(runs, "At least one run is required")
    try:
        # No tempfile/mkdir may precede this read-only pass: out.parent itself
        # may be inside source_root or an external generated-header tree.
        ensure_output_is_separate(out, protected_input_paths(build_path, runs, provenance_path))
        with tempfile.TemporaryDirectory(prefix=".ast-merge-", dir=out.parent) as temporary:
            work = Path(temporary)
            db = sqlite3.connect(work / "spool.sqlite3")
            try:
                db.execute("PRAGMA journal_mode=OFF")
                db.execute("PRAGMA synchronous=OFF")
                db.execute("PRAGMA temp_store=FILE")
                db.execute("PRAGMA cache_size=-2048")
                checked = CheckedInputs(db)
                merger = Merger(db, checked)
                merger.read_build(build_path)
                merger.recover(runs)
                merger.provenance(provenance_path)
                merger.manifests()
                result = work / "result"
                result.mkdir()
                report = merger.write_output(result, time.monotonic() - started)
                checked.verify()
                merger.verify_roots()
                publish_directory(result, out)
                return report
            finally:
                db.close()
    except (KeyError, TypeError, StopIteration, ijson.JSONError, sqlite3.Error) as error:
        raise ValueError(f"Malformed AST merge input or spool failure: {error}") from error

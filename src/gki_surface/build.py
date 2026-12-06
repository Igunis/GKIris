"""Import immutable build evidence; execute only sanitized Clang AST commands."""
from __future__ import annotations

import json
import gzip
import os
import re
import shlex
import shutil
import signal
import subprocess
import threading
from pathlib import Path

from .config import Config
from .model import SCHEMA, digest, identity


def run_read(argv: list[str], cwd: Path, timeout=60) -> str | None:
    try:
        completed = subprocess.run(argv, cwd=cwd, text=True, capture_output=True, timeout=timeout)
        return completed.stdout.strip() if completed.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def provenance(root: Path) -> dict:
    head = run_read(["git", "--no-optional-locks", "rev-parse", "HEAD"], root)
    status = run_read(["git", "--no-optional-locks", "status", "--porcelain=v1", "--untracked-files=no"], root, 180)
    diff = run_read(["git", "--no-optional-locks", "diff", "--no-ext-diff", "--binary", "HEAD", "--"], root, 180)
    return {"head": head, "tracked_status": status, "tracked_diff": diff,
            "status": "CAPTURED" if head and status is not None and diff is not None else "INCOMPLETE",
            "note": "Full scanned-source hashes additionally cover untracked files and working-tree content."}


def load_commands(path: Path, root: Path, source_aliases: list[Path] | None = None) -> tuple[list[dict], list[dict]]:
    commands, errors = [], []
    aliases = [alias.resolve() for alias in (source_aliases or [])]
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("Compilation database must be an array")
    for i, entry in enumerate(raw):
        try:
            if not isinstance(entry, dict):
                raise ValueError("Compile command entry must be an object")
            for field in ("directory", "file"):
                if not isinstance(entry[field], str):
                    raise ValueError(f"Compile command {field} must be a string")
            directory = Path(entry["directory"])
            if not directory.is_absolute():
                directory = path.parent / directory
            directory = directory.resolve()
            file = Path(entry["file"])
            file = (directory / file).resolve() if not file.is_absolute() else file.resolve()
            mapped_file = file
            if not file.is_relative_to(root):
                mapped_file = next((root / file.relative_to(alias) for alias in aliases
                                    if file.is_relative_to(alias)), None)
                if mapped_file is None:
                    errors.append({"entry": i, "file": str(file), "reason": "OUTSIDE_COMMON_SOURCE"})
                    continue
                if not mapped_file.is_file() or not file.is_file() or digest(file) != digest(mapped_file):
                    errors.append({"entry": i, "file": str(file), "reason": "SOURCE_ALIAS_CONTENT_MISMATCH"})
                    continue
            args = entry.get("arguments") or shlex.split(entry["command"])
            if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
                raise ValueError("Invalid command arguments")
            output = entry.get("output")
            if "-o" in args:
                output = args[args.index("-o") + 1]
            commands.append({"id": identity(str(mapped_file), args), "file": mapped_file.relative_to(root).as_posix(),
                             "directory": str(directory), "arguments": args, "output": output,
                             "module": any(a == "-DMODULE" or a.startswith("-DMODULE=") for a in args),
                             "source_sha256": digest(mapped_file) if mapped_file.is_file() else None})
        except (KeyError, ValueError, IndexError, OSError) as error:
            errors.append({"entry": i, "reason": "INVALID_COMPILE_COMMAND", "error": str(error)})
    return commands, errors


def import_build(root: Path, config_path: Path, compdb: Path | None, artifacts: list[Path],
                 target: str, config_kind="final", capture_git=True,
                 artifact_roles: list[tuple[str, Path]] | None = None,
                 source_aliases: list[Path] | None = None) -> dict:
    root = root.resolve()
    config = Config.load(config_path, complete=config_kind == "final")
    commands, errors = load_commands(compdb.resolve(), root, source_aliases) if compdb else ([], [])
    artifact_records = []
    for role, artifact in [(None, path) for path in artifacts] + list(artifact_roles or []):
        artifact = artifact.resolve()
        if any(row["path"] == str(artifact) for row in artifact_records):
            raise ValueError(f"Duplicate artifact path: {artifact}")
        artifact_records.append({"path": str(artifact), **({"role": role} if role else {}),
                                 "exists": artifact.is_file(),
                                 "sha256": digest(artifact) if artifact.is_file() else None,
                                 "size": artifact.stat().st_size if artifact.is_file() else None})
    return {"schema": SCHEMA, "kind": "build", "source_root": str(root), "target": target,
            "config": {"path": str(config_path.resolve()), "sha256": digest(config_path),
                       "kind": config_kind, "values": config.values},
            "compile_database": {"path": str(compdb.resolve()), "sha256": digest(compdb)} if compdb else None,
            "commands": commands, "diagnostics": errors, "artifacts": artifact_records,
            **({"source_aliases": [str(path.resolve()) for path in source_aliases]}
               if source_aliases else {}),
            "provenance": provenance(root) if capture_git else {"status": "NOT_CAPTURED"},
            "build_status": "ARTIFACTS_PROVIDED" if artifact_records and all(a["exists"] for a in artifact_records) else "BUILD_NOT_VERIFIED",
            "note": "Compilation and supplied artifacts do not alone prove each candidate survived final linkage."}


def ast_command(entry: dict, compiler: str | None = None) -> list[str]:
    args = list(entry["arguments"])
    if args and Path(args[0]).name in {"ccache", "sccache"}:
        args.pop(0)
    if not args or not re.fullmatch(r"clang(?:\+\+)?(?:-\d+)?", Path(args[0]).name):
        raise ValueError("Only direct Clang commands (optionally ccache/sccache) are supported")
    result = [compiler or args[0]]
    i = 1
    while i < len(args):
        arg = args[i]
        if arg.startswith("@") or arg in {"-load", "-plugin", "-add-plugin", "-Xclang"} or arg.startswith(("-fplugin", "--config")):
            raise ValueError(f"Unsafe/unsupported compiler extension: {arg}")
        if arg in {"-o", "-MF", "-MT", "-MQ", "-MJ", "-serialize-diagnostics"}:
            i += 2
            continue
        if arg in {"-c", "-S", "-MD", "-MMD", "-MP", "-MG", "-M", "-MM", "-emit-llvm"} or arg.startswith(("-Wp,-M", "-save-temps")):
            i += 1
            continue
        if any(arg.startswith(prefix) and arg != prefix for prefix in ("-o", "-MF", "-MT", "-MQ", "-MJ")):
            i += 1
            continue
        result.append(arg)
        i += 1
    return result + ["-fsyntax-only", "-Xclang", "-ast-dump=json", "-Wno-error"]


class _AstCompressor(threading.Thread):
    """Drain Clang stdout with bounded buffers; report storage errors to the caller."""

    def __init__(self, source, target):
        super().__init__(daemon=True)
        self.source, self.target, self.error = source, target, None

    def run(self):
        try:
            with self.source, gzip.GzipFile(filename="", fileobj=self.target, mode="wb",
                                           compresslevel=1, mtime=0) as compressed:
                shutil.copyfileobj(self.source, compressed, length=1024 * 1024)
        except Exception as error:
            self.error = error


def extract_ast(build: dict, out: Path, files: list[str] | None = None, compiler: str | None = None,
                timeout: int = 180, progress=None, *, build_input=None, evidence=None,
                compress_ast: bool = False) -> dict:
    if len(build.get("source_roots", {})) > 1:
        raise ValueError("AST replay requires a single component build; use its original build record")
    from .ast_run import AstRunRecord, RecordingError
    from .semantic import summarize_ast
    out.mkdir(parents=True, exist_ok=True)
    selected = [(number, entry) for number, entry in enumerate(build["commands"])
                if not files or entry["file"] in files]
    run = AstRunRecord(build, out, selected, timeout, build_input, evidence)
    if not selected:
        error = ValueError("No matching compilation commands; AST extraction did not run")
        run.finish("PREPARATION_FAILED", error)
        raise error
    if files:
        missing = sorted(set(files) - {entry["file"] for _, entry in selected})
        if missing:
            error = ValueError("Files absent from compilation database: " + ", ".join(missing))
            run.finish("PREPARATION_FAILED", error)
            raise error
    manifest = {"schema": SCHEMA, "kind": "ast", "config_sha256": build["config"]["sha256"],
                "source_root": build["source_root"], "entries": [], "facts": [], "functions": []}
    try:
        for position, (number, entry) in enumerate(selected):
            execution = run.prepare(position, entry, number)
            record = {"id": entry["id"], "file": entry["file"], "source_sha256": entry["source_sha256"],
                      "module": entry["module"]}
            target = out / (entry["id"] + (".ast.json.gz" if compress_ast else ".ast.json"))
            stderr = out / (entry["id"] + ".stderr.txt")
            failure = None
            try:
                command = ast_command(entry, compiler)
                record["command"] = command
                run.prepared(execution, command)
                with target.open("wb") as stdout, stderr.open("w", encoding="utf-8") as errors:
                    run.starting(execution, stderr)
                    process = None
                    compressor = None
                    reaped = False
                    try:
                        process = subprocess.Popen(command, cwd=execution["directory"],
                                                   stdout=subprocess.PIPE if compress_ast else stdout,
                                                   stderr=errors, start_new_session=True)
                        if compress_ast:
                            worker = _AstCompressor(process.stdout, stdout)
                            try:
                                worker.start()
                            except RuntimeError as error:
                                process.stdout.close()
                                raise OSError("Cannot start AST compression") from error
                            compressor = worker
                        run.running(execution, getattr(process, "pid", None))
                        try:
                            code = process.wait(timeout=timeout)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            code = process.wait()
                            reaped = True
                            run.exited(execution, code, timed_out=True)
                            raise
                        reaped = True
                        record["returncode"], record["stderr"] = code, str(stderr)
                        record["status"] = "OK" if code == 0 else "COMPILER_ERROR"
                        run.exited(execution, code)
                    except BaseException as error:
                        # The child owns a separate session. Reap our direct child
                        # on every abort, including record failures and Ctrl+C.
                        if process is not None and not reaped:
                            try:
                                try:
                                    process.kill()
                                except ProcessLookupError:
                                    pass
                                finally:
                                    process.wait()
                            except OSError as cleanup_error:
                                raise error from cleanup_error
                        raise
                    finally:
                        if process is not None and compress_ast:
                            # Popen created a private session/group. Descendants
                            # may still own stdout even after the leader exits;
                            # terminate that group before waiting for pipe EOF.
                            try:
                                os.killpg(process.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                            if compressor is None:
                                process.stdout.close()
                        if compressor is not None:
                            compressor.join()
                    if compressor is not None and compressor.error is not None:
                        raise OSError(f"AST compression failed: {compressor.error}") from compressor.error
                if code == 0:
                    facts, functions = summarize_ast(target, Path(build["source_root"]), entry["file"],
                                                     directory=Path(execution["directory"]),
                                                     source_aliases=[Path(path) for path in build.get("source_aliases", [])])
                    for item in facts + functions:
                        item["translation_unit"] = entry["file"]
                        item["command_id"] = entry["id"]
                    hashes = {}
                    for item in facts + functions:
                        if item["path"] not in hashes:
                            hashes[item["path"]] = digest(Path(build["source_root"]) / item["path"])
                        item["source_sha256"] = hashes[item["path"]]
                    manifest["facts"].extend(facts)
                    manifest["functions"].extend(functions)
                    # The compact summary is the durable artifact; avoid multi-GB AST accumulation.
                    target.unlink()
            except RecordingError:
                raise
            except (ValueError, OSError, subprocess.TimeoutExpired) as error:
                record["status"], record["error"] = "AST_ERROR", str(error)
                failure = error
            run.completed(execution, record, failure)
            manifest["entries"].append(record)
            if progress:
                progress(position + 1, len(selected), record)
            run.checkpoint(manifest)
    except KeyboardInterrupt as error:
        run.finish("INTERRUPTED", error)
        raise
    run.finish("FINISHED")
    return manifest

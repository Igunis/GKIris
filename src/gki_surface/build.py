"""Import immutable build evidence; execute only sanitized Clang AST commands."""
from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
from pathlib import Path

from .config import Config
from .model import SCHEMA, digest, identity, write_json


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


def load_commands(path: Path, root: Path) -> tuple[list[dict], list[dict]]:
    commands, errors = [], []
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
            if not file.is_relative_to(root):
                errors.append({"entry": i, "file": str(file), "reason": "OUTSIDE_COMMON_SOURCE"})
                continue
            args = entry.get("arguments") or shlex.split(entry["command"])
            if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
                raise ValueError("Invalid command arguments")
            output = entry.get("output")
            if "-o" in args:
                output = args[args.index("-o") + 1]
            commands.append({"id": identity(str(file), args), "file": file.relative_to(root).as_posix(),
                             "directory": str(directory), "arguments": args, "output": output,
                             "module": any(a == "-DMODULE" or a.startswith("-DMODULE=") for a in args),
                             "source_sha256": digest(file) if file.is_file() else None})
        except (KeyError, ValueError, IndexError, OSError) as error:
            errors.append({"entry": i, "reason": "INVALID_COMPILE_COMMAND", "error": str(error)})
    return commands, errors


def import_build(root: Path, config_path: Path, compdb: Path | None, artifacts: list[Path],
                 target: str, config_kind="final", capture_git=True) -> dict:
    root = root.resolve()
    config = Config.load(config_path, complete=config_kind == "final")
    commands, errors = load_commands(compdb.resolve(), root) if compdb else ([], [])
    artifact_records = []
    for artifact in artifacts:
        artifact = artifact.resolve()
        artifact_records.append({"path": str(artifact), "exists": artifact.is_file(),
                                 "sha256": digest(artifact) if artifact.is_file() else None,
                                 "size": artifact.stat().st_size if artifact.is_file() else None})
    return {"schema": SCHEMA, "kind": "build", "source_root": str(root), "target": target,
            "config": {"path": str(config_path.resolve()), "sha256": digest(config_path),
                       "kind": config_kind, "values": config.values},
            "compile_database": {"path": str(compdb.resolve()), "sha256": digest(compdb)} if compdb else None,
            "commands": commands, "diagnostics": errors, "artifacts": artifact_records,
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


def extract_ast(build: dict, out: Path, files: list[str] | None = None, compiler: str | None = None,
                timeout: int = 180, progress=None) -> dict:
    from .semantic import summarize_ast
    out.mkdir(parents=True, exist_ok=True)
    selected = [e for e in build["commands"] if not files or e["file"] in files]
    if not selected:
        raise ValueError("No matching compilation commands; AST extraction did not run")
    if files:
        missing = sorted(set(files) - {e["file"] for e in selected})
        if missing:
            raise ValueError("Files absent from compilation database: " + ", ".join(missing))
    manifest = {"schema": SCHEMA, "kind": "ast", "config_sha256": build["config"]["sha256"],
                "source_root": build["source_root"], "entries": [], "facts": [], "functions": []}
    for number, entry in enumerate(selected, 1):
        record = {"id": entry["id"], "file": entry["file"], "source_sha256": entry["source_sha256"],
                  "module": entry["module"]}
        target = out / (entry["id"] + ".ast.json")
        stderr = out / (entry["id"] + ".stderr.txt")
        try:
            command = ast_command(entry, compiler)
            record["command"] = command
            with target.open("w", encoding="utf-8") as stdout, stderr.open("w", encoding="utf-8") as errors:
                process = subprocess.Popen(command, cwd=entry["directory"], stdout=stdout, stderr=errors, start_new_session=True)
                try:
                    code = process.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise
            record["returncode"], record["stderr"] = code, str(stderr)
            record["status"] = "OK" if code == 0 else "COMPILER_ERROR"
            if code == 0:
                facts, functions = summarize_ast(target, Path(build["source_root"]), entry["file"])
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
        except (ValueError, OSError, subprocess.TimeoutExpired) as error:
            record["status"], record["error"] = "AST_ERROR", str(error)
        manifest["entries"].append(record)
        if progress:
            progress(number, len(selected), record)
        write_json(out / "manifest.json", manifest)
    return manifest

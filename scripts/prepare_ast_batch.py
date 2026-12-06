"""Prepare immutable local-build-v1 evidence before an AST batch is executed.

The caller supplies a build evidence document recording an actual successful
build invocation. This script records selected command inputs and Clang's own
forced-header resolution trace. It never marks an AST command successful.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

from gki_surface.ast_merge import (clang_forced_header_paths,
                                   forced_header_arguments, launcher_path)
from gki_surface.build import ast_command
from gki_surface.model import digest, read_json


def ref(path: Path) -> dict:
    path = path.resolve()
    return {"path": str(path), "sha256": digest(path)}


def write(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def included_generated_roots(commands: list[dict]) -> list[Path]:
    roots = set()
    for command in commands:
        args = command["arguments"]
        for index, arg in enumerate(args):
            name = (args[index + 1] if arg in {"-I", "-isystem", "-iquote"} and index + 1 < len(args)
                    else arg[2:] if arg.startswith("-I") and arg != "-I" else None)
            if name:
                path = Path(name)
                path = (path if path.is_absolute() else Path(command["directory"]) / path).resolve()
                if path.is_dir() and "generated" in path.parts:
                    roots.add(path)
    # The merger rejects overlapping roots; keep the outermost one.
    return [root for root in sorted(roots) if not any(root.is_relative_to(parent) for parent in roots if parent != root)]


def prepare(build_path: Path, build_evidence_path: Path, compiler: Path, out: Path,
            start: int, count: int) -> dict:
    build_path, build_evidence_path, compiler = (path.resolve() for path in
                                                (build_path, build_evidence_path, compiler))
    build = read_json(build_path, "build")
    if start < 0 or count < 1 or start + count > len(build["commands"]):
        raise ValueError("AST batch range is outside the build commands")
    if not compiler.is_file() or not os.access(compiler, os.X_OK):
        raise ValueError(f"Compiler is unavailable: {compiler}")
    if not build_evidence_path.is_file():
        raise ValueError(f"Build evidence is unavailable: {build_evidence_path}")
    for row in (build["config"], build["compile_database"], *build["artifacts"]):
        if row is None or not Path(row["path"]).is_file() or digest(Path(row["path"])) != row["sha256"]:
            raise ValueError(f"Build input changed: {row}")
    selected = build["commands"][start:start + count]
    for row in selected:
        source = Path(build["source_root"]) / row["file"]
        if not source.is_file() or digest(source) != row["source_sha256"]:
            raise ValueError(f"Source changed: {source}")

    out.mkdir(parents=True, exist_ok=False)
    real = compiler.with_name(compiler.name + ".real")
    if not real.is_file():
        real = compiler
    version = subprocess.run([str(compiler), "--version"], text=True, capture_output=True,
                             timeout=30, check=True)
    tools = [{"launcher": ref(compiler), "real_binary": ref(real),
              "version": {"exit_code": version.returncode, "stdout": version.stdout}}]
    roots = included_generated_roots(selected)
    headers = sorted({path.resolve() for root in roots for path in root.rglob("*.h")})
    rows = []
    for number, command in enumerate(selected, start):
        cwd = Path(command["directory"]).resolve()
        actual = ast_command(command, str(compiler))
        launcher = launcher_path(actual[0], cwd)
        if launcher != compiler:
            raise ValueError(f"Unexpected compiler launcher: {actual[0]}")
        record = {"build_command_index": number, "id": command["id"],
                  "file": command["file"], "directory": str(cwd),
                  "source_sha256": command["source_sha256"],
                  "compiler_override": str(compiler)}
        options = forced_header_arguments(command["arguments"], actual[:-4])
        if options:
            scan_argv = actual[:-4] + ["-E", "-dI", "-Wno-error"]
            stdout, stderr = out / f"{number:04d}.scan.stdout", out / f"{number:04d}.scan.stderr"
            with stdout.open("wb") as output, stderr.open("wb") as errors:
                result = subprocess.run(scan_argv, cwd=cwd, stdout=output, stderr=errors, timeout=180)
            if result.returncode != 0:
                raise ValueError(f"Forced-header scan failed for {command['file']}: {stderr}")
            resolved = list(clang_forced_header_paths(stdout, cwd,
                             Path(build["source_root"]) / command["file"]))
            by_key = dict(resolved)
            if len(by_key) != len(resolved) or len(by_key) != len(options):
                raise ValueError(f"Ambiguous/missing forced headers: {command['file']}")
            record["forced_headers"] = []
            for index, option, spelling in options:
                path = by_key.pop((option, spelling), None)
                if path is None:
                    raise ValueError(f"Unresolved forced header: {spelling}")
                record["forced_headers"].append({"argument_index": index, "option": option,
                                                  "spelling": spelling, "resolved": ref(path)})
            if by_key:
                raise ValueError(f"Unexpected forced header: {by_key}")
            record["forced_header_scan"] = {
                "format": "gki-surface/clang-forced-header-scan", "version": 1,
                "argv": scan_argv, "directory": str(cwd), "exit_code": result.returncode,
                "stdout": ref(stdout), "stderr": ref(stderr)}
        rows.append(record)
    evidence = {"format": "gki-surface/ast-merge-run-evidence", "version": 1,
                "build": ref(build_path), "build_evidence": ref(build_evidence_path),
                "source_root": build["source_root"], "config": build["config"],
                "compile_database": build["compile_database"], "tools": tools,
                "generated_roots": [str(root) for root in roots],
                "generated_headers": [ref(path) for path in headers], "commands": rows}
    write(out / "run-evidence.json", evidence)
    write(out / "selection.json", {"start": start, "count": count,
                                   "files": [row["file"] for row in selected]})
    return {"start": start, "count": count, "evidence": str((out / "run-evidence.json").resolve()),
            "forced_header_scans": sum("forced_header_scan" in row for row in rows)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--build-evidence", type=Path, required=True)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--start", type=int, required=True)
    parser.add_argument("--count", type=int, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.build, args.build_evidence, args.compiler,
                             args.output_dir, args.start, args.count), ensure_ascii=False))


if __name__ == "__main__":
    main()

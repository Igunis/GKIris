"""Small, honest FILE_BYTES/v2 inputs shared by merge tests.

These helpers deliberately use Python lists: only the product merge path and
the dedicated synthetic performance writer promise bounded memory.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from gki_surface.ast_run import AstRunRecord
from gki_surface.build import ast_command, import_build
from gki_surface.model import SCHEMA, digest, identity


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n")
    return path


def ref(path):
    path = Path(path).resolve()
    return {"path": str(path), "sha256": digest(path)}


def write_build_evidence(build_path, path=None):
    build_path = Path(build_path).resolve()
    build = json.loads(build_path.read_bytes())
    path = Path(path) if path is not None else build_path.with_name("build-evidence.json")
    return write_json(path, {
        "format": "gki-surface/ast-merge-build-evidence", "version": 1,
        "source_root": build["source_root"], "target": build["target"],
        "config": build["config"] | ref(build["config"]["path"]),
        "compile_database": build["compile_database"],
        "artifacts": [{"path": row["path"], "sha256": row["sha256"]}
                      for row in build["artifacts"]],
        # This fixture makes no assertion that Clang or a kernel build ran.
        # The invocation is the tiny fixture preparation command itself.
        "invocation": {"argv": ["fixture-prepare"],
                       "cwd": build["source_root"], "exit_code": 0},
    })


def _tool_for(command):
    executable = command[0]
    if os.sep not in executable:
        executable = shutil.which(executable) or executable
    launcher = Path(executable).resolve()
    real_binary = launcher.with_name(launcher.name + ".real")
    if not real_binary.is_file():
        real_binary = launcher
    completed = subprocess.run([str(launcher), "--version"], capture_output=True,
                               text=True, timeout=30, check=True)
    return {"launcher": ref(launcher), "real_binary": ref(real_binary),
            "version": {"exit_code": completed.returncode, "stdout": completed.stdout}}


def write_run_evidence(build_path, build_evidence_path, indices, path,
                       compiler_override=None, *, tools=None, generated_roots=None):
    build_path = Path(build_path).resolve()
    build = json.loads(build_path.read_bytes())
    indices = list(indices)
    commands = [dict(build_command_index=number, id=build["commands"][number]["id"],
                     file=build["commands"][number]["file"],
                     directory=str(Path(build["commands"][number]["directory"]).resolve()),
                     source_sha256=build["commands"][number]["source_sha256"],
                     compiler_override=compiler_override)
                for number in indices]
    if tools is None:
        tools = []
        seen = set()
        for number in indices:
            command = ast_command(build["commands"][number], compiler_override)
            if command[0] not in seen:
                seen.add(command[0])
                tools.append(_tool_for(command))
    roots = [Path(root).resolve() for root in generated_roots or []]
    headers = sorted({path.resolve() for root in roots for path in root.rglob("*.h")})
    return write_json(path, {
        "format": "gki-surface/ast-merge-run-evidence", "version": 1,
        "build": ref(build_path), "build_evidence": ref(build_evidence_path),
        "source_root": build["source_root"], "config": build["config"],
        "compile_database": build["compile_database"], "tools": tools,
        "generated_roots": [str(root) for root in roots],
        "generated_headers": [ref(header) for header in headers], "commands": commands,
    })


def write_provenance(build_path, build_evidence_path, runs, path):
    rows = []
    for run in runs:
        run = Path(run).resolve()
        header = json.loads((run / "run-input.json").read_bytes())["header"]
        events = [json.loads(line) for line in (run / "run-events.jsonl").read_bytes().splitlines()]
        evidence = [row["observation"] for row in events
                    if row["event"] == "INPUT_OBSERVED" and row["role"] == "provided_evidence"]
        if len(evidence) != 1:
            raise ValueError("Fixture requires exactly one observed run-evidence file")
        rows.append({"directory": str(run), "run_id": header["run_id"],
                     "evidence": {key: evidence[0][key] for key in ("path", "sha256")}})
    return write_json(path, {
        "format": "gki-surface/ast-merge-provenance", "version": 1,
        "profile": "local-build-v1", "build": ref(build_path),
        "build_evidence": ref(build_evidence_path), "runs": rows,
    })


def reseal_events(run, events):
    """Keep byte hashes honest after intentional semantic tampering in a test."""
    run = Path(run)
    journal = run / "run-events.jsonl"
    journal.write_bytes(b"".join(json.dumps(row, sort_keys=True).encode() + b"\n" for row in events))
    summary_path = run / "run-record.json"
    summary = json.loads(summary_path.read_bytes())
    summary["journal"] = {"seq": len(events), "bytes": journal.stat().st_size,
                          "sha256": digest(journal)}
    write_json(summary_path, summary)


def reseal_manifest(run, manifest):
    """Re-link only the final checkpoint so content checks see a matching hash."""
    run = Path(run)
    write_json(run / "manifest.json", manifest)
    link = {**ref(run / "manifest.json"), "entry_count": len(manifest["entries"])}
    events = [json.loads(line) for line in (run / "run-events.jsonl").read_bytes().splitlines()]
    for row in reversed(events):
        if row["event"] in {"MANIFEST_PENDING", "MANIFEST_COMMITTED"}:
            row["manifest"] = link
            if row["event"] == "MANIFEST_PENDING":
                break
    summary_path = run / "run-record.json"
    summary = json.loads(summary_path.read_bytes())
    summary["manifest"] = dict(link, state="COMMITTED")
    write_json(summary_path, summary)
    reseal_events(run, events)


def reseal_evidence(run, evidence):
    run = Path(run)
    events = [json.loads(line) for line in (run / "run-events.jsonl").read_bytes().splitlines()]
    observed = next(row["observation"] for row in events
                    if row["event"] == "INPUT_OBSERVED" and row["role"] == "provided_evidence")
    write_json(Path(observed["path"]), evidence)
    observed["sha256"] = digest(Path(observed["path"]))
    observed["reference"] = identity(observed["path"], observed["sha256"])
    reseal_events(run, events)


class MergeFixture:
    """Clang-free fixture: fake executable is used only for recorded version evidence."""
    def __init__(self, root, command_count=2):
        self.root = Path(root).resolve()
        self.source_root = self.root / "source"
        self.source_root.mkdir(parents=True)
        self.compiler = self.root / "clang"
        self.compiler.write_text("#!/bin/sh\nprintf 'merge-test fixture tool 1\\n'\n")
        self.compiler.chmod(0o755)
        config = self.source_root / "config"
        config.write_text("CONFIG_DEMO=y\n")
        generated = self.source_root / "include/generated"
        generated.mkdir(parents=True)
        (generated / "fixture.h").write_text("#define FIXTURE 1\n")
        self.generated_roots = [generated]
        rows = []
        for number in range(command_count):
            name = f"unit-{number}.c"
            (self.source_root / name).write_text(f"int fixture_{number}(void) {{ return {number}; }}\n")
            rows.append({"directory": str(self.source_root), "file": name,
                         "arguments": [str(self.compiler), "-c", name]})
        self.db_path = write_json(self.root / "compile_commands.json", rows)
        self.build = import_build(self.source_root, config, self.db_path, [], "fixture", capture_git=False)
        self.build_path = write_json(self.root / "build.json", self.build)
        self.build_evidence_path = write_build_evidence(self.build_path)
        self.provenance_path = self.root / "provenance.json"
        self.runs = []

    def run_evidence(self, name, indices, compiler_override=None):
        return write_run_evidence(self.build_path, self.build_evidence_path, indices,
                                  self.root / f"{name}-evidence.json", compiler_override,
                                  generated_roots=self.generated_roots)

    def make_run(self, name, indices, statuses=None, facts=None, functions=None,
                 evidence_transform=None):
        indices = list(indices)
        out = self.root / name
        out.mkdir()
        evidence = self.run_evidence(name, indices)
        if evidence_transform is not None:
            value = json.loads(evidence.read_bytes())
            evidence_transform(value)
            write_json(evidence, value)
        run = AstRunRecord(self.build, out, [(i, self.build["commands"][i]) for i in indices],
                           180, dict(ref(self.build_path), representation="FILE_BYTES"), [evidence])
        manifest = {"schema": SCHEMA, "kind": "ast", "source_root": self.build["source_root"],
                    "config_sha256": self.build["config"]["sha256"],
                    "entries": [], "facts": [], "functions": []}
        for position, number in enumerate(indices):
            command = self.build["commands"][number]
            status = (statuses[number] if isinstance(statuses, dict) else
                      statuses[position] if statuses else "OK")
            item = run.prepare(position, command, number)
            entry = {key: command[key] for key in ("id", "file", "source_sha256", "module")}
            if status == "AST_ERROR":
                entry.update(status=status, error="fixture preparation failure")
                run.completed(item, entry, OSError(entry["error"]))
            else:
                argv = ast_command(command)
                entry["command"] = argv
                run.prepared(item, argv)
                stderr = out / (command["id"] + ".stderr.txt")
                stderr.write_text("fixture compile error\n" if status == "COMPILER_ERROR" else "")
                run.starting(item, stderr)
                run.running(item, 123)
                code = 0 if status == "OK" else 1
                run.exited(item, code)
                entry.update(status=status, returncode=code, stderr=str(stderr))
                run.completed(item, entry)
            manifest["entries"].append(entry)
            for field, supplied in (("facts", facts), ("functions", functions)):
                if supplied is not None:
                    manifest[field].extend(row for row in supplied if row["command_id"] == command["id"])
            run.checkpoint(manifest)
        run.finish("FINISHED")
        self.runs.append(out)
        return out

    def write_provenance(self, runs=None):
        return write_provenance(self.build_path, self.build_evidence_path,
                                self.runs if runs is None else runs, self.provenance_path)

    def fact(self, number=0, **extra):
        command = self.build["commands"][number]
        return {"command_id": command["id"], "translation_unit": command["file"],
                "path": command["file"], "source_sha256": command["source_sha256"],
                "line": 1, "name": "fixture_fops", "struct": "file_operations",
                "bindings": {"unlocked_ioctl": f"handler_{number}"}, **extra}

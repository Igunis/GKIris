"""Validate every AST batch and merge it using its execution-time evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from gki_surface.ast_merge import merge_ast
from gki_surface.ast_recovery import recover_run
from gki_surface.model import digest, read_json
from run_ast_campaign import completed_run


def finalize(build_path: Path, build_evidence_path: Path, root: Path,
             batch_size: int, provenance_path: Path, merged_output: Path) -> dict:
    if batch_size < 1:
        raise ValueError("batch size must be positive")
    build_path, build_evidence_path, root = (path.resolve() for path in
                                            (build_path, build_evidence_path, root))
    provenance_path, merged_output = provenance_path.resolve(), merged_output.resolve()
    if provenance_path.exists() or merged_output.exists():
        raise ValueError("provenance and merged output must be new paths")
    if not build_evidence_path.is_file():
        raise ValueError("build evidence is unavailable")
    build = read_json(build_path, "build")
    commands = build["commands"]
    build_sha = digest(build_path)
    rows, runs = [], []
    for batch, start in enumerate(range(0, len(commands), batch_size)):
        selected = commands[start:start + batch_size]
        run = root / f"ast-batch-{batch:04d}"
        evidence = root / f"batch-evidence-{batch:04d}" / "run-evidence.json"
        if not completed_run(run, selected, start, build_sha):
            raise ValueError(f"Missing AST batch {batch:04d}: {run}")
        if not evidence.is_file():
            raise ValueError(f"Missing pre-run evidence for batch {batch:04d}")
        observations = []
        recovered = recover_run(run, on_observation=observations.append)
        linked = [row["observation"] for row in observations
                  if row.get("role") == "provided_evidence"]
        if (len(linked) != 1 or linked[0].get("state") != "HASHED"
                or linked[0].get("path") != str(evidence)
                or linked[0].get("sha256") != digest(evidence)):
            raise ValueError(f"Batch {batch:04d} lacks matching pre-run evidence observation")
        rows.append({"directory": str(run), "run_id": recovered["summary"]["run_id"],
                     "evidence": {"path": str(evidence), "sha256": digest(evidence)}})
        runs.append(run)
    if not rows:
        raise ValueError("build has no AST commands")
    provenance = {"format": "gki-surface/ast-merge-provenance", "version": 1,
                  "profile": "local-build-v1",
                  "build": {"path": str(build_path), "sha256": build_sha},
                  "build_evidence": {"path": str(build_evidence_path),
                                     "sha256": digest(build_evidence_path)},
                  "runs": rows}
    provenance_path.parent.mkdir(parents=True, exist_ok=True)
    provenance_path.write_text(json.dumps(provenance, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                               encoding="utf-8")
    merged = merge_ast(build_path, runs, provenance_path, merged_output)
    if merged["validation_status"] != "VALID" or not merged["all_build_commands_ok"]:
        raise ValueError("Merged AST did not validate every build command as OK")
    return {"batches": len(rows), "commands": len(commands),
            "validation_status": merged["validation_status"],
            "all_build_commands_ok": merged["all_build_commands_ok"],
            "merged_output": str(merged_output)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--build-evidence", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--provenance", type=Path, required=True)
    parser.add_argument("--merged-output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(finalize(args.build, args.build_evidence, args.output_root,
                              args.batch_size, args.provenance, args.merged_output),
                     ensure_ascii=False))


if __name__ == "__main__":
    main()

"""Execute resumable, complete AST batches with pre-run provenance evidence.

Run this under an explicit CPU limit when a full kernel build is costly, e.g.
`taskset -c 1 nice -n 19 ionice -c 3 python scripts/run_ast_campaign.py ...`.
Only complete v2 runs are skipped. Partial directories require manual recovery.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from gki_surface.ast_recovery import recover_run
from gki_surface.model import digest, read_json
from prepare_ast_batch import prepare


def completed_run(path: Path, commands: list[dict], start: int, build_sha: str) -> bool:
    if not path.exists():
        return False
    recovered = recover_run(path)
    if (recovered["state"] != "FINISHED" or recovered["completed_count"] != len(commands)
            or recovered["tail_bytes"] != 0):
        raise ValueError(f"Existing AST batch is incomplete; inspect before resuming: {path}")
    if recovered["counts"] != {"OK": len(commands)}:
        raise ValueError(f"Existing AST batch has unsuccessful commands; inspect before resuming: {path}")
    run_input = json.loads((path / "run-input.json").read_text(encoding="utf-8"))
    selected = run_input["commands"]
    if (run_input["header"]["build_input"]["sha256"] != build_sha
            or [row["build_command_index"] for row in selected] != list(range(start, start + len(commands)))
            or [row["id"] for row in selected] != [row["id"] for row in commands]):
        raise ValueError(f"Existing AST batch does not match current build selection: {path}")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--build-evidence", type=Path, required=True)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--start-batch", type=int, default=0)
    parser.add_argument("--max-batches", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    if args.batch_size < 1 or args.start_batch < 0 or args.max_batches < 1 or args.timeout < 1:
        parser.error("batch size, maximum batches, and timeout must be positive")
    build = read_json(args.build, "build")
    total = len(build["commands"])
    build_sha = digest(args.build)
    root = args.output_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    count, skipped = 0, 0
    for batch in range(args.start_batch, args.start_batch + args.max_batches):
        start = batch * args.batch_size
        if start >= total:
            break
        length = min(args.batch_size, total - start)
        selected = build["commands"][start:start + length]
        run = root / f"ast-batch-{batch:04d}"
        evidence_dir = root / f"batch-evidence-{batch:04d}"
        if completed_run(run, selected, start, build_sha):
            if not (evidence_dir / "run-evidence.json").is_file():
                raise ValueError(f"Completed run lacks its original evidence: {run}")
            skipped += 1
            print(f"batch {batch:04d}: already FINISHED ({length} commands)", flush=True)
            continue
        if run.exists() or evidence_dir.exists():
            raise ValueError(f"Partial batch/evidence exists; inspect manually: {run}, {evidence_dir}")
        prepared = prepare(args.build, args.build_evidence, args.compiler, evidence_dir,
                           start, length)
        argv = [sys.executable, "-m", "gki_surface.cli", "ast", "--build", str(args.build),
                "--output-dir", str(run), "--compiler", str(args.compiler.resolve()),
                "--timeout", str(args.timeout), "--compress-ast", "--evidence", prepared["evidence"]]
        for command in selected:
            argv.extend(["--file", command["file"]])
        with (root / f"ast-batch-{batch:04d}.log").open("w", encoding="utf-8") as log:
            result = subprocess.run(argv, stdout=log, stderr=subprocess.STDOUT)
        recovered = recover_run(run)
        if (recovered["state"] != "FINISHED" or recovered["completed_count"] != length
                or recovered["tail_bytes"] != 0):
            raise ValueError(f"Batch {batch:04d} did not finish cleanly; inspect {run}")
        if result.returncode != 0 or recovered["counts"] != {"OK": length}:
            raise ValueError(f"Batch {batch:04d} has unsuccessful commands or CLI exit {result.returncode}; inspect {run}")
        count += 1
        print(json.dumps({"batch": batch, "commands": length, "cli_exit": result.returncode,
                          "counts": recovered["counts"], "forced_header_scans": prepared["forced_header_scans"]}),
              flush=True)
    print(json.dumps({"new_batches": count, "skipped_batches": skipped,
                      "total_build_commands": total}), flush=True)


if __name__ == "__main__":
    main()

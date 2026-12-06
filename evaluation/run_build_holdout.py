"""Reproject and score the frozen nine-family GKI build holdout."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from evaluation import CASES_DIR, SNAPSHOTS_DIR
from evaluation.compare_build_gold import score
from evaluation.project_analysis import project
from evaluation.validate_cases import validate


def run(gold_path: Path, analysis_path: Path, linkage_path: Path,
        syscall_link_path: Path, source_root: Path, output_dir: Path) -> dict:
    gold_path = gold_path.resolve()
    gold = json.loads(gold_path.read_text(encoding="utf-8"))
    ids = [row["id"] for row in gold["cases"]]
    if len(ids) != 10 or len(set(ids)) != 10:
        raise ValueError("Expected ten distinct frozen build holdout cases")
    cases, source_hashes = [], {}
    for case_file, snapshot_file in dict.fromkeys(
            (row["case_file"], row["snapshot_file"]) for row in gold["cases"]):
        cases_path = CASES_DIR / case_file
        snapshot_path = SNAPSHOTS_DIR / snapshot_file
        validate(source_root, snapshot_path, cases_path)
        selected = [case for case in json.loads(cases_path.read_text(encoding="utf-8"))
                    if case["id"] in ids]
        cases.extend(selected)
        for path, sha in json.loads(snapshot_path.read_text(encoding="utf-8"))["sha256"].items():
            if path in source_hashes and source_hashes[path] != sha:
                raise ValueError(f"Conflicting source snapshot hash: {path}")
            source_hashes[path] = sha
    if len(cases) != len(ids) or {case["id"] for case in cases} != set(ids):
        raise ValueError("Frozen build holdout cases do not match source labels")
    predictions = project(analysis_path, cases, source_root, source_hashes,
                          linkage_path, syscall_link_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    predictions_path = output_dir / "holdout-build-predictions.json"
    predictions_path.write_text(json.dumps(predictions, ensure_ascii=False, indent=2) + "\n",
                                encoding="utf-8")
    comparison = score(gold_path, predictions_path, source_root)
    comparison_path = output_dir / "holdout-build-comparison.json"
    comparison_path.write_text(json.dumps(comparison, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
    return {"cases": len(cases), "axes": comparison["axes"],
            "predictions": str(predictions_path), "comparison": str(comparison_path)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--analysis", type=Path, required=True)
    parser.add_argument("--linkage", type=Path, required=True)
    parser.add_argument("--syscall-link", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.gold, args.analysis, args.linkage, args.syscall_link,
                         args.source, args.output_dir), ensure_ascii=False))


if __name__ == "__main__":
    main()

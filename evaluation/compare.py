"""Compare frozen manual labels with predictions, counting abstentions explicitly."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path


AXES = ("source_presence", "handler_link", "build_status", "source_path_status")
UNSCORED_GOLD = {"UNKNOWN", "PENDING", "PENDING_VERIFIED_BUILD", "NOT_CHECKED"}
ABSTENTIONS = {"UNKNOWN", "PENDING", "PENDING_VERIFIED_BUILD", "NOT_CHECKED"}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def summarize(counts: dict[str, Counter]) -> dict:
    metrics = {}
    for axis, value in counts.items():
        labeled, decided = value["labeled"], value["decided"]
        metrics[axis] = {
            "labeled": labeled,
            "unscored_gold": value["unscored_gold"],
            "decided": decided,
            "correct": value["correct"],
            "incorrect": value["incorrect"],
            "abstained": value["abstained"],
            "decision_coverage": decided / labeled if labeled else None,
            "accuracy_among_decisions": value["correct"] / decided if decided else None,
            "correct_over_all_labeled": value["correct"] / labeled if labeled else None,
        }
    return metrics


def compare(cases: list[dict], predictions: list[dict], split: str) -> dict:
    selected = [case for case in cases if case["split"] == split]
    if not selected:
        raise ValueError(f"no cases for split {split!r}")
    ids = [case["id"] for case in selected]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate case id")
    by_id = {}
    for prediction in predictions:
        case_id = prediction["id"]
        if case_id in by_id:
            raise ValueError(f"duplicate prediction id: {case_id}")
        by_id[case_id] = prediction
    unknown_ids = sorted(set(by_id) - {case["id"] for case in cases})
    if unknown_ids:
        raise ValueError(f"predictions for unknown cases: {unknown_ids[:5]}")

    counts = {axis: Counter() for axis in AXES}
    family_counts: dict[str, dict[str, Counter]] = {}
    disagreements = []
    for case in selected:
        prediction = by_id.get(case["id"], {})
        family = case["family"]
        if family not in family_counts:
            family_counts[family] = {axis: Counter() for axis in AXES}
        for axis in AXES:
            counters = (counts[axis], family_counts[family][axis])
            gold = case[axis]
            if gold in UNSCORED_GOLD:
                for counter in counters:
                    counter["unscored_gold"] += 1
                continue
            for counter in counters:
                counter["labeled"] += 1
            observed = prediction.get(axis, "UNKNOWN")
            if observed in ABSTENTIONS:
                for counter in counters:
                    counter["abstained"] += 1
                continue
            for counter in counters:
                counter["decided"] += 1
            if observed == gold:
                for counter in counters:
                    counter["correct"] += 1
            else:
                for counter in counters:
                    counter["incorrect"] += 1
                disagreements.append({"id": case["id"], "axis": axis,
                                      "gold": gold, "prediction": observed})
    return {
        "schema": "manual-comparison/1",
        "split": split,
        "sample_size": len(selected),
        "predicted_cases": sum(case_id in by_id for case_id in ids),
        "axes": summarize(counts),
        "by_family": {family: summarize(value) for family, value in sorted(family_counts.items())},
        "disagreements": disagreements,
        "limitations": [
            "Rates apply only to the labeled sample, not all GKI interfaces",
            "Unverified build and runtime labels are not scored",
            "Missing or UNKNOWN predictions count against decision coverage",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", required=True, type=Path)
    parser.add_argument("--predictions", required=True, type=Path)
    parser.add_argument("--split", required=True, choices=("pilot", "development", "holdout"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    document = json.loads(args.predictions.read_text(encoding="utf-8"))
    if document.get("schema") != "evaluation-predictions/1":
        raise ValueError("prediction schema must be evaluation-predictions/1")
    result = compare(cases, document["predictions"], args.split)
    result["provenance"] = {"cases_sha256": sha256(args.cases),
                            "predictions_sha256": sha256(args.predictions)}
    content = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(content, encoding="utf-8")
    else:
        print(content, end="")


if __name__ == "__main__":
    main()

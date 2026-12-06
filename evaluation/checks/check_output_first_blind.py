"""Score frozen, status-blinded output selections against source-only labels."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

import ijson


PROJECT = Path(__file__).resolve().parents[2]
SHEET = PROJECT / "evaluation/data/manual_review/output_first_blind_sheet.json"
REVIEW = PROJECT / "evaluation/data/manual_review/output_first_source_review.json"


def check(sheet_path: Path, review_path: Path, analyses: dict[str, Path]) -> dict:
    sheet = json.loads(sheet_path.read_text())
    review = json.loads(review_path.read_text())
    if (sheet.get("schema") != "output-first-blind-sheet/1" or
            review.get("schema") != "output-first-source-review/1" or
            review.get("blind_sheet_sha256") != hashlib.sha256(sheet_path.read_bytes()).hexdigest()):
        raise ValueError("Blind review and frozen selection differ")
    labels = {row["candidate_id"]: row for row in review["labels"]}
    if len(labels) != len(review["labels"]) or len(labels) != len(sheet["cases"]):
        raise ValueError("Missing or duplicate source review labels")
    results = []
    seed, count = sheet["selection"]["seed"], sheet["selection"]["per_tree"]
    for tree, analysis_path in analyses.items():
        root = (PROJECT / "../kernel_sources" / tree).resolve()
        with analysis_path.open("rb") as stream:
            if next(ijson.items(stream, "source_root")) != str(root):
                raise ValueError(f"Source root differs for {tree}")
        eligible = []
        with analysis_path.open("rb") as stream:
            for item in ijson.items(stream, "interfaces.item"):
                source = item["source"]
                if (item["family"] == "file" and item["candidate_config_state"] == "SELECTED" and
                        item["operation"] in {"read", "write", "mmap", "unlocked_ioctl"} and
                        source["path"].startswith(("drivers/", "fs/")) and
                        source.get("origin") != "modeled_macro"):
                    eligible.append(item)
        eligible.sort(key=lambda item: hashlib.sha256(
            f"{seed}:{tree}:{item['id']}".encode()).hexdigest())
        rows = [row for row in sheet["cases"] if row["tree"] == tree]
        if len(rows) != count or [row["candidate_id"] for row in rows] != \
                [item["id"] for item in eligible[:count]]:
            raise ValueError(f"Frozen output sample changed for {tree}")
        selected = {item["id"]: item for item in eligible[:count]}
        for row in rows:
            candidate = selected[row["candidate_id"]]
            label = labels[row["candidate_id"]]
            path = root / row["source_path"]
            if hashlib.sha256(path.read_bytes()).hexdigest() != row["source_sha256"]:
                raise ValueError(f"Reviewed source changed: {path}")
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            if (lines[row["source_line"] - 1].strip() != label["field_text"] or
                    lines[label["object_line"] - 1].strip() != label["object_text"]):
                raise ValueError(f"Reviewed field changed: {path}")
            correct = (candidate["source"]["path"] == row["source_path"] and
                       candidate["source"]["sha256"] == row["source_sha256"] and
                       candidate["source"]["line"] == row["source_line"] and
                       candidate["operation"] == row["operation"] and
                       candidate["object"] == label["object"] and
                       candidate["handler"] == label["handler"])
            results.append({"tree": tree, "candidate_id": row["candidate_id"],
                            "source_path": row["source_path"], "correct": correct,
                            "review": label["review"]})
    counts = Counter(row["correct"] for row in results)
    return {"schema": "output-first-blind-result/1",
            "sheet_sha256": hashlib.sha256(sheet_path.read_bytes()).hexdigest(),
            "review_sha256": hashlib.sha256(review_path.read_bytes()).hexdigest(),
            "summary": {"reviewed": len(results), "correct": counts[True], "incorrect": counts[False]},
            "results": results,
            "scope": "Literal file_operations fields among hash-selected, config-selected file-family output rows. Does not score registration, build inclusion, runtime access or all-family precision."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sheet", type=Path, default=SHEET)
    parser.add_argument("--review", type=Path, default=REVIEW)
    parser.add_argument("--analysis", nargs=2, action="append", required=True,
                        metavar=("TREE", "PATH"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    analyses = {tree: Path(path) for tree, path in args.analysis}
    if len(analyses) != len(args.analysis):
        raise ValueError("Repeated tree input")
    result = check(args.sheet, args.review, analyses)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(result["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Check a source-first operation holdout against separately supplied analyses."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import ijson

SUPPORTED_ANALYSIS_SCHEMAS = {"gki-surface/1", "gki-surface/2"}


def file_digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--dataset", nargs=3, action="append", required=True,
                        metavar=("NAME", "SOURCE", "ANALYSIS"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    gold = json.loads(args.gold.read_text())
    if gold.get("schema") != "source-first-operation-holdout/1":
        raise ValueError("unsupported holdout schema")
    supplied = {name: (Path(source).resolve(), Path(analysis).resolve())
                for name, source, analysis in args.dataset}
    if len(supplied) != len(args.dataset):
        raise ValueError("duplicate dataset")
    protected = {args.gold.resolve(), *(analysis for _, analysis in supplied.values())}
    if args.output.resolve() in protected:
        raise ValueError("output must differ from all inputs")
    wanted = defaultdict(list)
    rows = []
    for number, case in enumerate(gold["cases"]):
        if case["dataset"] not in supplied:
            raise ValueError(f"missing dataset: {case['dataset']}")
        source_root, _ = supplied[case["dataset"]]
        source = (source_root / case["path"]).resolve()
        if not source.is_relative_to(source_root) or not source.is_file():
            raise ValueError(f"source is unavailable: {case['path']}")
        lines = source.read_text(encoding="utf-8", errors="strict").splitlines()
        line = (lines[case["line"] - 1]
                if isinstance(case.get("line"), int) and 1 <= case["line"] <= len(lines)
                else "")
        assignment = re.search(r"\.\s*" + re.escape(case["operation"]) +
                               r"\s*=\s*" + re.escape(case["handler"]) + r"\b", line)
        source_valid = file_digest(source) == case["sha256"] and assignment is not None
        row = {"case": number, **case, "source_valid": source_valid,
               "analysis_matches": 0, "detected": False}
        rows.append(row)
        wanted[case["dataset"]].append(row)
    for dataset, cases in wanted.items():
        _, analysis = supplied[dataset]
        metadata = {}
        with analysis.open("rb") as stream:
            for prefix, event, value in ijson.parse(stream):
                if prefix in {"schema", "kind"} and event == "string":
                    metadata[prefix] = value
                if len(metadata) == 2:
                    break
        if metadata.get("schema") not in SUPPORTED_ANALYSIS_SCHEMAS or \
                metadata.get("kind") != "analysis":
            raise ValueError(f"unsupported analysis document: {analysis}")
        with analysis.open("rb") as stream:
            for candidate in ijson.items(stream, "interfaces.item"):
                source = candidate.get("source", {})
                for row in cases:
                    if (candidate.get("object") == row["object"] and
                            candidate.get("operation") == row["operation"] and
                            candidate.get("handler") == row["handler"] and
                            source.get("path") == row["path"] and
                            source.get("line") == row["line"] and
                            source.get("sha256") == row["sha256"]):
                        row["analysis_matches"] += 1
        for row in cases:
            row["detected"] = row["source_valid"] and row["analysis_matches"] == 1
    counts = Counter("DETECTED" if row["detected"] else
                     "INVALID_SOURCE" if not row["source_valid"] else "NOT_DETECTED"
                     for row in rows)
    by_dataset = {name: {"cases": len(cases),
                         "detected": sum(row["detected"] for row in cases)}
                  for name, cases in wanted.items()}
    report = {"schema": "source-first-operation-result/1", "gold": str(args.gold.resolve()),
              "counts": dict(counts), "by_dataset": by_dataset, "cases": rows,
              "limitations": [
                  "The fixed cases cover literal file_operations assignments only.",
                  "Selection is source-first but purposefully stratified and is not a whole-kernel recall estimate.",
                  "No analyzer rule was changed in response to this holdout result."
              ]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"counts": report["counts"], "by_dataset": by_dataset},
                     ensure_ascii=False))
    return 0 if counts["DETECTED"] == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())

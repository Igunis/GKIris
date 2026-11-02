"""Project B0/B1 lexical matches onto the independent evaluation locators."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from evaluation.validate_cases import validate


def matching(match: dict, locator: dict) -> bool:
    return (locator.get("kind") != "syscall" and match.get("path") == locator["path"]
            and match.get("field") == locator["operation"]
            and match.get("handler") == locator["handler"]
            and ("object" not in locator or match.get("object_guess") == locator["object"]))


def project(baseline: dict, cases: list[dict]) -> dict:
    if baseline.get("schema") not in {"lexical-baseline/1", "lexical-baseline/2",
                                      "simple-config-baseline/1", "simple-config-baseline/2"}:
        raise ValueError("unsupported baseline schema")
    candidates = baseline["matches"] + baseline.get("excluded_by_simple_cpp", [])
    predictions = []
    for case in cases:
        selected = [item for item in candidates if matching(item, case["analysis_locator"])]
        if not selected:
            source, link, reason = "NOT_FOUND", "UNKNOWN", "NO_MATCHING_LEXICAL_CANDIDATE"
        elif len(selected) > 1:
            source, link, reason = "UNKNOWN", "UNKNOWN", "AMBIGUOUS_LEXICAL_LOCATOR"
        else:
            source = "PRESENT"
            link = "NO_HANDLER" if selected[0].get("value_kind") == "NULL_SLOT" else "SOURCE_EVIDENCED"
            reason = None
        prediction = {"id": case["id"], "match_count": len(selected),
                      "source_presence": source, "handler_link": link,
                      "build_status": "UNKNOWN", "source_path_status": "UNKNOWN"}
        if reason:
            prediction["reason"] = reason
        if len(selected) == 1 and "cpp_state" in selected[0]:
            prediction["simple_cpp_state"] = selected[0]["cpp_state"]
        predictions.append(prediction)
    return {"schema": "evaluation-predictions/1", "baseline_schema": baseline["schema"],
            "predictions": predictions,
            "limitations": ["Text matches cannot prove typed object linkage, build inclusion, or registration",
                            "NOT_FOUND means the baseline missed the case, not that source is absent",
                            "B1 simple CPP status is not promoted to verified build status"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--cases", required=True, type=Path)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--snapshot", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    validate(args.source, args.snapshot, args.cases)
    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    if Path(baseline["source_root"]).resolve() != args.source.resolve():
        raise ValueError("baseline and reviewed source roots differ")
    result = project(baseline, json.loads(args.cases.read_text(encoding="utf-8")))
    content = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(content, encoding="utf-8")
    else:
        print(content, end="")


if __name__ == "__main__":
    main()

"""Check source-selected interface examples against full-tree analysis output."""

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

import ijson


PROJECT = Path(__file__).resolve().parents[2]
DEFAULT_CASES = PROJECT / "evaluation/data/manual_review/downloaded/source-cases.json"
DEFAULT_OUTPUT_FIRST = PROJECT / "evaluation/data/manual_review/downloaded/output-first-review.json"
DEFAULT_SOURCES = PROJECT.parent / "kernel_sources"
DEFAULT_OUTPUT = PROJECT / "output/manual-review/source-case-comparison.json"


def check_source(case, sources_root):
    path = sources_root / case["tag"] / case["source_path"]
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != case["source_sha256"]:
        raise ValueError(f"Source SHA-256 changed: {path}")
    lines = raw.decode("utf-8", errors="replace").splitlines()
    for evidence in case["evidence"]:
        if lines[evidence["line"] - 1].strip() != evidence["text"].strip():
            raise ValueError(f"Source evidence changed: {path}:{evidence['line']}")


def compare(case, candidate):
    source = candidate["source"]
    if not (source["path"] == case["source_path"]
            and source["sha256"] == case["source_sha256"]
            and (case["object"] is None or candidate["object"] == case["object"])
            and candidate["operation"] == case["operation"]
            and candidate["handler"] == case["handler"]):
        return None
    path_found = any(
        path["api"] == case["registration_api"]
        and path["root_resolved"]
        and path["state"] == "CONDITIONAL"
        for path in candidate["registration_paths"]
    )
    return path_found


def check_output_first(review, sources_root):
    root = sources_root / review["source_tag"]
    source = root / review["source"]["path"]
    if hashlib.sha256(source.read_bytes()).hexdigest() != review["source"]["sha256"]:
        raise ValueError(f"Source SHA-256 changed: {source}")
    for evidence in review["evidence"]:
        path = root / evidence["path"]
        line = path.read_text(encoding="utf-8", errors="replace").splitlines()[evidence["line"] - 1]
        if line.strip() != evidence["text"].strip():
            raise ValueError(f"Source evidence changed: {path}:{evidence['line']}")
    with (PROJECT / review["analysis"]).open("rb") as stream:
        candidate = next((item for item in ijson.items(stream, "interfaces.item")
                          if item["id"] == review["candidate_id"]), None)
    if not candidate:
        return False
    registration = review["registration"]
    return (candidate["source"]["path"] == review["source"]["path"]
            and candidate["source"]["sha256"] == review["source"]["sha256"]
            and all(candidate[key] == review[key] for key in ("object", "operation", "handler"))
            and any(all(path[key] == registration[key] for key in ("api", "path", "line"))
                    for path in candidate["registration_paths"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--output-first", type=Path, default=DEFAULT_OUTPUT_FIRST)
    parser.add_argument("--sources-root", type=Path, default=DEFAULT_SOURCES)
    parser.add_argument("--analysis-override", nargs=2, action="append", default=[],
                        metavar=("SOURCE_TAG", "ANALYSIS"),
                        help="Compare source cases for one source against a refreshed analysis")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    overrides = dict(args.analysis_override)
    grouped = defaultdict(list)
    cases = json.loads(args.cases.read_text())["cases"]
    unknown_tags = set(overrides) - {case["tag"] for case in cases}
    if unknown_tags:
        parser.error(f"Unknown source tags for --analysis-override: {', '.join(sorted(unknown_tags))}")
    for case in cases:
        check_source(case, args.sources_root)
        if case["tag"] in overrides:
            case = {**case, "analysis": overrides[case["tag"]]}
        grouped[case["analysis"]].append(case)

    results = {}
    for analysis, cases in grouped.items():
        matches = {case["id"]: [] for case in cases}
        with (PROJECT / analysis).open("rb") as stream:
            for candidate in ijson.items(stream, "interfaces.item"):
                for case in cases:
                    path_found = compare(case, candidate)
                    if path_found is not None:
                        matches[case["id"]].append((candidate["id"], path_found))
        for case in cases:
            found = matches[case["id"]]
            results[case["id"]] = {
                "source_handler": bool(found),
                "registration_path": any(path for _, path in found),
                "match_count": len(found),
                "analysis_id": found[0][0] if len(found) == 1 else None,
                "analysis": analysis,
            }

    output_first = json.loads(args.output_first.read_text())["samples"]
    output_results = {
        review["tag"]: check_output_first(
            {**review, "analysis": overrides.get(review["source_tag"], review["analysis"])},
            args.sources_root)
        for review in output_first}

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"source_first": results, "output_first": output_results},
                                      indent=2, ensure_ascii=False) + "\n")
    print(f"source/handler: {sum(r['source_handler'] for r in results.values())}/{len(results)}")
    print(f"rooted registration: {sum(r['registration_path'] for r in results.values())}/{len(results)}")
    print(f"output-first source links: {sum(output_results.values())}/{len(output_results)}")
    print(args.output)


if __name__ == "__main__":
    main()

"""Recheck a fixed output-stratified sample against pinned source and config lines.

This is a non-blind error audit. It does not estimate kernel-wide precision.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import ijson


PROJECT = Path(__file__).resolve().parents[2]
DEFAULT_GOLD = PROJECT / "evaluation/data/manual_review/config_status_audit.json"
OPERATIONS = {"read", "write", "mmap", "unlocked_ioctl", "compat_ioctl", "show", "store"}


def selected_rows(path: Path, seed: str, count: int) -> dict[str, list[dict]]:
    with path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    predicates = {
        "selected_path": lambda row: row["candidate_config_state"] == "SELECTED" and
            row["registration_state"] == "CONDITIONAL" and row["source_path"].startswith(("drivers/", "fs/")),
        "selected_unknown": lambda row: row["candidate_config_state"] == "SELECTED" and
            row["registration_state"] == "UNKNOWN" and row["source_path"].startswith(("drivers/", "fs/")),
        "file_excluded": lambda row: row["source_build_state"] == "EXCLUDED" and
            row["binding_state"] == "SOURCE_CANDIDATE",
        "guard_excluded": lambda row: row["source_build_state"] == "SELECTED" and
            row["binding_state"] == "EXCLUDED_BY_CONFIG",
        "null_handler": lambda row: row["source_build_state"] == "SELECTED" and
            row["binding_state"] == "NULL",
    }
    chosen = {}
    for name, predicate in predicates.items():
        eligible = [row for row in rows if row["operation"] in OPERATIONS and predicate(row)]
        eligible.sort(key=lambda row: hashlib.sha256(
            f"{seed}:{name}:{row['candidate_id']}".encode()).hexdigest())
        if len(eligible) < count:
            raise ValueError(f"Insufficient {name} candidates in {path}")
        chosen[name] = eligible[:count]
    return chosen


def _line(root: Path, evidence: dict) -> str:
    path = (root / evidence["path"]).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"Evidence path outside source: {path}")
    return path.read_text(encoding="utf-8", errors="replace").splitlines()[evidence["line"] - 1].strip()


def _config_values(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if match := re.fullmatch(r"(CONFIG_\w+)=(.*)", line):
            values[match[1]] = match[2]
        elif match := re.fullmatch(r"# (CONFIG_\w+) is not set", line):
            values[match[1]] = "n"
    return values


def check(gold_path: Path) -> dict:
    gold = json.loads(gold_path.read_text(encoding="utf-8"))
    if gold.get("schema") != "config-status-source-audit/1":
        raise ValueError("Unsupported audit file")
    seed, per_stratum = gold["selection"]["seed"], gold["selection"]["per_stratum"]
    results = []
    for name, inputs in gold["inputs"].items():
        source = (PROJECT / inputs["source_root"]).resolve()
        analysis = (PROJECT / inputs["analysis"]).resolve()
        config_path = (PROJECT / inputs["config"]).resolve()
        if hashlib.sha256(config_path.read_bytes()).hexdigest() != inputs["config_sha256"]:
            raise ValueError(f"Configuration changed: {name}")
        config = _config_values(config_path)
        chosen = selected_rows(PROJECT / inputs["candidate_csv"], seed, per_stratum)
        cases = [case for case in gold["cases"] if case["input"] == name]
        for stratum, rows in chosen.items():
            actual = [case["candidate_id"] for case in cases if case["stratum"] == stratum]
            if actual != [row["candidate_id"] for row in rows]:
                raise ValueError(f"Fixed sample changed: {name}/{stratum}")
        found = {}
        wanted = {case["candidate_id"] for case in cases}
        with analysis.open("rb") as stream:
            for candidate in ijson.items(stream, "interfaces.item"):
                if candidate["id"] in wanted:
                    found[candidate["id"]] = candidate
        for case in cases:
            source_info = case["source"]
            path = source / source_info["path"]
            if (hashlib.sha256(path.read_bytes()).hexdigest() != source_info["sha256"] or
                    _line(source, source_info) != source_info["text"]):
                raise ValueError(f"Pinned source evidence changed: {name}/{case['candidate_id']}")
            decision = case["decision_evidence"]
            if (_line(source, decision) != decision["text"] or
                    case["config_evidence"]["symbol"] not in decision["text"]):
                raise ValueError(f"Decision evidence changed: {name}/{case['candidate_id']}")
            symbol = case["config_evidence"]["symbol"]
            config_value = case["config_evidence"]["value"]
            if config.get(symbol, "n") != config_value:
                raise ValueError(f"Configuration decision changed: {name}/{symbol}")
            stratum = case["stratum"]
            if stratum == "null_handler":
                if "NULL" not in source_info["text"] or case["handler"] != "NULL":
                    raise ValueError(f"Missing explicit NULL callback: {name}/{case['candidate_id']}")
            elif stratum == "guard_excluded":
                if not decision["text"].startswith(("#ifdef ", "#if defined(")) or config_value != "n":
                    raise ValueError(f"Inactive source guard is not pinned: {name}/{case['candidate_id']}")
            elif stratum in {"selected_path", "file_excluded"}:
                if f"$({symbol})" not in decision["text"] or \
                        config_value != ("n" if stratum == "file_excluded" else "y"):
                    raise ValueError(f"Kbuild selector is not pinned: {name}/{case['candidate_id']}")
            elif stratum == "selected_unknown":
                if config_value != "y" or not (f"$({symbol})" in decision["text"] or
                        decision["text"] == f"#ifdef {symbol}"):
                    raise ValueError(f"Selected source condition is not pinned: {name}/{case['candidate_id']}")
            candidate = found.get(case["candidate_id"])
            if (candidate is None or candidate["source"]["path"] != source_info["path"] or
                    candidate["source"]["sha256"] != source_info["sha256"] or
                    candidate["source"]["line"] != source_info["line"] or
                    any(candidate[field] != case[field] for field in ("object", "operation", "handler"))):
                raise ValueError(f"Candidate differs from reviewed source: {name}/{case['candidate_id']}")
            status_ok = candidate.get("candidate_config_state") == case["expected_config_state"]
            registration_ok = None
            if case["registration_review"] == "SOURCE_PATH_CONDITIONAL":
                evidence = case["registration_evidence"]
                if _line(source, evidence) != evidence["text"]:
                    raise ValueError(f"Registration source changed: {name}/{case['candidate_id']}")
                if link := evidence.get("link"):
                    if _line(source, link) != link["text"]:
                        raise ValueError(f"Registration object link changed: {name}/{case['candidate_id']}")
                registration_ok = any(path["api"] == evidence["api"] and
                    path["path"] == evidence["path"] and path["line"] == evidence["line"] and
                    path["state"] == "CONDITIONAL" and path["root_resolved"]
                    for path in candidate["registration_paths"])
            results.append({"input": name, "stratum": case["stratum"],
                            "candidate_id": case["candidate_id"],
                            "status_correct": status_ok, "registration_correct": registration_ok})
    counts = Counter(row["stratum"] for row in results)
    return {"schema": "config-status-audit-result/1", "cases": len(results),
            "by_stratum": dict(counts),
            "config_status_correct": sum(row["status_correct"] for row in results),
            "registration_reviewed": sum(row["registration_correct"] is not None for row in results),
            "registration_correct": sum(row["registration_correct"] is True for row in results),
            "results": results,
            "limitation": "Output-stratified non-blind source/config sample; unknown registration cases are not scored as absent."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    parser.add_argument("--output", type=Path, default=PROJECT / "output/status-audit-result.json")
    args = parser.parse_args()
    result = check(args.gold)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: result[key] for key in ("cases", "by_stratum", "config_status_correct",
                                                 "registration_reviewed", "registration_correct")}, ensure_ascii=False))
    if result["config_status_correct"] != result["cases"] or \
            result["registration_correct"] != result["registration_reviewed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

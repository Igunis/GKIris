"""Validate manually reviewed case records without importing the analyzer."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from evaluation import CASES_DIR, SNAPSHOTS_DIR


REQUIRED = {
    "id", "split", "family", "abi", "endpoint", "operation", "object",
    "handler", "analysis_locator", "source_presence", "handler_link", "build_status",
    "source_path_status", "runtime_status", "build_conditions",
    "runtime_conditions", "evidence", "limitations",
}


def source_file(root: Path, relative: str) -> Path:
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts or not relative:
        raise ValueError(f"invalid source-relative path: {relative!r}")
    target = (root / path).resolve()
    if not target.is_relative_to(root.resolve()) or not target.is_file():
        raise ValueError(f"source file missing or outside root: {relative}")
    return target


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def validate(source_root: Path, snapshot_path: Path, cases_path: Path) -> tuple[int, int]:
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    if not isinstance(cases, list) or not cases:
        raise ValueError("case file must contain a nonempty JSON array")
    hashes = snapshot.get("sha256")
    if not isinstance(hashes, dict) or not hashes:
        raise ValueError("snapshot has no file hashes")

    for relative, expected in hashes.items():
        actual = digest(source_file(source_root, relative))
        if actual != expected:
            raise ValueError(f"source hash differs from snapshot: {relative}")

    seen = set()
    evidence_count = 0
    for case in cases:
        if not isinstance(case, dict) or REQUIRED - case.keys():
            raise ValueError(f"case missing required fields: {case.get('id', '?') if isinstance(case, dict) else '?'}")
        case_id = case["id"]
        if not isinstance(case_id, str) or not case_id or case_id in seen:
            raise ValueError(f"empty or duplicate case id: {case_id!r}")
        seen.add(case_id)
        if case["split"] not in {"pilot", "development", "holdout"}:
            raise ValueError(f"invalid split for {case_id}")
        locator = case["analysis_locator"]
        required_locator = ({"path", "abi", "number", "handler_expression"}
                            if isinstance(locator, dict) and locator.get("kind") == "syscall"
                            else {"path", "operation", "handler"})
        if not isinstance(locator, dict) or not required_locator <= locator.keys():
            raise ValueError(f"invalid analysis locator for {case_id}")
        if locator["path"] not in hashes:
            raise ValueError(f"locator source has no snapshot hash: {case_id}")
        if any(not isinstance(value, str) or not value for key, value in locator.items()
               if key != "number") or ("number" in locator and
                                   (not isinstance(locator["number"], int) or isinstance(locator["number"], bool))):
            raise ValueError(f"empty analysis locator value: {case_id}")
        if not isinstance(case["evidence"], list) or not case["evidence"]:
            raise ValueError(f"case has no evidence: {case_id}")
        for item in case["evidence"]:
            if not isinstance(item, dict) or not {"path", "line", "claim"} <= item.keys():
                raise ValueError(f"malformed evidence in {case_id}")
            relative = item["path"]
            if relative not in hashes:
                raise ValueError(f"evidence file has no snapshot hash: {case_id}: {relative}")
            line = item["line"]
            if not isinstance(line, int) or isinstance(line, bool) or line < 1:
                raise ValueError(f"invalid evidence line: {case_id}: {relative}:{line}")
            if not isinstance(item["claim"], str) or not item["claim"].strip():
                raise ValueError(f"empty evidence claim: {case_id}: {relative}:{line}")
            if line > len(source_file(source_root, relative).read_text(errors="replace").splitlines()):
                raise ValueError(f"evidence line outside file: {case_id}: {relative}:{line}")
            evidence_count += 1
    return len(cases), evidence_count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="GKI common source root")
    parser.add_argument("--snapshot", type=Path, default=SNAPSHOTS_DIR / "source_snapshot.json")
    parser.add_argument("--cases", type=Path, default=CASES_DIR / "pilot_cases.json")
    args = parser.parse_args()
    count, evidence_count = validate(args.source, args.snapshot, args.cases)
    print(f"validated {count} cases and {evidence_count} source references")


if __name__ == "__main__":
    main()

"""Track independent review-set breadth without calling it kernel-wide recall."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path


GROUPS = {
    "syscall": {"syscall"},
    "file_device_fd": {"file", "character_device", "anonymous_fd"},
    "ioctl": {"ioctl"},
    "block": {"block", "block_device"},
    "socket": {"socket", "socket_protocol", "socket_family"},
    "proc_debug": {"procfs", "debugfs", "seq"},
    "sys_config": {"sysfs", "configfs"},
    "sysctl": {"sysctl"},
    "netlink": {"netlink"},
}
MIN_CASES_PER_GROUP = 5
MIN_HOLDOUT_PER_GROUP = 1


def review_coverage(cases: list[dict]) -> dict:
    groups = {}
    ungrouped = []
    seen_ids = set()
    for case in cases:
        if case["id"] in seen_ids:
            raise ValueError(f"duplicate case id: {case['id']}")
        seen_ids.add(case["id"])
        if not any(case["family"] in members for members in GROUPS.values()):
            ungrouped.append({"id": case["id"], "family": case["family"]})
    for group, members in GROUPS.items():
        selected = [case for case in cases if case["family"] in members and
                    case["split"] in {"development", "holdout"}]
        splits = Counter(case["split"] for case in selected)
        states = Counter(case["source_path_status"] for case in selected)
        groups[group] = {
            "cases": len(selected), "development": splits["development"],
            "holdout": splits["holdout"], "path_labels": dict(sorted(states.items())),
            "missing_for_minimum": max(0, MIN_CASES_PER_GROUP - len(selected)),
            "missing_holdout": max(0, MIN_HOLDOUT_PER_GROUP - splits["holdout"]),
        }
    ready = not ungrouped and all(value["missing_for_minimum"] == 0 and
                                  value["missing_holdout"] == 0 for value in groups.values())
    return {"schema": "manual-review-coverage/1", "ready_for_minimum_review": ready,
            "minimum_cases_per_group": MIN_CASES_PER_GROUP,
            "minimum_holdout_per_group": MIN_HOLDOUT_PER_GROUP,
            "groups": groups, "ungrouped": ungrouped,
            "limitations": ["This checks case-set breadth, not analyzer completeness or unbiased sampling",
                            "Pilot cases do not count toward the independent review minimum",
                            "Label diversity and correctness still require manual review"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", action="append", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--check", action="store_true", help="exit nonzero until every group has its minimum")
    args = parser.parse_args()
    cases = []
    for path in args.cases:
        cases.extend(json.loads(path.read_text(encoding="utf-8")))
    result = review_coverage(cases)
    content = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(content, encoding="utf-8")
    else:
        print(content, end="")
    if args.check and not result["ready_for_minimum_review"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

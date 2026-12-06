"""Score a source-selected, frozen ioctl-table holdout against analysis JSON.

The gold file was selected from raw C text before candidate IDs or analysis
statuses were inspected. It measures recall for that narrow sampling frame.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import ijson


PROJECT = Path(__file__).resolve().parents[2]
GOLD = PROJECT / "evaluation/data/manual_review/source_first_holdout.json"


def _first_literal_ioctl(lines: list[str]):
    declarations = []
    for number, line in enumerate(lines, 1):
        match = re.search(r"\bstruct\s+file_operations\s+(\w+)\s*=\s*\{", line)
        if match:
            declarations.append((number, match[1]))
    for number, line in enumerate(lines, 1):
        match = re.search(r"\.unlocked_ioctl\s*=\s*([A-Za-z_]\w*)", line)
        if match:
            previous = [(start, name) for start, name in declarations if 0 < number - start < 80]
            if previous:
                start, name = previous[-1]
                return start, name, number, match[1], line.strip()
    return None


def check(gold_path: Path, analyses: dict[str, Path]) -> dict:
    gold = json.loads(gold_path.read_text())
    if gold.get("schema") != "source-first-holdout/1":
        raise ValueError("Unsupported holdout schema")
    seed = gold["selection"]["seed"]
    per_tree = gold["selection"]["per_tree"]
    results = []
    for tree in sorted(analyses):
        root = (PROJECT / "../kernel_sources" / tree).resolve()
        paths = []
        for path in root.rglob("*.c"):
            relative = path.relative_to(root).as_posix()
            if gold["selection"].get("scope") in {"drivers_fs", "drivers_fs_literal"} and not \
                    relative.startswith(("drivers/", "fs/")):
                continue
            try:
                body = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if ("struct file_operations" in body and ".read" in body and
                    ".unlocked_ioctl" in body and
                    (gold["selection"].get("scope") != "drivers_fs_literal" or
                     _first_literal_ioctl(body.splitlines()) is not None)):
                paths.append(relative)
        paths.sort(key=lambda item: hashlib.sha256(f"{seed}:{tree}:{item}".encode()).hexdigest())
        cases = [row for row in gold["cases"] if row["tree"] == tree]
        if len(cases) != per_tree or [row["source_path"] for row in cases] != paths[:per_tree]:
            raise ValueError(f"Source-first selection changed for {tree}")
        for row in cases:
            path = root / row["source_path"]
            if hashlib.sha256(path.read_bytes()).hexdigest() != row["source_sha256"]:
                raise ValueError(f"Frozen source changed: {path}")
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            if lines[row["field_line"] - 1].strip() != row["field_text"]:
                raise ValueError(f"Frozen field changed: {path}:{row['field_line']}")
            if row["object"] not in lines[row["object_line"] - 1]:
                raise ValueError(f"Frozen object changed: {path}:{row['object_line']}")
            if gold["selection"].get("scope") == "drivers_fs_literal":
                expected = (row["object_line"], row["object"], row["field_line"],
                            row["handler"], row["field_text"])
                if _first_literal_ioctl(lines) != expected:
                    raise ValueError(f"First literal ioctl label changed: {path}")
        path = analyses[tree]
        with path.open("rb") as stream:
            source_root = next(ijson.items(stream, "source_root"))
        if source_root != str(root):
            raise ValueError(f"Analysis source root differs for {tree}")
        wanted = {row["source_path"] for row in cases}
        found = []
        with path.open("rb") as stream:
            for candidate in ijson.items(stream, "interfaces.item"):
                if candidate["source"]["path"] in wanted:
                    found.append(candidate)
        for row in cases:
            matches = [item for item in found if
                       item["source"]["path"] == row["source_path"] and
                       item["source"].get("sha256") == row["source_sha256"] and
                       item["object"] == row["object"] and
                       item["operation"] == row["operation"] and
                       item["handler"] == row["handler"]]
            results.append({"tree": tree, "source_path": row["source_path"],
                            "object": row["object"], "handler": row["handler"],
                            "matches": len(matches), "candidate_ids": [item["id"] for item in matches]})
    counts = Counter("found" if row["matches"] == 1 else
                     "missing" if row["matches"] == 0 else "ambiguous" for row in results)
    return {"schema": "source-first-holdout-result/1",
            "gold_sha256": hashlib.sha256(gold_path.read_bytes()).hexdigest(),
            "summary": {"cases": len(results), **dict(counts)}, "results": results,
            "scope": "Literal file_operations.unlocked_ioctl definitions in hash-selected source files; does not estimate all-family recall, build presence or device access."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", type=Path, default=GOLD)
    parser.add_argument("--analysis", nargs=2, action="append", required=True,
                        metavar=("TREE", "PATH"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    analyses = {tree: Path(path) for tree, path in args.analysis}
    if len(analyses) != len(args.analysis):
        raise ValueError("Repeated tree input")
    result = check(args.gold, analyses)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(result["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()

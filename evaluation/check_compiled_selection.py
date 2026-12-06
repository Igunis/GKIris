"""Compare Kbuild decisions with recorded compiled source files, one command per row."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from gki_surface.config import Config
from gki_surface.kbuild import Kbuild
from gki_surface.model import digest, read_json


def check(build_path: Path) -> dict:
    build_path = build_path.resolve()
    build = read_json(build_path, "build")
    config_path = Path(build["config"]["path"])
    if build["config"]["kind"] != "final" or digest(config_path) != build["config"]["sha256"]:
        raise ValueError("A matching final .config is required")
    root = Path(build["source_root"])
    config = Config(build["config"]["values"], True)
    kbuild = Kbuild(root)
    states, reasons = Counter(), Counter()
    examples = {}
    source_hashes = {}
    decisions = {}
    for command in build["commands"]:
        path = command["file"]
        if path not in source_hashes:
            source_hashes[path] = digest(root / path)
        if source_hashes[path] != command["source_sha256"]:
            raise ValueError(f"Compiled source changed: {path}")
        if path not in decisions:
            decisions[path] = kbuild.explain(path, config)
        selection = decisions[path]
        states[selection["state"]] += 1
        if selection["state"] == "UNKNOWN":
            kinds = set(re.findall(r"\bKBUILD_[A-Z_0-9]+\b", selection["guard"]))
            reasons.update(re.sub(r"_\d+$", "", kind)
                           if kind.startswith("KBUILD_UNRESOLVED_CONDITIONAL_") else kind
                           for kind in kinds)
            for kind in kinds:
                examples.setdefault(kind, path)
    return {"schema": "compiled-kbuild-check/1", "build": str(build_path),
            "build_sha256": digest(build_path), "config_sha256": build["config"]["sha256"],
            "commands": len(build["commands"]), "unique_sources": len(source_hashes),
            "states": dict(states), "unknown_reasons": dict(reasons),
            "unknown_reason_examples": examples}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = check(args.build)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    print(json.dumps({key: result[key] for key in ("commands", "states", "unknown_reasons")}, ensure_ascii=False))
    if result["states"].get("EXCLUDED", 0):
        raise SystemExit(1)


if __name__ == "__main__":
    main()

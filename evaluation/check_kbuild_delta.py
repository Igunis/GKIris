"""Compare stored file selection with the current Kbuild evaluator on the same config."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import ijson

from gki_surface.config import Config
from gki_surface.kbuild import Kbuild
from gki_surface.model import digest, read_json


def check(analysis_path: Path, build_path: Path) -> dict:
    build = read_json(build_path, "build")
    config_path = Path(build["config"]["path"])
    if digest(config_path) != build["config"]["sha256"]:
        raise ValueError("Build config changed")
    with analysis_path.open("rb") as stream:
        source_root = next(ijson.items(stream, "source_root"))
    if source_root != build["source_root"]:
        raise ValueError("Analysis and build source roots differ")
    old = {}
    with analysis_path.open("rb") as stream:
        for row in ijson.items(stream, "interfaces.item"):
            path = row["source"]["path"]
            state = row["build"]["selection"]["state"]
            if path in old and old[path] != state:
                raise ValueError(f"Stored file selection differs within {path}")
            old[path] = state
    kbuild = Kbuild(Path(source_root))
    config = Config(build["config"]["values"], build["config"]["kind"] == "final")
    counts = Counter()
    examples = {}
    for path, previous in old.items():
        current = kbuild.explain(path, config)["state"]
        counts[(previous, current)] += 1
        if previous != current:
            examples.setdefault(f"{previous}->{current}", path)
    return {"schema": "kbuild-file-delta/1", "analysis": str(analysis_path.resolve()),
            "analysis_sha256": digest(analysis_path), "build": str(build_path.resolve()),
            "build_sha256": digest(build_path), "config_sha256": build["config"]["sha256"],
            "files": len(old),
            "transitions": {f"{before}->{after}": count for (before, after), count in counts.items()},
            "examples": examples}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--analysis", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = check(args.analysis, args.build)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"files": result["files"], "transitions": result["transitions"]},
                     ensure_ascii=False))
    if any(before in {"SELECTED", "EXCLUDED"} and before != after
           for transition in result["transitions"]
           for before, after in [transition.split("->")]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()

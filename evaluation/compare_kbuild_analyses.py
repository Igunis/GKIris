"""Audit new analysis against its pre-Kbuild-change candidate snapshot."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import ijson

from gki_surface.model import digest


def compare(previous: Path, current: Path) -> dict:
    with previous.open("rb") as stream:
        old = {row["id"]: row for row in ijson.items(stream, "interfaces.item")}
    with current.open("rb") as stream:
        new = {row["id"]: row for row in ijson.items(stream, "interfaces.item")}
    if len(old) != len(new) or set(old) != set(new):
        raise ValueError("Candidate IDs changed")
    build, config, registration = Counter(), Counter(), Counter()
    for candidate_id, before in old.items():
        after = new[candidate_id]
        if any(before[key] != after[key] for key in
               ("source", "object_id", "object", "operation", "handler", "binding_state")):
            raise ValueError(f"Source candidate changed: {candidate_id}")
        a, b = before["build"]["selection"]["state"], after["build"]["selection"]["state"]
        if a != b and a != "UNKNOWN":
            raise ValueError(f"Previously decided build state changed: {candidate_id}")
        build[(a, b)] += 1
        a, b = before["candidate_config_state"], after["candidate_config_state"]
        if a != b and a not in {"UNKNOWN", "NO_HANDLER"}:
            raise ValueError(f"Previously decided config state changed: {candidate_id}")
        config[(a, b)] += 1
        a, b = before["registration_state"], after["registration_state"]
        if a != b and before["build"]["selection"]["state"] != "UNKNOWN":
            raise ValueError(f"Unrelated registration state changed: {candidate_id}")
        registration[(a, b)] += 1
    def format_counts(counts):
        return {f"{a}->{b}": count for (a, b), count in sorted(counts.items())}
    return {"schema": "analysis-kbuild-delta/1", "previous": str(previous.resolve()),
            "previous_sha256": digest(previous), "current": str(current.resolve()),
            "current_sha256": digest(current), "candidates": len(old),
            "build_states": format_counts(build), "candidate_config_states": format_counts(config),
            "registration_states": format_counts(registration)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = compare(args.previous, args.current)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"candidates": result["candidates"],
                      "build_changes": {key: value for key, value in result["build_states"].items()
                                        if key.split("->")[0] != key.split("->")[1]},
                      "config_changes": {key: value for key, value in result["candidate_config_states"].items()
                                         if key.split("->")[0] != key.split("->")[1]}},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()

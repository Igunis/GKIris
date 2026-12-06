"""Plan a bounded Clang pass for source facts the syntax index could not settle."""
from __future__ import annotations

from collections import defaultdict, deque
from pathlib import Path

from .model import SCHEMA


FALLBACK_REASONS = {
    "C_SYNTAX_UNRESOLVED", "POSITIONAL_LAYOUT_UNRESOLVED",
    "UNMODELED_INTERFACE_MACRO", "REGISTRATION_MACRO_ARGUMENT_UNRESOLVED",
    "UNMODELED_REGISTRATION_API",
}


def ast_fallback_plan(index: dict, build: dict) -> dict:
    if index.get("kind") != "index" or build.get("kind") != "build":
        raise ValueError("Fallback planning needs an index and build")
    if Path(index["source_root"]).resolve() != Path(build["source_root"]).resolve():
        raise ValueError("Source roots do not match")
    if index.get("source_roots") or build.get("source_roots"):
        raise ValueError("Plan each source component against its original build record")

    triggers = defaultdict(list)
    for row in index.get("diagnostics", []):
        if row.get("reason") in FALLBACK_REASONS and isinstance(row.get("path"), str):
            triggers[row["path"]].append({key: row[key] for key in
                ("path", "line", "reason", "macro", "api", "object", "struct") if key in row})

    includes = defaultdict(list)
    for row in index.get("includes", []):
        includes[row["path"]].append(row["target"])

    def reachable(start: str) -> set[str]:
        seen, queue = set(), deque([start])
        while queue:
            path = queue.popleft()
            if path in seen:
                continue
            seen.add(path)
            queue.extend(includes.get(path, ()))
        return seen

    commands = defaultdict(list)
    for row in build.get("commands", []):
        commands[row["file"]].append(row)
    entries, covered = [], set()
    for source_file in sorted(commands):
        affected = sorted(path for path in reachable(source_file) if path in triggers)
        if not affected:
            continue
        covered.update(affected)
        reasons = sorted({item["reason"] for path in affected for item in triggers[path]})
        entries.append({"file": source_file, "command_ids": sorted(row["id"] for row in commands[source_file]),
                        "reasons": reasons, "trigger_paths": affected,
                        "trigger_count": sum(len(triggers[path]) for path in affected),
                        "state": "SELECTED"})
    unmatched = [{"path": path, "reasons": sorted({row["reason"] for row in rows}),
                  "trigger_count": len(rows), "state": "NO_COMPILE_COMMAND_REACHES_PATH"}
                 for path, rows in sorted(triggers.items()) if path not in covered]
    return {"schema": SCHEMA, "kind": "ast-fallback-plan",
            "source_root": index["source_root"], "source_digest": index["source_digest"],
            "config_sha256": build["config"]["sha256"],
            "entries": entries, "unmatched": unmatched,
            "summary": {"selected_translation_units": len(entries),
                        "selected_commands": sum(len(row["command_ids"]) for row in entries),
                        "diagnostic_paths": len(triggers), "covered_paths": len(covered),
                        "unmatched_paths": len(unmatched)},
            "limitations": [
                "The plan selects translation units whose recorded include graph reaches a diagnostic path.",
                "A missing include edge can leave a header diagnostic unmatched.",
                "Selection makes Clang work smaller; it does not convert compiler failure into absence evidence."]}


def plan_files(plan: dict, build: dict) -> list[str]:
    if plan.get("kind") != "ast-fallback-plan" or plan.get("schema") != SCHEMA:
        raise ValueError("Invalid AST fallback plan")
    if Path(plan["source_root"]).resolve() != Path(build["source_root"]).resolve() or \
            plan.get("config_sha256") != build["config"]["sha256"]:
        raise ValueError("Fallback plan does not match the build")
    available = {row["id"] for row in build.get("commands", [])}
    for entry in plan.get("entries", []):
        if not set(entry.get("command_ids", ())) <= available:
            raise ValueError("Fallback plan references commands absent from the build")
    return [row["file"] for row in plan.get("entries", []) if row.get("state") == "SELECTED"]

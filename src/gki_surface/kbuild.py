"""Explain supported Kbuild edges, leaving complex make expressions unresolved."""
from __future__ import annotations

import re
from pathlib import Path

from .config import Config, conjunction, disjunction


class Kbuild:
    def __init__(self, root: Path):
        self.root = root
        self.cache = {}

    def rules(self, directory: Path) -> list[dict]:
        key = str(directory)
        if key in self.cache:
            return self.cache[key]
        path = directory / "Kbuild"
        if not path.is_file():
            path = directory / "Makefile"
        rules = []
        if path.is_file():
            content = path.read_text(encoding="utf-8", errors="replace")
            logical, start, conditions = "", 1, []
            for number, raw in enumerate(content.splitlines(), 1):
                if not logical:
                    start = number
                logical += raw.rstrip().removesuffix("\\") + " "
                if raw.rstrip().endswith("\\"):
                    continue
                line, logical = logical.split("#", 1)[0].strip(), ""
                if re.match(r"(?:ifeq|ifneq|ifdef|ifndef)\b", line):
                    conditions.append(line)
                    continue
                if line == "endif":
                    if conditions:
                        conditions.pop()
                    continue
                if line.startswith("else") and conditions:
                    conditions[-1] = "else " + conditions[-1]
                    continue
                match = re.match(r"([\w.-]+)-(y|m|objs|\$\(CONFIG_\w+\))\s*(?:\+=|:=|=)\s*(.*)", line)
                if not match:
                    continue
                owner, selector, value = match.groups()
                for target in value.split():
                    if not re.fullmatch(r"[\w./+-]+(?:\.o|/)", target):
                        continue
                    guard = f"IS_ENABLED({selector[2:-1]})" if selector.startswith("$(") else "1"
                    # Make conditionals need their own semantics; never assume true.
                    if conditions:
                        guard = conjunction(guard, "KBUILD_UNRESOLVED_CONDITIONAL")
                    rules.append({"owner": owner, "selector": selector, "target": target,
                                  "guard": guard, "path": path.relative_to(self.root).as_posix(), "line": start})
        self.cache[key] = rules
        return rules

    def explain(self, source: str, config: Config) -> dict:
        path = self.root / source
        if path.suffix not in {".c", ".S", ".s"}:
            return {"state": "UNKNOWN", "guard": "KBUILD_HEADER_CONTEXT", "evidence": [], "module": None}
        evidence = []

        def local(directory: Path, target: str, seen: set) -> tuple[str, list[str]]:
            key = str(directory), target
            if key in seen:
                return "KBUILD_CYCLE", []
            alternatives, modes = [], []
            for rule in self.rules(directory):
                if rule["target"] != target:
                    continue
                evidence.append(rule)
                if rule["owner"] in {"obj", "lib", "core", "drivers", "net"}:
                    alternatives.append(rule["guard"])
                    selector = rule["selector"]
                    mode = config.value(selector[2:-1]) if selector.startswith("$(") else selector
                    modes.append(mode)
                else:
                    parent, inherited = local(directory, rule["owner"] + ".o", seen | {key})
                    alternatives.append(conjunction(rule["guard"], parent))
                    modes.extend(inherited)
            return (disjunction(alternatives) if alternatives else "KBUILD_UNRESOLVED"), modes

        guard, modes = local(path.parent, path.with_suffix(".o").name, set())
        directory = path.parent
        while directory != self.root and directory.parent.is_relative_to(self.root):
            parent_guard, parent_modes = local(directory.parent, directory.name + "/", set())
            # Top-level aggregation has special variables; unknown is preserved.
            guard = conjunction(guard, parent_guard)
            if "m" in parent_modes:
                modes = ["m"]
            directory = directory.parent
        module = True if modes and set(modes) == {"m"} else False if modes and set(modes) == {"y"} else None
        value = config.evaluate(guard, module)
        return {"state": "EXCLUDED" if value is False else "SELECTED" if value is True else "UNKNOWN",
                "guard": guard, "evidence": evidence, "module": module}

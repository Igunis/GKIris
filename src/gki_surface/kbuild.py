"""Explain literal Kbuild paths; unresolved make evaluation remains explicit."""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from .config import Config, conjunction, disjunction


def all_of(*terms):
    return "0" if "0" in terms else conjunction(*terms)


def any_of(terms):
    return "1" if "1" in terms else disjunction([t for t in terms if t != "0"])


class Kbuild:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.cache = {}
        self.expanded = {}

    def rules(self, directory: Path) -> list[dict]:
        key = str(directory)
        if key in self.cache:
            return self.cache[key]
        path = directory / "Kbuild"
        if not path.is_file():
            path = directory / "Makefile"
        rules = []
        if path.is_file():
            logical, start, conditions = "", 1, []
            for number, raw in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if not logical:
                    start = number
                logical += raw.rstrip().removesuffix("\\") + " "
                if raw.rstrip().endswith("\\"):
                    continue
                line, logical = logical.split("#", 1)[0].strip(), ""
                if re.match(r"(?:ifeq|ifneq|ifdef|ifndef)\b", line):
                    conditions.append(f"KBUILD_UNRESOLVED_CONDITIONAL_{number}")
                    continue
                if line == "endif":
                    if conditions:
                        conditions.pop()
                    continue
                if line.startswith("else") and conditions:
                    conditions[-1] = f"!({conditions[-1]})"
                    continue
                include = re.fullmatch(r"(-?include|sinclude)\s+(.+)", line)
                if include:
                    rules.append({"directive": include[1], "value": include[2],
                                  "reason": "KBUILD_UNRESOLVED_INCLUDE", "guard": conjunction(*conditions),
                                  "path": path.relative_to(self.root).as_posix(), "line": start})
                    continue
                match = re.fullmatch(r"([\w.-]+)-(\S+?)\s*(\+=|:=|=)\s*(.*)", line)
                if not match:
                    continue
                owner, selector, operator, value = match.groups()
                if owner in {"asflags", "ccflags", "cppflags", "ldflags", "subdir-asflags", "subdir-ccflags",
                             "extra", "always", "hostprogs", "userprogs", "subdir"}:
                    continue
                if selector not in {"y", "m", "objs", "n"} and not selector.startswith("$("):
                    continue
                rules.append({"owner": owner, "selector": selector, "operator": operator, "value": value,
                              "guard": conjunction(*conditions), "path": path.relative_to(self.root).as_posix(), "line": start})
        self.cache[key] = rules
        return rules

    def explain(self, source: str, config: Config) -> dict:
        path = self.root / source
        if path.suffix not in {".c", ".S", ".s"}:
            return {"state": "UNKNOWN", "guard": "KBUILD_HEADER_CONTEXT", "evidence": [], "module": None}
        evidence, evidence_seen, expanded = [], set(), self.expanded

        def record(rule):
            if id(rule) not in evidence_seen:
                evidence_seen.add(id(rule))
                evidence.append(rule)

        def edges(directory):
            if directory in expanded:
                return expanded[directory]
            result = []
            for rule in self.rules(directory):
                if rule.get("reason") == "KBUILD_UNRESOLVED_INCLUDE":
                    result.append({**rule, "target": None})
                    continue
                selector = rule["selector"]
                symbol = re.fullmatch(r"\$\((CONFIG_\w+)\)", selector)
                # shortcut: literal lists only; variable/function RHS requires make evaluation.
                tokens = re.findall(r"\$\([^)]*\)|\S+", rule["value"])
                targets = [t if re.fullmatch(r"[\w./+-]+(?:\.o|/)", t) else None for t in tokens]
                for suffix in ("y", "m", "objs", "n"):
                    if symbol:
                        choice = f"{'IS_BUILTIN' if suffix == 'y' else 'IS_MODULE'}({symbol[1]})" if suffix in {"y", "m"} else "0"
                    elif selector in {"y", "m", "objs", "n"}:
                        choice = "1" if suffix == selector else "0"
                    else:
                        choice = "KBUILD_UNRESOLVED_SELECTOR" if suffix in {"y", "m"} else "0"
                    guard = all_of(rule["guard"], choice)
                    if rule["operator"] != "+=":
                        for old in result:
                            if (old.get("owner"), old.get("suffix")) == (rule["owner"], suffix):
                                old["guard"] = all_of(old["guard"], f"!({guard})")
                    for target in targets:
                        result.append({**rule, "suffix": suffix, "target": target,
                                       "guard": all_of(guard, "KBUILD_UNRESOLVED_VALUE" if target is None else "1")})
            expanded[directory] = result
            return result

        @lru_cache(maxsize=None)
        def local(directory, target, seen=frozenset()):
            key = directory, target
            if key in seen:
                return ("KBUILD_CYCLE",) * 3
            includes = [r for r in edges(directory) if r.get("reason") == "KBUILD_UNRESOLVED_INCLUDE"]
            if includes:
                # shortcut: no include evaluation; an include may add or replace any object list.
                # Retain uncertainty until an include-aware make model can prove its effects.
                for rule in includes:
                    record(rule)
                return (conjunction("KBUILD_UNRESOLVED_INCLUDE", any_of([r["guard"] for r in includes])),) * 3
            direct_y, direct_m, composite = [], [], []
            found = False
            for rule in edges(directory):
                if rule["target"] not in (target, None):
                    continue
                found = True
                record(rule)
                owner, suffix, guard = rule["owner"], rule["suffix"], rule["guard"]
                if owner in {"obj", "lib", "core", "drivers", "net"}:
                    if suffix == "y" or owner == "lib" and suffix == "m":
                        direct_y.append(guard)
                    elif suffix == "m":
                        direct_m.append(guard)
                elif suffix in {"y", "m", "objs"}:
                    selected, builtin, module = local(directory, owner + ".o", seen | {key})
                    composite.append((all_of(guard, module if suffix == "m" else selected),
                                      "0" if suffix == "m" else all_of(guard, builtin), all_of(guard, module)))
            if not found:
                return ("KBUILD_UNRESOLVED",) * 3
            y, m = any_of(direct_y), any_of(direct_m)
            # Makefile.lib filters obj-m by obj-y before expanding composites.
            return (any_of([y, m, *[c[0] for c in composite]]),
                    any_of([y, *[c[1] for c in composite]]),
                    any_of([all_of(m, f"!({y})"), *[c[2] for c in composite]]))

        def combine(child, parent):
            selected, builtin, module = child
            reachable, parent_builtin, _ = parent
            # An m directory does not turn its obj-y children into modules.
            return (any_of([all_of(parent_builtin, selected), all_of(reachable, module)]),
                    all_of(parent_builtin, builtin), all_of(reachable, module))

        directories = {self.root: ("1", "1", "0")}

        def descend(child, parent):
            # obj-y subdirectories still supply modules.order below an m parent.
            return all_of(child[0], parent[0]), all_of(child[1], parent[1]), "0"

        def directory_context(directory):
            if directory in directories:
                return directories[directory]
            alternatives = []
            ancestor = directory.parent
            while ancestor.is_relative_to(self.root):
                target = directory.relative_to(ancestor).as_posix() + "/"
                if any(r["target"] in (target, None) for r in edges(ancestor)):
                    alternatives.append(descend(local(ancestor, target), directory_context(ancestor)))
                if ancestor == self.root:
                    break
                ancestor = ancestor.parent
            if not alternatives:
                alternatives.append(descend(("KBUILD_UNRESOLVED",) * 3, directory_context(directory.parent)))
            result = tuple(any_of([a[i] for a in alternatives]) for i in range(3))
            directories[directory] = result
            return result

        guard, builtin, modular = combine(local(path.parent, path.with_suffix(".o").name), directory_context(path.parent))
        local.cache_clear()
        value = config.evaluate(guard)
        y, m = config.evaluate(builtin), config.evaluate(modular)
        module = None if value is False else True if y is False and m is not False else False if m is False and y is not False else None
        return {"state": "EXCLUDED" if value is False else "SELECTED" if value is True else "UNKNOWN",
                "guard": guard, "evidence": evidence, "module": module}

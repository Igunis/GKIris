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


def _config_conditional(line: str) -> str | None:
    """Translate simple make conditionals to the same three-valued config language.

    Make compares an unset CONFIG_ variable as an empty string. More complex
    make expressions remain unresolved rather than being guessed from .config.
    """
    match = re.fullmatch(r"(ifdef|ifndef)\s+(CONFIG_\w+)", line)
    if match:
        condition = f"IS_ENABLED({match[2]})"
        return condition if match[1] == "ifdef" else f"!({condition})"
    match = re.fullmatch(r"(ifeq|ifneq)\s*\(\s*\$\((CONFIG_\w+)\)\s*,\s*(y|m|)\s*\)", line)
    if match:
        condition = (f"IS_BUILTIN({match[2]})" if match[3] == "y" else
                     f"IS_MODULE({match[2]})" if match[3] == "m" else
                     f"!(IS_ENABLED({match[2]}))")
        return condition if match[1] == "ifeq" else f"!({condition})"
    return None


class Kbuild:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.cache = {}
        self.expanded = {}
        makefile = self.root / "Makefile"
        self.kernel_top = makefile.is_file() and bool(re.search(
            r"^VERSION\s*=\s*\d+\s*$", makefile.read_text(encoding="utf-8", errors="replace"), re.M))
        top_kbuild = self.root / "Kbuild"
        self.top_kbuild_selects_sources = top_kbuild.is_file() and bool(re.search(
            r"^obj-(?:y|m|\$\(CONFIG_\w+\))\s*(?:\+?[:?]?=)",
            top_kbuild.read_text(encoding="utf-8", errors="replace"), re.M))

    def rules(self, directory: Path) -> list[dict]:
        key = str(directory)
        if key in self.cache:
            return self.cache[key]
        # The top-level Makefile owns core-y/drivers-y traversal. Its Kbuild
        # only generates headers and does not select source directories.
        path = directory / "Kbuild"
        if (directory == self.root and self.kernel_top and not self.top_kbuild_selects_sources) or not path.is_file():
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
                    known = _config_conditional(line)
                    if directory == self.root and self.kernel_top and path.name == "Makefile":
                        # Model the final, ordinary in-tree build invocation.
                        # The initial O= sub-make and *config-only branches do
                        # not select translation units for a kernel build.
                        empty = re.fullmatch(r"(ifeq|ifneq)\s*\(\s*\$\((KBUILD_EXTMOD|need-sub-make)\)\s*,\s*\)", line)
                        absent = re.fullmatch(r"(ifdef|ifndef)\s+(mixed-build|config-build)", line)
                        if empty:
                            known = "1" if empty[1] == "ifeq" else "0"
                        elif absent:
                            known = "0" if absent[1] == "ifdef" else "1"
                    conditions.append(known if known is not None else f"KBUILD_UNRESOLVED_CONDITIONAL_{number}")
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
                    # The top-level .cmd include restores recorded dependency commands;
                    # it does not contribute source/object selection rules.
                    if directory == self.root and self.kernel_top and path.name == "Makefile" and include[2] == "$(foreach f,$(existing-targets),$(dir $(f)).$(notdir $(f)).cmd)":
                        continue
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
        # Only the SRCARCH literal expansion depends on this config value;
        # never reuse those expanded edges for a different architecture state.
        evidence, evidence_seen = [], set()
        expanded = self.expanded.setdefault(config.value("CONFIG_ARM64") == "y", {})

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
                value = rule["value"]
                # In an arm64 configuration SRCARCH names arch/arm64. This
                # literal top-level directory is otherwise treated as an
                # opaque value and hides every architecture source below it.
                if config.value("CONFIG_ARM64") == "y":
                    value = re.sub(r"(?<!\S)arch/\$\(SRCARCH\)/(?=\s|$)", "arch/arm64/", value)
                tokens = re.findall(r"\$\([^)]*\)|\S+", value)
                targets = [t if re.fullmatch(r"[\w./+-]+(?:\.o|/)", t) else None for t in tokens]
                for suffix in ("y", "m", "objs", "n"):
                    if symbol:
                        choice = f"{'IS_BUILTIN' if suffix == 'y' else 'IS_MODULE'}({symbol[1]})" if suffix in {"y", "m"} else "0"
                    elif selector in {"y", "m", "objs", "n"}:
                        choice = "1" if suffix == selector else "0"
                    else:
                        choice = "KBUILD_UNRESOLVED_SELECTOR" if suffix in {"y", "m"} else "0"
                    guard = all_of(rule["guard"], choice)
                    # A simple := assignment can include the value accumulated
                    # so far (crypto_algapi-y := ... $(crypto_algapi-y)). In
                    # that case the earlier literal members are retained.
                    retains_previous = (rule["operator"] == ":=" and
                                        f"$({rule['owner']}-{selector})" in value.split())
                    if rule["operator"] != "+=" and not retains_previous:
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
            direct_y, direct_m, composite = [], [], []
            direct_rules = []
            found = False
            for rule in edges(directory):
                if rule.get("reason") == "KBUILD_UNRESOLVED_INCLUDE":
                    continue
                if rule["target"] not in (target, None):
                    continue
                if rule["target"] is None and rule["owner"] not in {"obj", "lib", "core", "drivers", "net"} \
                        and target != rule["owner"] + ".o":
                    # An opaque RHS of an unrelated make variable (for example
                    # KBUILD_CFLAGS or tape-y while resolving vmcp.o) is not a
                    # possible path to this target.
                    continue
                found = True
                record(rule)
                owner, suffix, guard = rule["owner"], rule["suffix"], rule["guard"]
                if owner in {"obj", "lib", "core", "drivers", "net"}:
                    if suffix == "y" or owner == "lib" and suffix == "m":
                        direct_y.append(guard)
                        direct_rules.append(("y", guard, rule["line"]))
                    elif suffix == "m":
                        direct_m.append(guard)
                        direct_rules.append(("m", guard, rule["line"]))
                elif suffix in {"y", "m", "objs"}:
                    selected, builtin, module = local(directory, owner + ".o", seen | {key})
                    composite.append((all_of(guard, module if suffix == "m" else selected),
                                      "0" if suffix == "m" else all_of(guard, builtin), all_of(guard, module)))
            active_includes = [r for r in includes if config.evaluate(r["guard"]) is not False]
            if active_includes:
                for rule in active_includes:
                    record(rule)
                # A later unconditional append is guaranteed to retain its object,
                # even if an earlier include assigned the same list. A later include
                # can still replace the list, so it keeps the result unresolved.
                last_include = max(r["line"] for r in active_includes)
                guaranteed_y = any(kind == "y" and line > last_include and config.evaluate(guard) is True
                                   for kind, guard, line in direct_rules)
                if guaranteed_y:
                    return "1", "1", "0"
                guaranteed_m = any(kind == "m" and line > last_include and config.evaluate(guard) is True
                                   for kind, guard, line in direct_rules)
                if guaranteed_m:
                    return "1", "KBUILD_UNRESOLVED_INCLUDE", "KBUILD_UNRESOLVED_INCLUDE"
                return (conjunction("KBUILD_UNRESOLVED_INCLUDE", any_of([r["guard"] for r in active_includes])),) * 3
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

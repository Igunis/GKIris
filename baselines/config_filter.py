"""B1 baseline: filter B0 matches only when simple CPP guards are decisive."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from baselines.lexical import scan


ASSIGNMENT = re.compile(r"^(CONFIG_[A-Za-z0-9_]+)=(.+)$")
DISABLED = re.compile(r"^# (CONFIG_[A-Za-z0-9_]+) is not set$")
DIRECTIVE = re.compile(r"^\s*#\s*(if|ifdef|ifndef|elif|elifdef|elifndef|else|endif)\b(.*)$")
DEFINED = re.compile(r"^(!\s*)?defined\s*(?:\(\s*(CONFIG_[A-Za-z0-9_]+)\s*\)|(CONFIG_[A-Za-z0-9_]+))$")
SYMBOL = re.compile(r"^CONFIG_[A-Za-z0-9_]+$")


def read_config(path: Path) -> dict[str, str]:
    symbols = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        assignment = ASSIGNMENT.fullmatch(line)
        disabled = DISABLED.fullmatch(line)
        if assignment:
            symbols[assignment.group(1)] = assignment.group(2)
        elif disabled:
            symbols[disabled.group(1)] = "n"
    return symbols


def is_defined(name: str, config: dict[str, str]) -> bool | None:
    if name in config:
        return config[name] not in {"n", "m"}
    if name.endswith("_MODULE"):
        base = name[:-7]
        if base not in config:
            return None
        return config[base] == "m"
    return None


def condition(expression: str, config: dict[str, str]) -> bool | None:
    expression = expression.strip()
    if expression in {"0", "1"}:
        return expression == "1"
    match = DEFINED.fullmatch(expression)
    if match:
        result = is_defined(match.group(2) or match.group(3), config)
        return None if result is None else (not result if match.group(1) else result)
    return None


def both(left: bool | None, right: bool | None) -> bool | None:
    if left is False or right is False:
        return False
    if left is True and right is True:
        return True
    return None


def line_states(path: Path, config: dict[str, str]) -> list[dict]:
    """Return ACTIVE/INACTIVE/UNKNOWN for each physical source line."""
    current: bool | None = True
    stack: list[dict] = []
    result = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        directive = DIRECTIVE.match(line)
        if directive:
            kind, expression = directive.group(1), directive.group(2).strip()
            if kind in {"if", "ifdef", "ifndef"}:
                if kind == "if":
                    branch = condition(expression, config)
                else:
                    branch = is_defined(expression, config) if SYMBOL.fullmatch(expression) else None
                    if kind == "ifndef" and branch is not None:
                        branch = not branch
                stack.append({"parent": current, "seen_true": branch is True,
                              "seen_unknown": branch is None, "branch": line.strip()})
                current = both(current, branch)
            elif kind in {"elif", "elifdef", "elifndef", "else"} and stack:
                frame = stack[-1]
                if kind == "else":
                    branch = False if frame["seen_true"] else (None if frame["seen_unknown"] else True)
                else:
                    if kind == "elif":
                        tested = condition(expression, config)
                    elif kind == "elifdef":
                        tested = is_defined(expression, config) if SYMBOL.fullmatch(expression) else None
                    else:
                        tested = is_defined(expression, config) if SYMBOL.fullmatch(expression) else None
                        if tested is not None:
                            tested = not tested
                    branch = False if frame["seen_true"] else (
                        False if tested is False else None if frame["seen_unknown"] else tested
                    )
                    frame["seen_true"] = frame["seen_true"] or tested is True
                    frame["seen_unknown"] = frame["seen_unknown"] or tested is None
                frame["branch"] = line.strip()
                current = both(frame["parent"], branch)
            elif kind == "endif":
                current = stack.pop()["parent"] if stack else None
        result.append({"state": "ACTIVE" if current is True else "INACTIVE" if current is False else "UNKNOWN",
                       "guards": [frame["branch"] for frame in stack]})
    return result


def filter_matches(source_root: Path, config_path: Path, files: list[Path] | None = None) -> dict:
    config = read_config(config_path)
    raw = scan(source_root, files)
    classified = {}
    kept = []
    excluded = []
    for match in raw["matches"]:
        relative = match["path"]
        if relative not in classified:
            classified[relative] = line_states(source_root / relative, config)
        line = classified[relative][match["line"] - 1]
        entry = {**match, "cpp_state": line["state"], "cpp_guards": line["guards"]}
        (excluded if line["state"] == "INACTIVE" else kept).append(entry)
    return {
        "schema": "simple-config-baseline/2",
        "source_root": raw["source_root"],
        "config_path": str(config_path.resolve()),
        "files_scanned": raw["files_scanned"],
        "matches": kept,
        "excluded_by_simple_cpp": excluded,
        "unknown_cpp_matches": sum(item["cpp_state"] == "UNKNOWN" for item in kept),
        "limitations": [
            "Only direct CONFIG #ifdef/#ifndef, single defined(), and literal #if 0/1 are decided",
            "Missing CONFIG symbols and complex conditions remain UNKNOWN, not excluded",
            "No Kbuild, registration, generated-header, or final-binary verification",
            "Module-context and compiler-command semantics are not reconstructed",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--config", required=True, type=Path, help="a final .config, not a fragment")
    parser.add_argument("--file", action="append", type=Path, help="source-relative C file; repeatable")
    parser.add_argument("--output", type=Path, help="JSON output path; default stdout")
    args = parser.parse_args()
    result = filter_matches(args.source, args.config, args.file)
    content = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(content, encoding="utf-8")
    else:
        print(content, end="")


if __name__ == "__main__":
    main()

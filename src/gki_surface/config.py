"""Conservative CPP/config evaluation; never eval() source expressions."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


def conjunction(*terms: str) -> str:
    terms = tuple(dict.fromkeys(t for t in terms if t and t != "1"))
    return " && ".join(f"({t})" for t in terms) or "1"


def disjunction(terms: list[str]) -> str:
    return " || ".join(f"({t})" for t in dict.fromkeys(terms)) or "0"


@dataclass
class Config:
    values: dict[str, str]
    complete: bool = True
    macros: dict[str, int] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path, complete: bool = True) -> "Config":
        values = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            match = re.fullmatch(r"# (CONFIG_\w+) is not set", line)
            if match:
                values[match[1]] = "n"
            elif re.match(r"CONFIG_\w+=", line):
                key, value = line.split("=", 1)
                values[key] = value
        return cls(values, complete)

    def value(self, name: str) -> str | None:
        return self.values.get(name, "n" if self.complete else None)

    def symbol(self, name: str, module: bool | None) -> int | None:
        if name == "MODULE":
            return None if module is None else int(module)
        if not name.startswith("CONFIG_"):
            return self.macros.get(name, {"true": 1, "false": 0, "NULL": 0}.get(name))
        if name.endswith("_MODULE"):
            val = self.value(name[:-7])
            return None if val is None else int(val == "m")
        val = self.value(name)
        if val is None:
            return None
        if val in ("y", "m", "n"):
            return int(val == "y")
        try:
            return int(val, 0)
        except ValueError:
            return None

    def evaluate(self, expression: str, module: bool | None = None) -> bool | None:
        value = Expression(self, module).parse(expression)
        return None if value is None else bool(value)


class Expression:
    TOKEN = re.compile(r"\s*(defined|IS_ENABLED|IS_REACHABLE|IS_BUILTIN|IS_MODULE|[A-Za-z_]\w*|0[xX][\da-fA-F]+[uUlL]*|\d+[uUlL]*|&&|\|\||==|!=|<=|>=|<<|>>|[()!~+\-*/%<>&|^])")
    PRIORITY = {"||": 1, "&&": 2, "|": 3, "^": 4, "&": 5,
                "==": 6, "!=": 6, "<": 7, ">": 7, "<=": 7, ">=": 7,
                "<<": 8, ">>": 8, "+": 9, "-": 9, "*": 10, "/": 10, "%": 10}

    def __init__(self, config: Config, module: bool | None):
        self.config, self.module = config, module
        self.tokens: list[str] = []
        self.pos = 0

    def parse(self, source: str) -> int | None:
        source = re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.S).strip()
        end = 0
        for match in self.TOKEN.finditer(source):
            if match.start() != end:
                return None
            self.tokens.append(match[1])
            end = match.end()
        if end != len(source) or not self.tokens:
            return None
        try:
            value = self.expr(0)
            return value if self.pos == len(self.tokens) else None
        except (ValueError, IndexError, ZeroDivisionError, OverflowError):
            return None

    def take(self) -> str:
        token = self.tokens[self.pos]
        self.pos += 1
        return token

    def expr(self, precedence: int) -> int | None:
        token = self.take()
        if token == "(":
            left = self.expr(0)
            if self.take() != ")":
                raise ValueError()
        elif token in ("!", "~", "-", "+"):
            val = self.expr(11)
            left = None if val is None else {"!": lambda: int(not val), "~": lambda: ~val,
                                             "-": lambda: -val, "+": lambda: val}[token]()
        elif token in ("defined", "IS_ENABLED", "IS_REACHABLE", "IS_BUILTIN", "IS_MODULE"):
            name = self.take()
            if name == "(":
                name = self.take()
                if self.take() != ")":
                    raise ValueError()
            if token == "defined":
                value = self.config.symbol(name, self.module)
                # Numeric CONFIG options are defined even when their value is zero.
                raw = self.config.value(name) if name.startswith("CONFIG_") else None
                left = int(raw not in ("n", "m")) if raw is not None and not name.endswith("_MODULE") else (None if value is None else int(bool(value)))
                if name in self.config.macros:
                    left = 1
            else:
                value = self.config.value(name)
                if value is None:
                    left = None
                elif token == "IS_REACHABLE" and value == "m":
                    left = None if self.module is None else int(self.module)
                else:
                    left = int(value in ({"y", "m"} if token in ("IS_ENABLED", "IS_REACHABLE") else {"m"} if token == "IS_MODULE" else {"y"}))
        elif token[0].isdigit():
            left = int(re.sub(r"[uUlL]+$", "", token), 0) if token != "0" else 0
        else:
            left = self.config.symbol(token, self.module)
        while self.pos < len(self.tokens):
            op = self.tokens[self.pos]
            priority = self.PRIORITY.get(op, -1)
            if priority < precedence:
                break
            self.pos += 1
            right = self.expr(priority + 1)
            left = self.binary(op, left, right)
        return left

    @staticmethod
    def binary(op: str, a: int | None, b: int | None) -> int | None:
        if op == "&&":
            return 0 if a == 0 or b == 0 else (None if a is None or b is None else 1)
        if op == "||":
            return 1 if (a is not None and a != 0) or (b is not None and b != 0) else (None if a is None or b is None else 0)
        if a is None or b is None:
            return None
        if op in ("<<", ">>") and not 0 <= b < 64:
            return None
        actions = {"==": lambda: int(a == b), "!=": lambda: int(a != b), "<": lambda: int(a < b),
                   ">": lambda: int(a > b), "<=": lambda: int(a <= b), ">=": lambda: int(a >= b),
                   "+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b,
                   "/": lambda: int(a / b), "%": lambda: a % b, "&": lambda: a & b,
                   "|": lambda: a | b, "^": lambda: a ^ b, "<<": lambda: a << b, ">>": lambda: a >> b}
        return actions[op]()


def preprocessor_guards(source: str) -> list[str]:
    """One symbolic guard per source line, including inactive branches."""
    guards, stack = [], []
    include_guard = re.search(r"^\s*#\s*ifndef\s+(\w+)\s*\n\s*#\s*define\s+\1\b", source, re.M)
    guard_name = include_guard[1] if include_guard and not include_guard[1].startswith("CONFIG_") else None
    pending = ""
    for line in source.splitlines():
        guards.append(conjunction(*(entry[1] for entry in stack)))
        pending += line.rstrip().removesuffix("\\")
        if line.rstrip().endswith("\\"):
            continue
        match = re.match(r"\s*#\s*(ifdef|ifndef|if|elif|else|endif)\b(.*)", pending)
        pending = ""
        if not match:
            continue
        directive, condition = match[1], match[2].strip()
        if directive in ("if", "ifdef", "ifndef"):
            if directive != "if":
                condition = "1" if directive == "ifndef" and condition == guard_name else f"{'!' if directive == 'ifndef' else ''}defined({condition})"
            stack.append([condition, condition])
        elif directive == "elif" and stack:
            previous = stack[-1][0]
            stack[-1] = [disjunction([previous, condition]), conjunction(f"!({previous})", condition)]
        elif directive == "else" and stack:
            stack[-1][1] = f"!({stack[-1][0]})"
        elif directive == "endif" and stack:
            stack.pop()
    return guards

"""Stream Clang's top-level declarations, retaining typed field bindings."""
from __future__ import annotations

import re
import gzip
from functools import lru_cache
from pathlib import Path
import ijson

from .rules import TYPES, CONTAINERS
from .model import digest


def walk(node):
    yield node
    for child in node.get("inner", []):
        yield from walk(child)


def value_of(node):
    kind = node.get("kind")
    if kind == "DeclRefExpr":
        return node.get("referencedDecl", {}).get("name")
    if kind in {"ImplicitValueInitExpr", "GNUNullExpr"}:
        return "0"
    if kind in {"IntegerLiteral", "ConstantExpr"} and "value" in node:
        return str(node["value"])
    children = node.get("inner", [])
    if kind == "UnaryOperator" and node.get("opcode") == "&" and len(children) == 1:
        return value_of(children[0])
    if kind in {"ImplicitCastExpr", "CStyleCastExpr", "ParenExpr"} and len(children) == 1:
        return value_of(children[0])
    if kind == "ConditionalOperator" and len(children) == 3:
        condition = value_of(children[0])
        if condition in {"0", "1"}:
            return value_of(children[2 if condition == "0" else 1])
    return None


def call_facts(body):
    """Typed indirect dispatch is evidence of a field, not of its runtime object."""
    result = []
    for node in walk(body):
        if node.get("kind") != "CallExpr" or not node.get("inner"):
            continue
        callee = node["inner"][0]
        while callee.get("kind") in {"ImplicitCastExpr", "ParenExpr"} and len(callee.get("inner", [])) == 1:
            callee = callee["inner"][0]
        location = node.get("range", {}).get("begin", {})
        location = location.get("expansionLoc", location)
        if callee.get("kind") == "DeclRefExpr" and callee.get("referencedDecl", {}).get("kind") == "FunctionDecl":
            result.append({"kind": "DIRECT", "function": callee["referencedDecl"]["name"], "line": location.get("line")})
        elif callee.get("kind") == "MemberExpr" and callee.get("inner"):
            base = callee["inner"][0]
            base_type = base.get("type", {}).get("desugaredQualType", base.get("type", {}).get("qualType", ""))
            match = re.search(r"\bstruct (\w+)", base_type)
            if match and match[1] in TYPES and callee.get("name") in TYPES[match[1]][1]:
                result.append({"kind": "TYPED_INDIRECT", "struct": match[1], "field": callee["name"],
                               "object_expression": value_of(base), "line": location.get("line")})
    return result


def summarize_ast(path: Path, root: Path, translation_unit: str,
                  directory: Path | None = None,
                  source_aliases: list[Path] | None = None) -> tuple[list, list]:
    records, facts, functions = {}, [], []
    directory = root if directory is None else directory
    main_file = (root / translation_unit).resolve()
    current_file = str(main_file)
    root = root.resolve()
    aliases = [alias.resolve() for alias in (source_aliases or [])]

    @lru_cache(maxsize=256)
    def relative_source(source: Path) -> str | None:
        resolved = source.resolve()
        if resolved.is_relative_to(root):
            return resolved.relative_to(root).as_posix()
        for alias in aliases:
            if resolved.is_relative_to(alias):
                relative = resolved.relative_to(alias)
                current = root / relative
                if current.is_file() and resolved.is_file() and digest(current) == digest(resolved):
                    return relative.as_posix()
        return None

    @lru_cache(maxsize=2)
    def source_bytes(source: Path) -> bytes | None:
        try:
            return source.read_bytes()
        except OSError:
            return None

    def name_at(source: Path, offset: int, name: str) -> bool:
        data = source_bytes(source)
        token = name.encode("utf-8")
        end = offset + len(token)
        identifier = b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_"
        return (data is not None and data[offset:end] == token
                and (offset == 0 or data[offset - 1] not in identifier)
                and (end == len(data) or data[end] not in identifier))

    with (gzip.open(path, "rb") if path.suffix == ".gz" else path.open("rb")) as stream:
        for declaration in ijson.items(stream, "inner.item"):
            loc = declaration.get("loc", {})
            loc = loc.get("expansionLoc", loc)
            if loc.get("file"):
                current_file = loc["file"]
            elif current_file != str(main_file) and isinstance(loc.get("offset"), int) and \
                    isinstance(declaration.get("name"), str):
                # Clang sometimes omits `file` after returning from a header.
                # The byte offset and identifier still identify the main TU.
                inherited = Path(current_file)
                if not inherited.is_absolute():
                    inherited = directory / inherited
                offset, name = loc["offset"], declaration["name"]
                if offset >= 0 and not name_at(inherited, offset, name) and name_at(main_file, offset, name):
                    current_file = str(main_file)
            source = Path(current_file)
            if not source.is_absolute():
                # Clang emits relative locations against its execution cwd.
                # Generated headers there must not borrow a source-tree path.
                source = directory / source
            relative = relative_source(source)
            if declaration.get("kind") == "RecordDecl" and declaration.get("name"):
                fields = [x["name"] for x in declaration.get("inner", []) if x.get("kind") == "FieldDecl" and "name" in x]
                if fields:
                    records[declaration["name"]] = fields
            if not relative:
                continue
            if declaration.get("kind") == "VarDecl":
                match = re.search(r"\bstruct (\w+)", declaration.get("type", {}).get("qualType", ""))
                if not match or match[1] not in TYPES.keys() | CONTAINERS:
                    continue
                struct = match[1]
                init = next((n for n in declaration.get("inner", []) if n.get("kind") == "InitListExpr"), None)
                if not init:
                    continue
                entries = [init]
                if "[" in declaration.get("type", {}).get("qualType", ""):
                    entries = [n for n in init.get("inner", []) if n.get("kind") == "InitListExpr"]
                for index, item in enumerate(entries):
                    name = declaration["name"] + (f"[{index}]" if len(entries) > 1 or "[" in declaration.get("type", {}).get("qualType", "") else "")
                    bindings = {}
                    for field, child in zip(records.get(struct, []), item.get("inner", [])):
                        bindings[field] = value_of(child)
                    facts.append({"path": relative, "line": loc.get("line"), "name": name,
                                  "struct": struct, "bindings": bindings})
            if declaration.get("kind") == "FunctionDecl" and declaration.get("name"):
                body = next((n for n in declaration.get("inner", []) if n.get("kind") == "CompoundStmt"), None)
                if body is None:
                    continue
                statements = body.get("inner", [])
                stub = not statements
                if len(statements) == 1 and statements[0].get("kind") == "ReturnStmt":
                    expression = statements[0].get("inner", [])
                    stub = not expression or (value_of(expression[0]) is not None and re.fullmatch(r"-?\d+", value_of(expression[0]) or "") is not None)
                    # Unary minus on an integer remains side-effect free.
                    if expression and expression[0].get("kind") == "UnaryOperator" and expression[0].get("opcode") == "-":
                        stub = all(n.get("kind") in {"UnaryOperator", "IntegerLiteral", "ParenExpr", "ImplicitCastExpr", "ConstantExpr"} for n in walk(expression[0]))
                functions.append({"path": relative, "name": declaration["name"], "line": loc.get("line"),
                                  "trivial_stub": bool(stub), "calls": call_facts(body)})
    return facts, functions

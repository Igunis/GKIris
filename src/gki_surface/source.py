"""Whole-tree, inactive-branch-preserving source inventory.

Tree-sitter supplies syntax, not C type checking. Candidate evidence is deliberately
kept distinct from compiler-confirmed facts and runtime registration.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import zlib
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from importlib.metadata import version
from pathlib import Path

from tree_sitter import Language, Parser
import tree_sitter_c

from .config import conjunction, preprocessor_guards
from .model import SCHEMA, identity
from .rules import (CONTAINERS, DRIVER_MACROS, REGISTRATION_MACROS, REGISTRATIONS,
                    ROOT_MACROS, RULE_VERSION, TYPES, USB_FUNCTION_INIT_MACROS)

IDENT = re.compile(r"\b[A-Za-z_]\w*\b")
EXTRACTOR_VERSION = "c-source-facts/3"


def cpuregs_definition(all_nodes, data, guards):
    # shortcut: require the exact local arm64 wrapper; extend only with reviewed definitions.
    expected = r'''static ssize_t _name##_show(struct kobject *kobj,
        struct kobj_attribute *attr, char *buf) {
        struct cpuinfo_arm64 *info = kobj_to_cpuinfo(kobj);
        if (info->reg_midr)
            return sprintf(buf, "0x%016llx\n", info->reg_##_field);
        else return 0;
    }
    static struct kobj_attribute cpuregs_attr_##_name = __ATTR_RO(_name)'''
    definitions = []
    for node in all_nodes:
        if node.type in {"preproc_def", "preproc_function_def"}:
            name = text(node.child_by_field_name("name"), data)
            if name == "__ATTR_RO":
                return None
            if name == "CPUREGS_ATTR_RO":
                definitions.append(node)
        elif node.type == "preproc_call" and re.fullmatch(r"#\s*undef", text(node.child_by_field_name("directive"), data)):
            if re.match(r"\s*(?:CPUREGS_ATTR_RO|__ATTR_RO)\b", text(node.child_by_field_name("argument"), data)):
                return None
    if len(definitions) != 1:
        return None
    definition = definitions[0]
    params = text(definition.child_by_field_name("parameters"), data)
    body = re.sub(r"\\\r?\n", "", text(definition.child_by_field_name("value"), data))
    tokens = r'"(?:\\.|[^"\\])*"|##|[A-Za-z_]\w*|[0-9]+|[^\s]'
    if (re.sub(r"\s+", "", params) == "(_name,_field)"
            and guards[definition.start_point.row] == "1"
            and re.findall(tokens, body) == re.findall(tokens, expected)):
        return definition
    return None


def nodes(node):
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.named_children))


def text(node, data: bytes) -> str:
    return data[node.start_byte:node.end_byte].decode("utf-8", errors="replace") if node else ""


def declarator_name(node, data: bytes) -> str:
    if not node:
        return ""
    if node.type in ("identifier", "field_identifier"):
        return text(node, data)
    child = node.child_by_field_name("declarator")
    if child:
        return declarator_name(child, data)
    for child in node.named_children:
        if child.type not in ("parameter_list", "attribute_specifier"):
            result = declarator_name(child, data)
            if result:
                return result
    return ""


def references(value: str) -> list[str]:
    without_strings = re.sub(r'"(?:\\.|[^"\\])*"', "", value)
    return sorted(set(IDENT.findall(without_strings)) - {"NULL", "true", "false", "sizeof", "struct", "const"})


def ancestor(node, kind: str):
    parent = node.parent
    while parent:
        if parent.type == kind:
            return parent
        parent = parent.parent
    return None


def node_guard(node, data: bytes, guards: list[str]) -> str:
    terms = [guards[node.start_point.row] if node.start_point.row < len(guards) else "1"]
    child, parent = node, node.parent
    while parent:
        if parent.type == "if_statement":
            condition = text(parent.child_by_field_name("condition"), data)
            consequence = parent.child_by_field_name("consequence")
            alternative = parent.child_by_field_name("alternative")
            if consequence and consequence.start_byte <= child.start_byte < consequence.end_byte:
                terms.append(condition)
            elif alternative and alternative.start_byte <= child.start_byte < alternative.end_byte:
                terms.append(f"!({condition})")
        child, parent = parent, parent.parent
    return conjunction(*terms)


def lexical_code(data: bytes) -> bytes:
    """Mask comments/literals after splicing, keeping original byte positions."""
    parts, positions, removed = [], [-1], [0]
    end = 0
    splices = list(re.finditer(rb"\\\r?\n", data))
    for splice in splices:
        parts.append(data[end:splice.start()])
        positions.append(splice.start() - removed[-1])
        removed.append(removed[-1] + len(splice[0]))
        end = splice.end()
    parts.append(data[end:])
    logical = b"".join(parts)
    masked = bytearray(data)
    tokens = rb'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|/\*.*?(?:\*/|\Z)|//[^\r\n]*'''
    for match in re.finditer(tokens, logical, re.S):
        start = match.start() + removed[bisect_right(positions, match.start()) - 1]
        stop = match.end() + removed[bisect_right(positions, match.end()) - 1]
        masked[start:stop] = re.sub(rb"[^\r\n]", b" ", data[start:stop])
    for splice in splices:
        masked[splice.start()] = 32
    return bytes(masked)


def macro_arguments(data: bytes, code: bytes, start: int):
    """Split outer arguments using masked syntax, retaining literal values."""
    args, depth, begin = [], 0, start
    tokens = rb'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|/\*.*?(?:\*/|\Z)|//[^\r\n]*'''
    for pos in range(start, len(code)):
        c = code[pos]
        if c == 40:
            depth += 1
        elif c == 41 and depth:
            depth -= 1
        elif (c == 44 or c == 41) and depth == 0:
            value = re.sub(rb"\\\r?\n", b"", data[begin:pos])
            value = re.sub(tokens, lambda m: b" " if m[0].startswith((b"/*", b"//")) else m[0], value, flags=re.S)
            args.append(value.decode("utf-8", errors="replace").strip())
            begin = pos + 1
            if c == 41:
                return args, pos + 1
        elif c == 59 and depth == 0:
            break
    return None


def initializer_entries(name, declaration, init, data, guards):
    """Keep designated array elements separate, including inactive branches."""
    if init.type != "initializer_list" or not any(n.type == "array_declarator" for n in nodes(declaration)):
        return [(name, init, None)]
    entries, next_index = [], "0"
    for child in init.named_children:
        if child.type == "comment":
            continue
        value, index = child, next_index
        if child.type == "initializer_pair":
            designators = [n for n in child.named_children if n.type.endswith("designator")]
            if len(designators) != 1 or designators[0].type != "subscript_designator":
                return [(name, init, None)]
            index = text(designators[0], data)[1:-1].strip()
            value = child.child_by_field_name("value")
        if value is None or value.type != "initializer_list":
            # Pointer arrays remain reference bridges, not struct elements.
            return [(name, init, None)]
        entries.append((f"{name}[{index}]", value, index))
        try:
            next_index = str(int(index, 0) + 1)
        except ValueError:
            next_index = f"({index}) + 1"
        if node_guard(child, data, guards) != "1":
            # A subsequent implicit index depends on whether this element exists.
            next_index = "ARRAY_POSITION_UNRESOLVED_" + str(child.start_byte)
    return entries or [(name, init, None)]


def normalize_leading_cr(data: bytes) -> bytes:
    """Keep LF row numbers and byte offsets for a stray CR after LF."""
    return re.sub(rb"(?<=\n)\r(?!\n)", b" ", data)


def normalize_do_while_macros(normalized: bytes, code: bytes, directive_lines: list[bool]) -> bytes:
    """Parse a reviewed Linux do/while macro without changing source offsets.

    for_each_vma_range expands to a while statement. In its do-loop form,
    Tree-sitter otherwise treats the rest of a file as one large ERROR. Only
    rewrite the trailing macro when the matching opening brace follows `do`.
    """
    output = bytearray(normalized)
    for match in re.finditer(rb"(?m)^[ \t]*}[ \t]*(for_each_vma_range)[ \t]*\(", code):
        line = code.count(b"\n", 0, match.start(1))
        if directive_lines[line]:
            continue
        close = code.rfind(b"}", match.start(), match.start(1))
        depth = 1
        opening = None
        for offset in range(close - 1, -1, -1):
            if code[offset] == 125:
                depth += 1
            elif code[offset] == 123:
                depth -= 1
                if depth == 0:
                    opening = offset
                    break
        if opening is None or not re.search(rb"\bdo\s*$", code[max(0, opening - 4096):opening]):
            continue
        do_line = code.count(b"\n", 0, opening)
        if directive_lines[do_line]:
            continue
        start, end = match.span(1)
        output[start:end] = b"while" + b" " * (end - start - len(b"while"))
    return bytes(output)


def ioctl_definition_fact(node, path: str, data: bytes, guards: list[str]) -> dict | None:
    if node.type in {"preproc_def", "preproc_function_def"}:
        macro_name = text(node.child_by_field_name("name"), data)
        macro_value = text(node.child_by_field_name("value"), data).strip()
        if (re.fullmatch(r"[A-Za-z_]\w*", macro_name)
                and (re.search(r"\b_IO(?:R|W|WR)?\s*\(", macro_value)
                     or (node.type == "preproc_def"
                         and re.fullmatch(r"[A-Z][A-Z0-9_]*", macro_name)
                         and re.fullmatch(r"[A-Z][A-Z0-9_]*", macro_value)))):
            return {"name": macro_name, "expression": macro_value, "path": path,
                    "line": node.start_point.row + 1,
                    "guard": node_guard(node, data, guards),
                    "origin": "preprocessor_macro" if "(" in macro_value else "preprocessor_alias"}
    elif node.type == "enumerator":
        enum_name = text(node.child_by_field_name("name"), data)
        enum_value = text(node.child_by_field_name("value"), data).strip()
        if (re.fullmatch(r"[A-Za-z_]\w*", enum_name)
                and re.search(r"\b_IO(?:R|W|WR)?\s*\(", enum_value)):
            return {"name": enum_name, "expression": enum_value, "path": path,
                    "line": node.start_point.row + 1,
                    "guard": node_guard(node, data, guards), "origin": "enum"}
    return None


def parse_ioctl_definitions(path: str, data: bytes) -> dict:
    """Extract UAPI command constants without inventorying an unrelated header."""
    data = normalize_leading_cr(data)
    parser = Parser(Language(tree_sitter_c.language()))
    guards = preprocessor_guards(data.decode("utf-8", errors="replace"))
    root = parser.parse(data).root_node
    result = {"objects": [], "functions": [], "calls": [], "roots": [], "assignments": [],
              "layouts": [], "diagnostics": [], "syscalls": [], "includes": [],
              "ioctl_cases": [], "ioctl_definitions": []}
    for node in nodes(root):
        fact = ioctl_definition_fact(node, path, data, guards)
        if fact is not None:
            result["ioctl_definitions"].append(fact)
    return result


def parse_file(path: str, data: bytes) -> dict:
    data = normalize_leading_cr(data)
    parser = Parser(Language(tree_sitter_c.language()))
    decoded = data.decode("utf-8", errors="replace")
    code = lexical_code(data)
    guards = preprocessor_guards(decoded)
    directive_lines = []
    continuing = False
    for raw in decoded.split("\n"):
        directive = continuing or raw.lstrip().startswith("#")
        directive_lines.append(directive)
        continuing = directive and raw.rstrip().endswith("\\")
    # TS-C does not accept every placement of #if inside initializers. Blank
    # only conditional directive lines, retaining byte offsets and ALL branches.
    lines = data.split(b"\n")
    continuation = False
    for number, line in enumerate(lines):
        conditional = bool(re.match(rb"\s*#\s*(?:if|ifdef|ifndef|elif|else|endif)\b", line))
        if conditional or continuation:
            continuation = line.rstrip().endswith(b"\\")
            lines[number] = bytes(c if c in (10, 13) else 32 for c in line)
    normalized = b"\n".join(lines)
    # Kernel storage qualifiers are macros, not C syntax. Preserve offsets.
    normalized = re.sub(rb"\b__(?:ro_after_init|read_mostly|initdata|initconst|exitdata|maybe_unused|always_unused|cacheline_aligned|cacheline_aligned_in_smp)\b",
                        lambda m: b" " * len(m[0]), normalized)
    normalized = normalize_do_while_macros(normalized, code, directive_lines)
    root = parser.parse(normalized).root_node
    result = {"objects": [], "functions": [], "calls": [], "roots": [], "assignments": [], "layouts": [],
              "diagnostics": [], "syscalls": [], "includes": [], "ioctl_cases": [],
              "ioctl_definitions": []}
    function_ranges = []
    modeled_macro_calls = set()
    # Filtering false evidence does not resolve the underlying TS parse errors.
    all_nodes = [n for n in nodes(root) if n.type == "ERROR" or code[n.start_byte:n.start_byte + 1] == data[n.start_byte:n.start_byte + 1]]
    cpuregs = cpuregs_definition(all_nodes, data, guards) if "CPUREGS_ATTR_RO" in decoded else None
    for node in all_nodes:
        if node.type != "function_definition":
            continue
        name = declarator_name(node.child_by_field_name("declarator"), data)
        syscall = re.search(r"\b(COMPAT_)?SYSCALL_DEFINE\d+\s*\(\s*(\w+)", text(node, data).split("{", 1)[0])
        if syscall:
            name = ("compat_sys_" if syscall[1] else "sys_") + syscall[2]
        if not name:
            continue
        body = node.child_by_field_name("body")
        content = re.sub(r"/\*.*?\*/|//[^\n]*", "", text(body, data), flags=re.S).strip()
        pure = bool(re.fullmatch(r"\{\s*(?:return\s+(?:-?\d+|-E[A-Z0-9_]+|NULL)\s*;)?\s*\}", content))
        params = []
        declaration = node.child_by_field_name("declarator")
        for part in nodes(declaration):
            if part.type == "parameter_declaration":
                params.append(declarator_name(part.child_by_field_name("declarator"), data))
        fn = {"id": identity(path, name, node.start_point.row + 1), "name": name, "path": path,
              "line": node.start_point.row + 1, "guard": node_guard(node, data, guards),
              "params": params, "static": bool(re.search(r"\bstatic\b", text(node, data).split("{", 1)[0])),
              "trivial_stub": pure, "stub_body": content if pure else None}
        fn["returns"] = [{"value": text(n.named_children[0], data), "guard": node_guard(n, data, guards)}
                         for n in nodes(body) if n.type == "return_statement" and n.named_children]
        result["functions"].append(fn)
        if syscall:
            result["roots"].append({"kind": "syscall", "function": name, "path": path,
                                    "line": node.start_point.row + 1, "guard": fn["guard"]})
        function_ranges.append((node.start_byte, node.end_byte, fn))

    # SYSCALL_DEFINE is a macro declaration, so TS may not produce a C
    # function_definition. Keep its lexical body as a source-backed root.
    for macro in re.finditer(rb"\b((?:COMPAT_)?SYSCALL_DEFINE\d+)\s*\(\s*(\w+)", code):
        line = data.count(b"\n", 0, macro.start()) + 1
        if directive_lines[line - 1]:
            continue
        open_at = data.find(b"(", macro.start())
        depth, close_at = 0, None
        for at in range(open_at, min(len(data), open_at + 4096)):
            if code[at] == 40:
                depth += 1
            elif code[at] == 41:
                depth -= 1
                if depth == 0:
                    close_at = at
                    break
        if close_at is None:
            continue
        brace = code.find(b"{", close_at + 1, close_at + 256)
        if brace < 0 or b";" in code[close_at + 1:brace]:
            continue
        depth, end = 0, None
        for at in range(brace, len(data)):
            if code[at] == 123:
                depth += 1
            elif code[at] == 125:
                depth -= 1
                if depth == 0:
                    end = at + 1
                    break
        if end is None:
            continue
        name = ("compat_sys_" if macro[1].startswith(b"COMPAT_") else "sys_") + macro[2].decode()
        if any(f["name"] == name and f["line"] == line for f in result["functions"]):
            continue
        args = data[open_at + 1:close_at].decode("utf-8", errors="replace").split(",")
        params = [args[i].strip() for i in range(2, len(args), 2)]
        fn = {"id": identity(path, name, line), "name": name, "path": path, "line": line,
              "guard": guards[line - 1], "params": params, "static": False,
              "trivial_stub": False, "stub_body": None, "returns": []}
        result["functions"].append(fn)
        result["roots"].append({"kind": "syscall", "function": name, "path": path,
                                "line": line, "guard": fn["guard"]})
        function_ranges.append((macro.start(), end, fn))

    function_ranges.sort(key=lambda item: item[0])

    function_starts = [item[0] for item in function_ranges]
    def owner(node):
        index = bisect_right(function_starts, node.start_byte) - 1
        return function_ranges[index][2] if index >= 0 and node.start_byte < function_ranges[index][1] else None

    for node in all_nodes:
        if node.type == "ERROR":
            result["diagnostics"].append({"path": path, "line": node.start_point.row + 1,
                                          "reason": "C_SYNTAX_UNRESOLVED", "excerpt": text(node, data)[:160]})
        definition = ioctl_definition_fact(node, path, data, guards)
        if definition is not None:
            result["ioctl_definitions"].append(definition)
        if node.type == "case_statement":
            fn = owner(node)
            switch = ancestor(node, "switch_statement")
            value = node.child_by_field_name("value")
            if value is None and node.named_children and not text(node, data).lstrip().startswith("default"):
                value = node.named_children[0]
            if fn and switch and value:
                condition = switch.child_by_field_name("condition")
                result["ioctl_cases"].append({
                    "expression": text(value, data).strip(),
                    "selector": text(condition, data).strip(),
                    "path": path, "line": node.start_point.row + 1,
                    "guard": node_guard(node, data, guards), "owner": fn["id"]})
        if node.type == "struct_specifier":
            name_node = node.child_by_field_name("name")
            body = node.child_by_field_name("body")
            if name_node and body:
                fields = []
                for declaration in body.named_children:
                    if declaration.type == "field_declaration":
                        fields.extend(text(f, data) for f in nodes(declaration) if f.type == "field_identifier")
                if fields:
                    result["layouts"].append({"name": text(name_node, data), "fields": fields,
                        "path": path, "line": node.start_point.row + 1})
        if node.type == "declaration":
            fn = owner(node)
            if fn:
                for item in node.named_children:
                    if item.type != "init_declarator":
                        continue
                    value = item.child_by_field_name("value")
                    if value and value.type != "initializer_list":
                        result["assignments"].append({
                            "left": declarator_name(item.child_by_field_name("declarator"), data),
                            "right": text(value, data), "path": path, "line": item.start_point.row + 1,
                            "offset": item.start_byte, "guard": node_guard(item, data, guards),
                            "owner": fn["id"], "origin": "declaration_initializer"})
            type_node = node.child_by_field_name("type")
            type_text = text(type_node, data)
            match = re.search(r"\bstruct\s+(\w+)", type_text)
            if not match:
                continue
            struct = match[1]
            for item in node.named_children:
                if item.type != "init_declarator":
                    continue
                name = declarator_name(item.child_by_field_name("declarator"), data)
                # Tree-sitter treats the Linux __net_initdata attribute between
                # a name and '=' as the declarator, leaving the actual name in
                # an ERROR sibling. Recover only this reviewed declaration form.
                if name == "__net_initdata":
                    preceding = [child for child in node.named_children
                                 if child.type == "ERROR" and child.end_byte <= item.start_byte]
                    if (len(preceding) == 1 and
                            re.fullmatch(r"[A-Za-z_]\w*", text(preceding[0], data))):
                        name = text(preceding[0], data)
                init = item.child_by_field_name("value")
                if not name or not init:
                    continue
                entries = initializer_entries(name, item.child_by_field_name("declarator"), init, data, guards)
                for entry_name, value, array_index in entries:
                    fields = []
                    positional = []
                    if value.type == "initializer_list":
                        positional = [{"value": text(child, data), "line": child.start_point.row + 1,
                            "guard": node_guard(child, data, guards)} for child in value.named_children
                            if child.type not in {"initializer_pair", "comment"}]
                    for pair in nodes(value):
                        if pair.type != "initializer_pair":
                            continue
                        designators = [text(n, data).lstrip(".") for n in pair.named_children if n.type == "field_designator"]
                        if not designators:
                            continue
                        val = pair.child_by_field_name("value") or pair.named_children[-1]
                        if val.type == "initializer_list":
                            continue
                        fields.append({"field": ".".join(designators), "value": text(val, data),
                                       "line": pair.start_point.row + 1, "guard": node_guard(pair, data, guards)})
                    if not fields and not positional and struct not in TYPES and struct not in CONTAINERS:
                        # Pointer arrays are important bridges for attribute groups.
                        if not references(text(value, data)):
                            continue
                    fn = owner(node)
                    obj = {"id": identity(path, entry_name, value.start_point.row + 1), "name": entry_name,
                           "base_name": name, "struct": struct, "path": path, "line": value.start_point.row + 1,
                           "guard": node_guard(value if array_index is not None else node, data, guards), "fields": fields,
                           "positional": positional,
                           "references": references(text(value, data)), "owner": fn["id"] if fn else None,
                           "static": bool(re.search(r"\bstatic\b", text(node, data).split("=", 1)[0])),
                           "origin": "tree_sitter"}
                    if array_index is not None:
                        obj["array_index"] = array_index
                        obj["id"] = identity(path, entry_name, value.start_point.row + 1, value.start_byte)
                    # Model only a scalar kobj_attribute's direct Linux __ATTR_RO initializer.
                    declaration = item.child_by_field_name("declarator")
                    attr_ro = re.fullmatch(r"__ATTR_RO\s*\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)", text(value, data))
                    if (struct == "kobj_attribute" and declaration.type == "identifier"
                            and value.type == "call_expression" and not value.has_error and attr_ro
                            and not directive_lines[node.start_point.row]):
                        handler = attr_ro[1] + "_show"
                        fields.append({"field": "show", "value": handler,
                                       "line": value.start_point.row + 1,
                                       "guard": node_guard(value, data, guards)})
                        obj["references"] = sorted(set(obj["references"]) | {handler})
                        obj["macro"] = "__ATTR_RO"
                        modeled_macro_calls.add(value.start_byte)
                    result["objects"].append(obj)
        elif node.type == "call_expression":
            callee = text(node.child_by_field_name("function"), data)
            args_node = node.child_by_field_name("arguments")
            args = [text(n, data) for n in args_node.named_children if n.type != "comment"] if args_node else []
            fn = owner(node)
            call = {"callee": callee, "args": args, "path": path, "line": node.start_point.row + 1,
                    "offset": node.start_byte, "guard": node_guard(node, data, guards), "owner": fn["id"] if fn else None}
            result["calls"].append(call)
            if (callee == "DECLARE_SYSCTL_BASE" and len(args) == 2
                    and all(re.fullmatch(r"[A-Za-z_]\w*", arg) for arg in args)
                    and not directive_lines[node.start_point.row]):
                # include/linux/sysctl.h expands this into a ctl_table entry
                # whose child points at the second argument.
                name = args[0] + "_base_table"
                result["objects"].append({"id": identity(path, name, call["line"]),
                    "name": name, "base_name": name, "struct": "sysctl_base",
                    "path": path, "line": call["line"], "guard": call["guard"],
                    "fields": [{"field": "child", "value": args[1], "line": call["line"],
                                "guard": call["guard"]}],
                    "references": [args[1]], "owner": None, "static": True,
                    "origin": "modeled_macro", "macro": callee})
            if (callee == "register_sysctl_base" and len(args) == 1
                    and re.fullmatch(r"[A-Za-z_]\w*", args[0])
                    and not directive_lines[node.start_point.row]
                    and any(o["name"] == args[0] + "_base_table" and o["path"] == path
                            and o.get("macro") == "DECLARE_SYSCTL_BASE" and o["line"] < call["line"]
                            for o in result["objects"])):
                result["calls"].append({**call, "callee": "__register_sysctl_base",
                                        "args": ["&" + args[0] + "_base_table"],
                                        "origin": "modeled_macro", "macro": callee})
            if (path == "init/main.c" and callee == "proc_root_init" and fn
                    and fn["name"] == "start_kernel" and not directive_lines[node.start_point.row]):
                result["roots"].append({**call, "function": "proc_root_init", "kind": "bootstrap"})
            if (callee == "CPUREGS_ATTR_RO" and cpuregs is not None and cpuregs.end_byte <= node.start_byte
                    and len(args) == 2 and all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", arg) for arg in args)
                    and node.parent.type == "expression_statement" and not node.parent.has_error
                    and not directive_lines[node.start_point.row]):
                name, handler = "cpuregs_attr_" + args[0], args[0] + "_show"
                line, guard = call["line"], call["guard"]
                result["objects"].append({"id": identity(path, name, line), "name": name, "base_name": name,
                    "struct": "kobj_attribute", "path": path, "line": line, "guard": guard,
                    "fields": [{"field": "show", "value": handler, "line": line, "guard": guard}],
                    "references": [handler], "owner": call["owner"], "static": True,
                    "origin": "modeled_macro", "macro": callee})
                modeled_macro_calls.add(node.start_byte)
            if (callee == "DEFINE_DEBUGFS_ATTRIBUTE" and len(args) == 4
                    and node.parent.type == "expression_statement" and not node.parent.has_error
                    and not directive_lines[node.start_point.row]
                    and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args[0])
                    and all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*|0", arg) for arg in args[1:3])
                    and re.fullmatch(r'"(?:[^"\\\r\n]|\\.)*"(?:\s*"(?:[^"\\\r\n]|\\.)*")*', args[3])):
                name, line, guard = args[0], call["line"], call["guard"]
                fields = [("owner", "THIS_MODULE"), ("open", name + "_open"),
                          ("release", "simple_attr_release"), ("read", "debugfs_attr_read"),
                          ("write", "debugfs_attr_write"), ("llseek", "no_llseek")]
                # shortcut: model fields only; the open wrapper/get-set call graph remains unresolved.
                result["objects"].append({"id": identity(path, name, line), "name": name, "base_name": name,
                    "struct": "file_operations", "path": path, "line": line, "guard": guard,
                    "fields": [{"field": k, "value": v, "line": line, "guard": guard} for k, v in fields],
                    "references": sorted(v for _, v in fields), "owner": call["owner"], "static": True,
                    "origin": "modeled_macro", "macro": callee})
                modeled_macro_calls.add(node.start_byte)
            if callee in {"proc_create_single", "proc_create_single_data", "single_open"}:
                show_at = 3 if callee.startswith("proc_create") else 1
                if len(args) > show_at and re.fullmatch(r"&?\w+", args[show_at]):
                    handler = args[show_at].lstrip("&")
                    modeled_name = f"__{callee}_show_{node.start_byte}"
                    modeled = {"id": identity(path, modeled_name, node.start_point.row + 1),
                        "name": modeled_name, "base_name": modeled_name, "struct": "seq_operations",
                        "path": path, "line": node.start_point.row + 1, "guard": call["guard"],
                        "fields": [{"field": "show", "value": handler, "line": node.start_point.row + 1,
                                    "guard": call["guard"]}], "references": [handler],
                        "owner": fn["id"] if fn else None, "static": True,
                        "origin": "modeled_registration"}
                    result["objects"].append(modeled)
                    call["modeled_object_id"] = modeled["id"]
            if callee in ROOT_MACROS and args and not directive_lines[node.start_point.row]:
                result["roots"].append({**call, "function": args[0], "kind": "init"})
            elif callee in DRIVER_MACROS and args and not directive_lines[node.start_point.row]:
                result["roots"].append({**call, "object": args[0], "kind": "driver"})
            elif callee.startswith(("SYSCALL_DEFINE", "COMPAT_SYSCALL_DEFINE")) and args:
                result["syscalls"].append({**call, "name": args[0], "compat": callee.startswith("COMPAT_")})
        elif node.type == "assignment_expression":
            fn = owner(node)
            result["assignments"].append({"left": text(node.child_by_field_name("left"), data),
                                           "right": text(node.child_by_field_name("right"), data),
                                           "path": path, "line": node.start_point.row + 1,
                                           "offset": node.start_byte,
                                           "guard": node_guard(node, data, guards), "owner": fn["id"] if fn else None})

    # Later initializers for the same array slot override earlier ones, including
    # conditional declarations. Preserve the old source candidate with its guard.
    later_elements = {}
    for obj in reversed(result["objects"]):
        if "array_index" not in obj:
            continue
        key = (obj["base_name"], obj["owner"], obj["array_index"])
        original_guard = obj["guard"]
        for later_guard in later_elements.get(key, []):
            obj["guard"] = conjunction(obj["guard"], f"!({later_guard})")
        later_elements.setdefault(key, []).append(original_guard)

    # Kernel declaration macros often recover as declarations/ERROR, not calls.
    # Parse their argument lists with TS when possible, and retain explicit failures.
    seen_roots = {(r.get("function", r.get("object")), r["line"]) for r in result["roots"]}
    for match in re.finditer(rb"\b(" + "|".join(sorted(ROOT_MACROS | DRIVER_MACROS)).encode() + rb")\s*\(\s*(\w+)\s*\)", code):
        line = data.count(b"\n", 0, match.start()) + 1
        macro, name = match[1].decode(), match[2].decode()
        if (name, line) not in seen_roots and not directive_lines[line - 1]:
            kind = "driver" if macro in DRIVER_MACROS else "init"
            result["roots"].append({"callee": macro, "kind": kind,
                                    "object" if kind == "driver" else "function": name,
                                    "path": path, "line": line, "guard": guards[line - 1]})
    for match in re.finditer(rb"\b(module_misc_device|builtin_misc_device|module_driver|builtin_driver)\s*\(\s*(\w+)(?:\s*,\s*(\w+))?", code):
        line = data.count(b"\n", 0, match.start()) + 1
        if directive_lines[line - 1]:
            continue
        macro, name = match[1].decode(), match[2].decode()
        api = "misc_register" if "misc_device" in macro else (match[3].decode() if match[3] else None)
        if not api:
            result["diagnostics"].append({"path": path, "line": line, "reason": "REGISTRATION_MACRO_ARGUMENT_UNRESOLVED", "macro": macro})
            continue
        if api not in REGISTRATIONS:
            # module_driver()/builtin_driver() themselves establish that the
            # first argument is the registered driver object.  A vendor bus's
            # register function name is not needed to root that object's probe.
            # Keep non-driver registration macros on the explicit API path.
            if macro in {"module_driver", "builtin_driver"}:
                result["roots"].append({"callee": macro, "kind": "driver", "object": name,
                                        "path": path, "line": line,
                                        "guard": guards[line - 1], "macro": macro,
                                        "registration_api": api,
                                        "origin": "modeled_generic_driver_macro"})
                continue
            result["diagnostics"].append({"path": path, "line": line,
                                          "reason": "UNMODELED_REGISTRATION_API",
                                          "macro": macro, "api": api})
            continue
        synthetic = f"__gki_surface_{macro}_{line}"
        fn = {"id": identity(path, synthetic, line), "name": synthetic, "path": path, "line": line,
              "guard": guards[line - 1], "params": [], "static": True, "trivial_stub": False,
              "stub_body": None, "returns": [], "origin": "modeled_macro"}
        result["functions"].append(fn)
        result["roots"].append({"kind": "init", "function": synthetic, "path": path,
                                "line": line, "guard": fn["guard"], "macro": macro})
        result["calls"].append({"callee": api, "args": [name], "path": path, "line": line,
                                "offset": match.start(), "guard": fn["guard"], "owner": fn["id"],
                                "origin": "modeled_macro"})
    # This reviewed macro registers a USB function driver at module init. Its
    # alloc_inst callback is invoked only when a function instance is requested.
    for match in re.finditer(rb"\bDECLARE_USB_FUNCTION_INIT\s*\(\s*(\w+)\s*,\s*(\w+)\s*,\s*(\w+)\s*\)", code):
        line = data.count(b"\n", 0, match.start()) + 1
        if directive_lines[line - 1]:
            continue
        result["roots"].append({"callee": "DECLARE_USB_FUNCTION_INIT", "kind": "usb_function_instance",
                                "function": match[2].decode(), "path": path, "line": line,
                                "guard": guards[line - 1], "macro": "DECLARE_USB_FUNCTION_INIT",
                                "function_name": match[1].decode(), "alloc_func": match[3].decode()})
    # Known attribute/fops declaration macros. No guess is made for unknown macros.
    macros = re.compile(rb"\b(DEVICE_ATTR|DRIVER_ATTR|BUS_ATTR|CLASS_ATTR|CONFIGFS_ATTR|DEVICE_ATTR_RO|DEVICE_ATTR_WO|DEVICE_ATTR_RW|DEFINE_SHOW_ATTRIBUTE|DEFINE_PROC_SHOW_ATTRIBUTE)\s*\(")
    for match in macros.finditer(code):
        line = data.count(b"\n", 0, match.start()) + 1
        if directive_lines[line - 1]:
            continue
        macro = match[1].decode()
        parsed = macro_arguments(data, code, match.end())
        if parsed is None or not re.compile(rb"\s*;").match(code, parsed[1]):
            continue
        args = parsed[0]
        identifier = lambda value: re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value)
        name_token = lambda value: re.fullmatch(r"[A-Za-z0-9_]+", value)
        if macro == "CONFIGFS_ATTR":
            if (len(args) != 2 or (args[0] and not identifier(args[0])) or not name_token(args[1])
                    or not identifier(args[0] + args[1] + "_show")):
                continue
        elif macro in {"DEVICE_ATTR", "DRIVER_ATTR", "BUS_ATTR", "CLASS_ATTR"}:
            # A prefixed name can paste a pp-number, e.g. dev_attr_84xx_fw_version.
            if not name_token(args[0]):
                continue
        elif not identifier(args[0]):
            continue
        fields, struct, name = [], "", ""
        if macro.startswith("DEFINE_") and len(args) == 1:
            struct = "proc_ops" if "PROC" in macro else "file_operations"
            name = args[0] + ("_proc_ops" if "PROC" in macro else "_fops")
            # The show callback is recorded as an explicit macro expansion bridge.
            struct, name = "seq_operations", args[0] + "_show_macro"
            fields = [("show", args[0] + "_show")]
            fops_name = args[0] + ("_proc_ops" if "PROC" in macro else "_fops")
            fops_struct = "proc_ops" if "PROC" in macro else "file_operations"
            read_field = "proc_read" if "PROC" in macro else "read"
            result["objects"].append({"id": identity(path, fops_name, line), "name": fops_name, "base_name": fops_name,
                "struct": fops_struct, "path": path, "line": line, "guard": guards[line - 1],
                "fields": [{"field": read_field, "value": "seq_read", "line": line, "guard": guards[line - 1]},
                           {"field": "__modeled_seq_bridge", "value": name, "line": line, "guard": guards[line - 1]}],
                "references": [name, "seq_read"], "owner": None, "static": True, "origin": "modeled_macro", "macro": macro})
        elif macro == "CONFIGFS_ATTR" and len(args) == 2:
            struct, name = "configfs_attribute", args[0] + "attr_" + args[1]
            fields = [("show", args[0] + args[1] + "_show"), ("store", args[0] + args[1] + "_store")]
        elif macro.endswith(("_RO", "_WO", "_RW")) and len(args) == 1:
            struct, name = "device_attribute", "dev_attr_" + args[0]
            fields = [(field, args[0] + "_" + field) for field in ("show", "store")
                      if (field == "show" and not macro.endswith("_WO")) or (field == "store" and not macro.endswith("_RO"))]
        elif macro in {"DEVICE_ATTR", "DRIVER_ATTR", "BUS_ATTR", "CLASS_ATTR"} and len(args) == 4 and all(args):
            prefix = macro.split("_")[0].lower()
            struct = prefix + "_attribute"
            name = ("dev" if prefix == "device" else prefix) + "_attr_" + args[0]
            fields = [("show", args[2]), ("store", args[3])]
        if struct:
            modeled_macro_calls.add(match.start())
            result["objects"].append({"id": identity(path, name, line), "name": name, "base_name": name,
                "struct": struct, "path": path, "line": line, "guard": guards[line - 1],
                "fields": [{"field": k, "value": v, "line": line, "guard": guards[line - 1]} for k, v in fields],
                "references": sorted(set(v for _, v in fields)), "owner": None, "static": True,
                "origin": "modeled_macro", "macro": macro})
    for match in re.finditer(rb"\b((?:\w+_ATTR\w*|DEFINE_\w*(?:FOPS|ATTRIBUTE)))\s*\(", code):
        if match.start() not in modeled_macro_calls:
            line = data.count(b"\n", 0, match.start()) + 1
            if not directive_lines[line - 1]:
                result["diagnostics"].append({"path": path, "line": line, "reason": "UNMODELED_INTERFACE_MACRO", "macro": match[1].decode()})
    return result


def source_scope(relative: str) -> str:
    parts = Path(relative).parts
    if parts[0] == "arch" and len(parts) > 1 and parts[1] != "arm64":
        return "OTHER_ARCHITECTURE"
    if parts[0] in {"tools", "scripts", "Documentation", "samples"}:
        return "HOST_TOOL_DOCUMENTATION_OR_SAMPLE"
    return "TARGET"


def index_tree(root: Path, progress=None, workers: int = 1, cache_path: Path | None = None,
               stats: dict | None = None) -> dict:
    root = root.resolve()
    result = {"schema": SCHEMA, "kind": "index", "rule_version": RULE_VERSION,
              "extractor_version": EXTRACTOR_VERSION,
              "source_root": str(root), "architecture": "arm64", "files": [],
              "objects": [], "functions": [], "calls": [], "roots": [], "assignments": [], "layouts": [],
              "diagnostics": [], "syscalls": [], "includes": [], "ioctl_cases": [],
              "ioctl_definitions": []}
    relevant = re.compile(r"\b(?:" + "|".join(sorted(set(TYPES) | CONTAINERS | set(REGISTRATIONS) | ROOT_MACROS | DRIVER_MACROS | REGISTRATION_MACROS | USB_FUNCTION_INIT_MACROS)) + r")\b|SYSCALL_DEFINE|(?:DEVICE|DRIVER|BUS|CLASS|CONFIGFS)_ATTR|DEFINE_(?:PROC_)?SHOW_ATTRIBUTE|\b(?:DEFINE_DEBUGFS_ATTRIBUTE|CPUREGS_ATTR_RO)\b")
    ioctl_relevant = re.compile(r"\b_IO(?:R|W|WR)?\s*\(")
    tree_hash = hashlib.sha256()
    count = 0
    include_cache = {}
    # Analysis-policy changes do not invalidate the expensive per-file syntax
    # cache. Bump EXTRACTOR_VERSION whenever the serialized source facts change.
    parser_digest = hashlib.sha256((EXTRACTOR_VERSION + "\0" +
        version("tree-sitter-c")).encode()).hexdigest()
    cache = None
    cached_since_commit = 0
    cache_hits = cache_misses = 0
    if cache_path:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache = sqlite3.connect(cache_path)
        cache.execute("CREATE TABLE IF NOT EXISTS parsed(path TEXT PRIMARY KEY, sha TEXT, parser TEXT, payload BLOB)")
    pool = None
    if workers > 1:
        try:
            pool = ProcessPoolExecutor(max_workers=workers)
            # A worker pool can be constructed even when this environment
            # denies the semaphore created by its first submission.
            pool.submit(bool, True).result()
        except (OSError, BrokenProcessPool):
            if pool is not None:
                pool.shutdown(cancel_futures=True)
            pool = None
    pending = []

    def collect(entry, future):
        nonlocal cached_since_commit
        try:
            parsed = future.result() if hasattr(future, "result") else future
            for key, values in parsed.items():
                result[key].extend(values)
            entry["status"] = "PARSED_WITH_ERRORS" if parsed["diagnostics"] else "PARSED"
            entry["objects"] = len(parsed["objects"])
            if cache:
                payload = zlib.compress(json.dumps(parsed, ensure_ascii=False, separators=(",", ":")).encode(), 3)
                cache.execute("INSERT OR REPLACE INTO parsed VALUES(?,?,?,?)",
                              (entry["path"], entry["sha256"], parser_digest, payload))
                cached_since_commit += 1
                if cached_since_commit >= 100:
                    cache.commit()
                    cached_since_commit = 0
        except Exception as error:
            entry["status"], entry["error"] = "PARSE_ERROR", f"{type(error).__name__}: {error}"
    for directory, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in {".git", ".cache", "out", "__pycache__"} and not d.startswith("bazel-"))
        for name in sorted(files):
            path = Path(directory) / name
            relative = path.relative_to(root).as_posix()
            if path.suffix not in {".c", ".h", ".S", ".s", ".rs", ".tbl"} and name not in {"Kbuild", "Makefile"} and not name.startswith("Kconfig"):
                continue
            entry = {"path": relative, "scope": source_scope(relative)}
            try:
                data = path.read_bytes()
            except OSError as error:
                result["files"].append({**entry, "status": "READ_ERROR", "error": str(error)})
                continue
            entry["sha256"] = hashlib.sha256(data).hexdigest()
            tree_hash.update(relative.encode() + b"\0" + entry["sha256"].encode())
            parse_data = normalize_leading_cr(data) if path.suffix in {".c", ".h"} else data
            decoded = parse_data.decode("utf-8", errors="replace") if path.suffix in {".c", ".h"} else ""
            lone_cr = path.suffix in {".c", ".h"} and re.search(rb"\r(?!\n)", parse_data)
            if entry["scope"] != "TARGET":
                entry["status"] = "OUT_OF_SCOPE"
            elif lone_cr:
                entry["status"], entry["error"] = "PARSE_ERROR", "ValueError: Unsupported lone CR in C source; use LF or CRLF"
            elif path.suffix in {".S", ".s", ".rs"}:
                entry["status"] = "UNSUPPORTED_LANGUAGE"
            elif path.suffix not in {".c", ".h"}:
                entry["status"] = "BUILD_OR_ABI_METADATA"
            elif relative != "init/main.c" and not relevant.search(decoded) and not ioctl_relevant.search(decoded):
                entry["status"] = "NO_MODELED_INTERFACE_PATTERN"
            else:
                try:
                    saved = cache.execute("SELECT payload FROM parsed WHERE path=? AND sha=? AND parser=?",
                        (relative, entry["sha256"], parser_digest)).fetchone() if cache else None
                    if saved:
                        cache_hits += 1
                        collect(entry, json.loads(zlib.decompress(saved[0])))
                    elif pool:
                        cache_misses += 1
                        parser_fn = parse_file if relative == "init/main.c" or relevant.search(decoded) else parse_ioctl_definitions
                        pending.append((entry, pool.submit(parser_fn, relative, parse_data)))
                        if len(pending) >= workers * 4:
                            collect(*pending.pop(0))
                    else:
                        cache_misses += 1
                        parser_fn = parse_file if relative == "init/main.c" or relevant.search(decoded) else parse_ioctl_definitions
                        collect(entry, parser_fn(relative, parse_data))
                except Exception as error:
                    entry["status"], entry["error"] = "PARSE_ERROR", f"{type(error).__name__}: {error}"
            if entry["scope"] == "TARGET" and path.suffix in {".c", ".h"} and not lone_cr:
                line_guards = preprocessor_guards(decoded)
                for line_number, line in enumerate(decoded.split("\n"), 1):
                    match = re.match(r'\s*#\s*include\s*([<"])([^>"]+)[>"]', line)
                    if match:
                        options = ([path.parent / match[2]] if match[1] == '"' else []) + [root / "include" / match[2], root / "arch/arm64/include" / match[2]]
                        target = None
                        for option in options:
                            key = str(option)
                            if key not in include_cache:
                                resolved = option.resolve()
                                include_cache[key] = resolved.relative_to(root).as_posix() if option.is_file() and resolved.is_relative_to(root) else None
                            if include_cache[key]:
                                target = include_cache[key]
                                break
                        if target:
                            result["includes"].append({"path": relative, "target": target, "guard": line_guards[line_number - 1]})
            result["files"].append(entry)
            count += 1
            if progress and count % 1000 == 0:
                progress(count, len(result["objects"]))
    for entry, future in pending:
        collect(entry, future)
    if pool:
        pool.shutdown()
    if cache:
        cache.commit()
        cache.close()
    layouts = {}
    for layout in result["layouts"]:
        if len(layout["fields"]) > len(layouts.get(layout["name"], [])):
            layouts[layout["name"]] = layout["fields"]
    for obj in result["objects"]:
        positional = obj.pop("positional", [])
        if positional and not obj["fields"]:
            names = layouts.get(obj["struct"], [])
            if len(names) >= len(positional):
                obj["fields"] = [{"field": names[i], **item} for i, item in enumerate(positional)]
            else:
                result["diagnostics"].append({"path": obj["path"], "line": obj["line"],
                    "reason": "POSITIONAL_LAYOUT_UNRESOLVED", "struct": obj["struct"], "object": obj["name"]})
    result["source_digest"] = tree_hash.hexdigest()
    result["extractor_digest"] = parser_digest
    if stats is not None:
        stats.update({"enabled": cache is not None, "hits": cache_hits,
                      "misses": cache_misses, "extractor_version": EXTRACTOR_VERSION})
    result["limitations"] = ["문법 기반 후보는 컴파일러의 타입 확인 결과가 아니다.",
        "해석하지 못한 매크로 선언과 미지원 언어에 인터페이스가 남아 있을 수 있다.",
        "지원 패턴이 없는 파일의 함수는 소스 호출 그래프에 포함되지 않는다.",
        "해석하지 못한 호출이나 경로 미발견은 등록 부재의 증거가 아니다."]
    return result

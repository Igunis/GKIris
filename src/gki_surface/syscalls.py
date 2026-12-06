"""ABI table inventory with explicit unresolved macro/alias evidence."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .config import Config, physical_lines, preprocessor_guards
from .model import identity
from .kbuild import Kbuild


def _logical_lines(source: str) -> list[tuple[int, str]]:
    """Splice before removing comments, retaining each logical line's physical start."""
    lines, starts, pending, start = [], [], "", 1
    for number, physical in enumerate(physical_lines(source), 1):
        splice = re.search(r"\\\r?\n$", physical)
        if splice:
            pending += physical[:splice.start()]
            continue
        lines.append(pending + physical.rstrip("\r\n"))
        starts.append(start)
        pending, start = "", number + 1
    if pending:
        lines.append(pending)
        starts.append(start)
    cleaned = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|/\*.*?\*/|//[^\n]*',
                     lambda m: re.sub(r"[^\n\r]", " ", m[0]) if m[0].startswith(("/*", "//")) else m[0],
                     "\n".join(lines), flags=re.S)
    return list(zip(starts, cleaned.split("\n")))


def syscall_inventory(root: Path, config: Config, index: dict, symbols: set[str] | None = None) -> list[dict]:
    compat_header = root / "arch/arm64/include/asm/unistd32.h"
    compat_table = root / "arch/arm64/tools/syscall_32.tbl"
    # Newer arm64 trees generate the compat declarations from this table.
    compat_path = (compat_table if compat_table.is_file() and
                   (not compat_header.is_file() or
                    re.search(r"#\s*include\s*<asm/unistd_32\.h>", compat_header.read_text()))
                   else compat_header)
    tables = [("native", root / "include/uapi/asm-generic/unistd.h"),
              ("compat", compat_path)]
    result = []
    kbuild = Kbuild(root)
    implementations = {}
    for fn in index.get("functions", []):
        implementations.setdefault(fn["name"], []).append(fn)
    macros = {"__BITS_PER_LONG": 64, "__KERNEL__": 1, "__aarch64__": 1}
    headers = (root / "arch/arm64/include/asm/unistd.h", root / "arch/arm64/include/uapi/asm/unistd.h")
    arch_defined, header_mentions = {}, set()
    for header in headers:
        if header.is_file():
            source = header.read_bytes().decode("utf-8")
            header_guards = preprocessor_guards(source)
            for number, line in _logical_lines(source):
                mentions = set(re.findall(r"\b__ARCH_WANT_\w+\b", line))
                header_mentions.update(mentions)
                match = re.match(r"\s*#\s*define\s+(__ARCH_WANT_\w+)\b(.*)", line)
                if match:
                    enabled = config.evaluate(header_guards[number - 1], False)
                    # defined(NAME) does not require evaluating NAME's replacement tokens.
                    if enabled is True:
                        arch_defined[match[1]] = True
                        macros.pop(match[1], None)
                        value = match[2].strip()
                        if not value or value.isdecimal():
                            macros[match[1]] = int(value) if value else 1
                    elif enabled is None and arch_defined.get(match[1]) is not True:
                        arch_defined[match[1]] = None
                    else:
                        arch_defined.setdefault(match[1], False)
                elif re.match(r"\s*#\s*undef\b", line):
                    # shortcut: no general macro environment; unsupported updates stay unknown.
                    for name in mentions:
                        arch_defined[name] = None
                        macros.pop(name, None)
    context = Config(config.values, config.complete, macros)

    def defined(match):
        name = match[1]
        # Native arm64 never defines __SYSCALL_COMPAT, even with CONFIG_COMPAT=y.
        if name == "__SYSCALL_COMPAT" or name == "__ARCH_NOMMU" and config.value("CONFIG_MMU") == "y":
            return "0"
        if name.startswith("__ARCH_WANT_"):
            value = arch_defined.get(name, False if name not in header_mentions and all(h.is_file() for h in headers) else None)
            if value is not None:
                return str(int(value))
        return match[0]

    for abi, path in tables:
        if not path.is_file():
            continue
        content_bytes = path.read_bytes()
        content = content_bytes.decode("utf-8")
        source_hash = hashlib.sha256(content_bytes).hexdigest()
        declarations = []
        numbers = {}
        if path.suffix == ".tbl":
            # NR ABI NAME [NATIVE] [COMPAT], as consumed by scripts/syscalltbl.sh.
            for line, raw in enumerate(content.splitlines(), 1):
                columns = raw.split("#", 1)[0].split()
                if len(columns) < 3 or not columns[0].isdecimal():
                    continue
                handler = (columns[4] if len(columns) >= 5 and columns[4] != "-" else
                           columns[3] if len(columns) >= 4 and columns[3] != "-" else
                           "sys_ni_syscall")
                declarations.append((line, columns[0], handler, "1"))
        else:
            guards = preprocessor_guards(content)
            for line, raw in _logical_lines(content):
                define = re.match(r"\s*#define\s+(__NR\w*)\s+(\d+)\s*(?:/\*.*)?$", raw)
                if define:
                    numbers[define[1]] = int(define[2])
                match = re.match(r"\s*(__SYSCALL|__SC_COMP|__SC_3264|__SC_COMP_3264)\s*\(([^)]+)\)", raw)
                if not match:
                    continue
                args = [a.strip() for a in match[2].split(",")]
                if len(args) < 2:
                    continue
                number, handler = args[0], args[1]
                # asm-generic selects the 64-bit implementation for native arm64.
                if abi == "native" and match[1] in {"__SC_3264", "__SC_COMP_3264"} and len(args) >= 3:
                    handler = args[2]
                declarations.append((line, number, handler, guards[line - 1]))
        for line, number, handler, guard in declarations:
            evaluated_guard = re.sub(r"defined\s*\(\s*(\w+)\s*\)", defined, guard)
            enabled = context.evaluate(evaluated_guard, False)
            if abi == "compat" and config.value("CONFIG_COMPAT") == "n":
                enabled = False
            elif abi == "compat" and config.value("CONFIG_COMPAT") is None and enabled is not False:
                enabled = None
            entry = "__arm64_" + handler
            state = "EXCLUDED_BY_CONFIG" if enabled is False else "UNIMPLEMENTED_ENTRY" if handler == "sys_ni_syscall" else "IMPLEMENTATION_UNVERIFIED"
            if symbols is not None and entry in symbols and enabled is not False:
                state = "SYMBOL_PRESENT_ALIAS_UNVERIFIED"
            result.append({"id": identity(abi, number, path.name, line), "abi": abi,
                "number": int(number) if number.isdigit() else numbers.get(number), "number_expression": number,
                "handler_expression": handler, "entry": entry, "state": state, "guard": guard,
                "source": {"path": path.relative_to(root).as_posix(), "line": line, "sha256": source_hash},
                "implementation_candidates": [{"function": f["name"], "source": {"path": f["path"], "line": f["line"]},
                    "guard": f["guard"], "guard_enabled": config.evaluate(f["guard"]),
                    "selection": kbuild.explain(f["path"], config)} for f in implementations.get(handler, [])],
                "reason": "Table declarations alone do not prove non-weak implementation or successful invocation."
                    + (" ABI/config guard unresolved; retained declaration is not proven active." if enabled is None else "")})
    return result


def attach_created_interfaces(syscalls: list[dict], interfaces: list[dict]):
    """Link a table entry to modeled creation paths; not to command semantics."""
    created = {}
    for item in interfaces:
        for path in item["registration_paths"]:
            steps = path["call_path"]
            if steps and "SYSCALL_TABLE_LINK_UNVERIFIED" in path["runtime_conditions"]:
                created.setdefault(steps[0]["function"], set()).add(item["id"])
    for syscall in syscalls:
        syscall["created_interface_candidates"] = sorted(created.get(syscall["handler_expression"], set()))

"""ABI table inventory with explicit unresolved macro/alias evidence."""
from __future__ import annotations

import re
from pathlib import Path

from .config import Config, preprocessor_guards
from .model import identity
from .kbuild import Kbuild


def syscall_inventory(root: Path, config: Config, index: dict, symbols: set[str] | None = None) -> list[dict]:
    tables = [("native", root / "include/uapi/asm-generic/unistd.h"),
              ("compat", root / "arch/arm64/include/asm/unistd32.h")]
    result = []
    kbuild = Kbuild(root)
    implementations = {}
    for fn in index.get("functions", []):
        implementations.setdefault(fn["name"], []).append(fn)
    macros = {"__BITS_PER_LONG": 64, "__KERNEL__": 1, "__aarch64__": 1}
    for header in (root / "arch/arm64/include/asm/unistd.h", root / "arch/arm64/include/uapi/asm/unistd.h"):
        if header.is_file():
            source = header.read_text(encoding="utf-8")
            header_guards = preprocessor_guards(source)
            for n, line in enumerate(source.splitlines()):
                match = re.match(r"\s*#define\s+(__ARCH_WANT_\w+|__ARCH_WANT_COMPAT_\w+)(?:\s+(\d+))?\s*$", line)
                if match and config.evaluate(header_guards[n], False) is True:
                    macros[match[1]] = int(match[2]) if match[2] else 1
    context = Config(config.values, config.complete, macros)
    for abi, path in tables:
        if not path.is_file():
            continue
        content = path.read_text(encoding="utf-8")
        guards, numbers = preprocessor_guards(content), {}
        for line, raw in enumerate(content.splitlines(), 1):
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
            guard = guards[line - 1]
            enabled = context.evaluate(guard, False)
            if abi == "compat" and config.value("CONFIG_COMPAT") == "n":
                enabled = False
            entry = "__arm64_" + handler
            state = "EXCLUDED_BY_CONFIG" if enabled is False else "UNIMPLEMENTED_ENTRY" if handler == "sys_ni_syscall" else "IMPLEMENTATION_UNVERIFIED"
            if symbols is not None and entry in symbols and enabled is not False:
                state = "SYMBOL_PRESENT_ALIAS_UNVERIFIED"
            result.append({"id": identity(abi, number, path.name, line), "abi": abi,
                "number": int(number) if number.isdigit() else numbers.get(number), "number_expression": number,
                "handler_expression": handler, "entry": entry, "state": state, "guard": guard,
                "source": {"path": path.relative_to(root).as_posix(), "line": line},
                "implementation_candidates": [{"function": f["name"], "source": {"path": f["path"], "line": f["line"]},
                    "guard": f["guard"], "guard_enabled": config.evaluate(f["guard"]),
                    "selection": kbuild.explain(f["path"], config)} for f in implementations.get(handler, [])],
                "reason": "Table declarations alone do not prove non-weak implementation or successful invocation."})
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

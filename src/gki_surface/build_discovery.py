"""Read-only discovery of common Android/OEM kernel build outputs."""
from __future__ import annotations

import hashlib
import os
import re
import shlex
from pathlib import Path

from .build import import_build
from .inventory import inventory
from .model import SCHEMA, digest, write_json


COMMAND_ASSIGNMENT = re.compile(r"(?m)^(?:saved)?cmd_[^:=\n]+\s*:=\s*(.+)$")
MODULE_BINARY = re.compile(r"\.ko(?:\.(?:gz|xz|zst))?$")
ARCHIVE = re.compile(r"(?:modules|kernel)[^/]*\.tar(?:\.(?:gz|xz|bz2|zst))?$")


def _role(path: Path) -> str | None:
    name = path.name
    fixed = {"vmlinux": "vmlinux", "System.map": "system_map",
             "Module.symvers": "module_symvers", "modules.order": "module_order",
             "modules.builtin": "module_builtin"}
    if name in fixed:
        return fixed[name]
    if name.endswith(".mod"):
        return "module_object_list"
    if MODULE_BINARY.search(name):
        return "module_binary"
    if name in {"Image", "Image.gz", "Image.lz4"}:
        return "kernel_image"
    if name.endswith((".btf", ".BTF")):
        return "btf"
    if ARCHIVE.search(name):
        return "module_archive"
    return None


def _walk(roots: list[Path]):
    for root in roots:
        for directory, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d not in {".git", "__pycache__"})
            for name in sorted(files):
                yield root, Path(directory) / name


def _source_file(arguments: list[str], source: Path, build_root: Path,
                 command_file: Path) -> Path | None:
    candidates = [token for token in arguments if token.endswith((".c", ".S", ".s"))]
    for token in reversed(candidates):
        raw = Path(token)
        options = []
        if raw.is_absolute():
            options.append(raw)
        else:
            options.extend((build_root / raw, source / raw))
            stripped = Path(*[part for part in raw.parts if part != ".."])
            options.append(source / stripped)
        for option in options:
            try:
                resolved = option.resolve()
            except OSError:
                continue
            if resolved.is_file() and resolved.is_relative_to(source):
                return resolved
    # In-tree Kbuild normally pairs drivers/foo/.bar.o.cmd with drivers/foo/bar.c.
    relative = command_file.relative_to(build_root)
    leaf = relative.name
    if leaf.startswith(".") and leaf.endswith(".o.cmd"):
        inferred = source / relative.parent / (leaf[1:-6] + ".c")
        if inferred.is_file():
            return inferred.resolve()
    return None


def commands_from_cmd(source: Path, roots: list[Path]) -> tuple[list[dict], list[dict], dict]:
    """Convert recorded Kbuild compile assignments without executing them."""
    entries, diagnostics, seen = [], [], set()
    command_files, parsed_assignments = 0, 0
    combined = hashlib.sha256()
    for build_root, path in _walk(roots):
        if not path.name.endswith(".cmd"):
            continue
        command_files += 1
        try:
            body = path.read_text(encoding="utf-8", errors="strict")
            file_hash = digest(path)
        except (OSError, UnicodeError) as error:
            diagnostics.append({"path": str(path), "reason": "CMD_READ_ERROR", "error": str(error)})
            continue
        combined.update(path.relative_to(build_root).as_posix().encode() + b"\0" + file_hash.encode() + b"\0")
        logical = re.sub(r"\\\r?\n", " ", body)
        for match in COMMAND_ASSIGNMENT.finditer(logical):
            command = match[1].strip()
            try:
                arguments = shlex.split(command, posix=True)
            except ValueError as error:
                diagnostics.append({"path": str(path), "reason": "CMD_SHELL_PARSE_ERROR", "error": str(error)})
                continue
            if "-c" not in arguments or not any(token.endswith((".c", ".S", ".s")) for token in arguments):
                continue
            parsed_assignments += 1
            source_file = _source_file(arguments, source, build_root, path)
            if source_file is None:
                diagnostics.append({"path": str(path), "reason": "CMD_SOURCE_UNRESOLVED"})
                continue
            key = (str(source_file), tuple(arguments))
            if key in seen:
                continue
            seen.add(key)
            entry = {"directory": str(build_root), "file": str(source_file), "arguments": arguments,
                     "gki_surface_cmd_file": str(path), "gki_surface_cmd_sha256": file_hash}
            if "-o" in arguments and arguments.index("-o") + 1 < len(arguments):
                entry["output"] = arguments[arguments.index("-o") + 1]
            entries.append(entry)
    entries.sort(key=lambda row: (row["file"], row["gki_surface_cmd_file"], row["arguments"]))
    return entries, diagnostics, {"cmd_files": command_files,
        "compile_assignments": parsed_assignments, "commands": len(entries),
        "cmd_set_sha256": combined.hexdigest()}


def _unique_named(roots: list[Path], name: str) -> Path | None:
    matches = sorted({path.resolve() for _, path in _walk(roots) if path.name == name})
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError(f"Multiple {name} files found; select one explicitly: " +
                         ", ".join(map(str, matches[:10])))
    return matches[0]


def auto_import(source: Path, build_dirs: list[Path], output_dir: Path, *,
                config: Path | None = None, compdb: Path | None = None,
                config_kind="final", target="oem-kernel", origin="UNKNOWN",
                capture_git=True) -> dict:
    source = source.resolve()
    roots = sorted({path.resolve() for path in build_dirs})
    if not source.is_dir() or not roots or any(not path.is_dir() for path in roots):
        raise ValueError("Source and every build directory must exist")
    output_dir = output_dir.resolve()
    if any(output_dir == root or output_dir.is_relative_to(root) for root in [source, *roots]):
        raise ValueError("Auto-import output must be outside source and build directories")
    config = config.resolve() if config else _unique_named(roots, ".config")
    if config is None or not config.is_file():
        raise ValueError("No final .config found; pass --config")

    diagnostics = []
    generated = False
    if compdb is None:
        compdb = _unique_named(roots, "compile_commands.json")
    if compdb is None:
        entries, cmd_diagnostics, cmd_summary = commands_from_cmd(source, roots)
        diagnostics.extend(cmd_diagnostics)
        if not entries:
            raise ValueError("No compile_commands.json or usable Kbuild .cmd compile entries found")
        compdb = output_dir / "compile_commands.json"
        write_json(compdb, entries)
        generated = True
    else:
        compdb, cmd_summary = compdb.resolve(), None

    selected = []
    for _, path in _walk(roots):
        role = _role(path)
        if role and not path.is_symlink():
            selected.append((role, path.resolve()))
    selected = sorted(set(selected), key=lambda row: (row[0], str(row[1])))
    build = import_build(source, config, compdb, [], target, config_kind,
                         capture_git=capture_git, artifact_roles=selected)
    build["discovery"] = {"mode": "AUTO", "build_roots": [str(path) for path in roots],
        "compile_database_source": "GENERATED_FROM_KBUILD_CMD" if generated else "DISCOVERED_FILE",
        **({"cmd": cmd_summary} if cmd_summary else {})}
    build["diagnostics"].extend(diagnostics)
    build_path, inventory_path = output_dir / "build.json", output_dir / "inventory.json"
    write_json(build_path, build)
    artifact_inventory = inventory(build, origin=origin)
    write_json(inventory_path, artifact_inventory)
    result = {"schema": SCHEMA, "kind": "build-auto-import",
        "source_root": str(source), "build_roots": [str(path) for path in roots],
        "outputs": {"build": str(build_path), "inventory": str(inventory_path),
                    "compile_database": str(compdb)},
        "summary": {"compile_commands": len(build["commands"]), "artifacts": len(selected),
                    "modules": artifact_inventory["summary"]["modules"],
                    "diagnostics": len(build["diagnostics"]) + len(artifact_inventory["diagnostics"])},
        "diagnostics": diagnostics}
    write_json(output_dir / "discovery.json", result)
    return result

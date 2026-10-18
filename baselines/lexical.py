"""A deliberately simple source-text baseline for operation field assignments."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


# An independent, type-agnostic superset of callback slots across the target
# families. The broadness is intentional: lexical false positives stay visible.
FIELDS = (
    "unlocked_ioctl", "compat_ioctl", "ioctl", "open", "read", "write",
    "read_iter", "write_iter", "poll", "mmap", "llseek", "release",
    "flush", "fsync", "fasync", "splice_read", "splice_write", "fallocate",
    "uring_cmd", "get_unmapped_area", "iterate", "iterate_shared", "getgeo",
    "set_read_only", "bind", "connect", "accept", "socketpair", "listen",
    "shutdown", "sendmsg", "recvmsg", "setsockopt", "getsockopt", "getname",
    "create", "proc_open", "proc_read", "proc_read_iter", "proc_write",
    "proc_lseek", "proc_poll", "proc_ioctl", "proc_compat_ioctl",
    "proc_mmap", "proc_release", "proc_get_unmapped_area", "start", "next",
    "stop", "show", "store", "proc_handler", "doit", "dumpit", "done",
    "pre_doit", "post_doit", "input", "unbind", "newlink", "changelink",
    "dellink", "get_size", "fill_info", "validate", "init_fs_context",
    "mount", "kill_sb", "make_item", "make_group", "drop_item", "allow_link",
    "drop_link", "get_tstamp", "get_tstamp64", "sendpage", "close",
)
FIELD_RE = re.compile(r"\.\s*(" + "|".join(FIELDS) + r")\s*=\s*([A-Za-z_]\w*)\b")
STRUCT_RE = re.compile(r"\bstruct\s+([A-Za-z_]\w*)\s+([A-Za-z_]\w*)\s*(?:\[[^]]*\])?\s*=\s*\{")


def scan_file(source_root: Path, relative: Path) -> list[dict]:
    """Collect lexical field/handler pairs; object names are only nearby guesses."""
    path = (source_root / relative).resolve()
    if not path.is_relative_to(source_root.resolve()) or not path.is_file():
        raise ValueError(f"file outside source root or missing: {relative}")
    matches = []
    structure = object_name = None
    for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        declaration = STRUCT_RE.search(line)
        if declaration:
            structure, object_name = declaration.groups()
        for match in FIELD_RE.finditer(line):
            matches.append({
                "path": relative.as_posix(),
                "line": number,
                "structure_guess": structure,
                "object_guess": object_name,
                "field": match.group(1),
                "handler": match.group(2),
                "value_kind": "NULL_SLOT" if match.group(2) == "NULL" else "IDENTIFIER_CANDIDATE",
            })
        if "};" in line:
            structure = object_name = None
    return matches


def scan(source_root: Path, files: list[Path] | None = None) -> dict:
    source_root = source_root.resolve()
    if files is None:
        files = sorted(p.relative_to(source_root) for p in source_root.rglob("*.c") if p.is_file())
    matches = []
    for relative in files:
        matches.extend(scan_file(source_root, relative))
    return {
        "schema": "lexical-baseline/2",
        "source_root": str(source_root),
        "files_scanned": len(files),
        "matches": matches,
        "limitations": [
            "No preprocessing or Kbuild/config evaluation",
            "No registration, FD creation, or actual object reachability proof",
            "Object names are lexical guesses and may be wrong",
            "Registration macros and delegated callbacks are usually missed",
            "NULL_SLOT entries are empty callback slots, not callable handlers",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--file", action="append", type=Path, help="source-relative C file; repeatable")
    parser.add_argument("--output", type=Path, help="JSON output path; default stdout")
    args = parser.parse_args()
    result = scan(args.source, args.file)
    content = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(content, encoding="utf-8")
    else:
        print(content, end="")


if __name__ == "__main__":
    main()

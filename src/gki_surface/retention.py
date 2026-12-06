"""Plan and apply narrowly scoped output cleanup without following links."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
from datetime import datetime, timezone
from pathlib import Path

from .model import SCHEMA, read_json


def _root(path: Path) -> tuple[Path, os.stat_result]:
    root = path.resolve(strict=True)
    if not root.is_dir() or root == Path(root.anchor):
        raise ValueError("Cleanup root must be an existing non-filesystem-root directory")
    info = root.stat()
    return root, info


def _target(root: Path, value: Path) -> Path:
    candidate = value if value.is_absolute() else root / value
    # Resolve ancestors, but deliberately do not follow a final symlink.
    candidate = candidate.parent.resolve(strict=True) / candidate.name
    if candidate == root or not candidate.is_relative_to(root):
        raise ValueError(f"Cleanup target must be below the cleanup root: {value}")
    candidate.lstat()
    return candidate


def _kind(mode: int) -> str:
    if stat.S_ISDIR(mode):
        return "directory"
    if stat.S_ISREG(mode):
        return "file"
    if stat.S_ISLNK(mode):
        return "symlink"
    return "special"


def _fingerprint(root: Path, target: Path, root_device: int) -> dict:
    records = []
    stack = [target]
    files = directories = symlinks = bytes_total = 0
    while stack:
        path = stack.pop()
        info = path.lstat()
        kind = _kind(info.st_mode)
        if kind != "symlink" and info.st_dev != root_device:
            raise ValueError(f"Cleanup does not cross filesystem boundaries: {path}")
        relative = path.relative_to(root).as_posix()
        records.append((relative, kind, info.st_mode, info.st_size,
                        info.st_mtime_ns, info.st_dev, info.st_ino))
        if kind == "directory":
            directories += 1
            with os.scandir(path) as entries:
                children = sorted((Path(entry.path) for entry in entries),
                                  key=lambda item: item.name, reverse=True)
            stack.extend(children)
        elif kind == "file":
            files += 1
            bytes_total += info.st_size
        elif kind == "symlink":
            symlinks += 1
        else:
            raise ValueError(f"Special files are not cleanup targets: {path}")
    records.sort()
    encoded = json.dumps(records, ensure_ascii=False, separators=(",", ":")).encode()
    return {
        "path": target.relative_to(root).as_posix(),
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "entries": len(records),
        "files": files,
        "directories": directories,
        "symlinks": symlinks,
        "bytes": bytes_total,
        "identity": {"device": records[0][5], "inode": records[0][6]},
    }


def plan_cleanup(root_path: Path, values: list[Path], *, plan_path: Path | None = None) -> dict:
    if not values:
        raise ValueError("At least one cleanup target is required")
    root, root_info = _root(root_path)
    targets = sorted({_target(root, value) for value in values})
    for number, left in enumerate(targets):
        for right in targets[number + 1:]:
            if right.is_relative_to(left):
                raise ValueError(f"Cleanup targets overlap: {left} and {right}")
    if plan_path is not None:
        destination = plan_path.resolve()
        if any(destination == target or destination.is_relative_to(target) for target in targets):
            raise ValueError("Cleanup plan must be stored outside its targets")
    rows = [_fingerprint(root, target, root_info.st_dev) for target in targets]
    return {
        "schema": SCHEMA,
        "kind": "cleanup-plan",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "root": str(root),
        "root_identity": {"device": root_info.st_dev, "inode": root_info.st_ino},
        "targets": rows,
        "summary": {
            "targets": len(rows),
            "entries": sum(row["entries"] for row in rows),
            "files": sum(row["files"] for row in rows),
            "directories": sum(row["directories"] for row in rows),
            "symlinks": sum(row["symlinks"] for row in rows),
            "bytes": sum(row["bytes"] for row in rows),
        },
    }


def apply_cleanup(plan_path: Path) -> dict:
    plan = read_json(plan_path, "cleanup-plan")
    root, root_info = _root(Path(plan["root"]))
    expected_root = plan.get("root_identity")
    if expected_root != {"device": root_info.st_dev, "inode": root_info.st_ino}:
        raise ValueError("Cleanup root changed after the plan was created")
    expected_rows = plan.get("targets")
    if not isinstance(expected_rows, list) or not expected_rows:
        raise ValueError("Cleanup plan has no targets")
    current = []
    targets = []
    seen = set()
    for expected in expected_rows:
        if not isinstance(expected, dict) or not isinstance(expected.get("path"), str):
            raise ValueError("Cleanup plan contains an invalid target")
        target = _target(root, Path(expected["path"]))
        if target in seen:
            raise ValueError(f"Cleanup plan repeats a target: {target}")
        seen.add(target)
        targets.append(target)
        current.append(_fingerprint(root, target, root_info.st_dev))
    ordered = sorted(targets)
    for number, left in enumerate(ordered):
        for right in ordered[number + 1:]:
            if right.is_relative_to(left):
                raise ValueError(f"Cleanup plan targets overlap: {left} and {right}")
    if current != expected_rows:
        raise ValueError("Cleanup target changed after the plan was created")
    plan_resolved = plan_path.resolve()
    if any(plan_resolved == target or plan_resolved.is_relative_to(target) for target in targets):
        raise ValueError("Cleanup plan must be stored outside its targets")
    for target, expected in zip(targets, expected_rows):
        info = target.lstat()
        if {"device": info.st_dev, "inode": info.st_ino} != expected["identity"]:
            raise ValueError(f"Cleanup target identity changed: {target}")
        if stat.S_ISDIR(info.st_mode):
            shutil.rmtree(target)
        else:
            target.unlink()
    return {"schema": SCHEMA, "kind": "cleanup-result", "root": str(root),
            "deleted": expected_rows, "summary": plan["summary"]}

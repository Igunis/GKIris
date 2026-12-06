"""Join independently indexed kernel trees without losing their source identity."""
from __future__ import annotations

import copy
import hashlib
import re
from pathlib import Path

from .model import SCHEMA, digest, identity


def combine_components(components: list[tuple[str, dict, dict]]) -> tuple[dict, dict]:
    if not components:
        raise ValueError("At least one component is required")
    names = [name for name, _, _ in components]
    if len(names) != len(set(names)) or any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", n) for n in names):
        raise ValueError("Component names must be distinct simple path segments")
    first_index, first_build = components[0][1:]
    lists = ("files", "objects", "functions", "calls", "roots", "assignments",
             "layouts", "diagnostics", "syscalls", "includes", "ioctl_cases",
             "ioctl_definitions")
    index = {key: copy.deepcopy(first_index[key]) if key not in lists else []
             for key in first_index}
    for key in lists:
        index.setdefault(key, [])
    build = {key: copy.deepcopy(value) for key, value in first_build.items()
             if key not in {"commands", "diagnostics", "artifacts"}}
    build.update({"commands": [], "diagnostics": [], "artifacts": []})
    index["primary_component"] = build["primary_component"] = names[0]
    index["source_roots"] = {}
    build["source_roots"] = {}
    build["component_configs"] = {}
    build["component_builds"] = {}
    source_digest = hashlib.sha256()
    for name, part, evidence in components:
        if part.get("schema") != SCHEMA or part.get("kind") != "index" or \
                evidence.get("schema") != SCHEMA or evidence.get("kind") != "build":
            raise ValueError(f"Invalid index or build for {name}")
        source = Path(part["source_root"]).resolve()
        if source != Path(evidence["source_root"]).resolve():
            raise ValueError(f"Source roots do not match for {name}")
        if part.get("rule_version") != first_index.get("rule_version") or \
                part.get("extractor_digest") != first_index.get("extractor_digest"):
            raise ValueError("Indexes were produced by different parser/rule versions")
        index["source_roots"][name] = build["source_roots"][name] = str(source)
        build["component_configs"][name] = copy.deepcopy(evidence["config"])
        build["component_builds"][name] = {
            "target": evidence.get("target"), "build_status": evidence.get("build_status"),
            "provenance": evidence.get("provenance"),
            "compile_database": evidence.get("compile_database")}
        source_digest.update(name.encode() + b"\0" + part["source_digest"].encode() + b"\0")
        id_map = {row["id"]: identity(name, row["id"])
                  for key in ("objects", "functions") for row in part[key]}
        for key in lists:
            for original in part.get(key, []):
                row = copy.deepcopy(original)
                if isinstance(row.get("path"), str):
                    row["path"] = f"{name}/{row['path']}"
                if key == "includes":
                    row["target"] = f"{name}/{row['target']}"
                for field in ("id", "owner", "modeled_object_id"):
                    if row.get(field) in id_map:
                        row[field] = id_map[row[field]]
                index[key].append(row)
        for command in evidence.get("commands", []):
            row = copy.deepcopy(command)
            row["id"] = identity(name, command["id"])
            row["file"] = f"{name}/{command['file']}"
            row["component"] = name
            build["commands"].append(row)
        build["diagnostics"].extend({**row, "component": name}
                                    for row in evidence.get("diagnostics", []))
        build["artifacts"].extend({**row, "component": name}
                                  for row in evidence.get("artifacts", []))
    index["source_digest"] = source_digest.hexdigest()
    build["build_status"] = "MULTI_COMPONENT_EVIDENCE"
    return index, build


def component_for(path: str, roots: dict[str, str]) -> tuple[str, str]:
    name, separator, relative = path.partition("/")
    relative_path = Path(relative)
    if not separator or name not in roots or not relative or relative_path.is_absolute() or \
            ".." in relative_path.parts:
        raise ValueError(f"Path has no valid source component: {path}")
    return name, relative


def verify_source_copy(index: dict, alternate_root: Path) -> dict:
    """Compare every indexed file with a second tree before reusing cached build paths."""
    if index.get("kind") != "index" or index.get("source_roots"):
        raise ValueError("Source copy verification needs one original index")
    source = Path(index["source_root"]).resolve()
    alternate = alternate_root.resolve()
    counts = {"matched": 0, "source_changed": 0, "alternate_missing": 0,
              "alternate_changed": 0, "unhashed": 0, "read_error": 0}
    examples = []
    for row in index["files"]:
        relative, expected = row["path"], row.get("sha256")
        if not expected:
            reason = "unhashed"
        else:
            try:
                original = source / relative
                copy = alternate / relative
                if not original.is_file() or digest(original) != expected:
                    reason = "source_changed"
                elif not copy.is_file():
                    reason = "alternate_missing"
                elif digest(copy) != expected:
                    reason = "alternate_changed"
                else:
                    reason = "matched"
            except OSError:
                reason = "read_error"
        counts[reason] += 1
        if reason != "matched" and len(examples) < 50:
            examples.append({"path": relative, "reason": reason})
    return {"schema": SCHEMA, "kind": "source-copy-verification",
            "source_root": str(source), "alternate_root": str(alternate),
            "source_digest": index["source_digest"], "files": len(index["files"]),
            "counts": counts, "valid": counts["matched"] == len(index["files"]),
            "examples": examples}

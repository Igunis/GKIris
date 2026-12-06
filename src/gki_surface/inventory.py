"""Inventory provided compilation units, module metadata and artifact packages.

Artifact discovery is read-only. Archives are streamed, never extracted, and
module deployment/loading or an interface's runtime availability is not inferred.
"""
from __future__ import annotations

import hashlib
import os
import re
import tarfile
from pathlib import Path, PurePosixPath

from .model import SCHEMA, digest, identity

MODULE = re.compile(r"\.ko(?:\.(?:gz|xz|zst))?$")
OBJECT = re.compile(r"\.o$")
METADATA = {"modules.order", "modules.builtin"}
METADATA_LIMIT = 16 * 1024 * 1024


def module_path(name):
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("Module path must be relative and contained")
    value = path.as_posix()
    value = re.sub(r"^lib/modules/[^/]+/", "", value)
    value = re.sub(r"^kernel/", "", value)
    return re.sub(r"\.ko\.(?:gz|xz|zst)$", ".ko", value)


def release(name):
    match = re.match(r"^lib/modules/([^/]+)/", PurePosixPath(name).as_posix())
    return match[1] if match else None


def stamp(path):
    stat = path.stat()
    return tuple(getattr(stat, k) for k in ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns"))


def inventory(build, artifact_dirs=(), *, origin="UNKNOWN"):
    if len(build.get("source_roots", {})) > 1:
        raise ValueError("Inventory requires a single component build; use its original build record")
    if origin not in {"GKI", "VENDOR", "OTHER", "UNKNOWN"}:
        raise ValueError("Invalid component origin")
    roots = sorted({Path(p).resolve() for p in artifact_dirs})
    files, artifacts, diagnostics, modules, object_orders, module_object_lists = {}, [], [], {}, [], []
    expected = {Path(row["path"]): row for row in build.get("artifacts", [])}
    for root in roots:
        if not root.is_dir():
            raise ValueError(f"Artifact directory is unavailable: {root}")
        def walk_error(error):
            diagnostics.append({"path": error.filename, "reason": "ARTIFACT_READ_ERROR", "error": str(error)})
        for directory, dirs, names in os.walk(root, followlinks=False, onerror=walk_error):
            links = [name for name in dirs if (Path(directory) / name).is_symlink()]
            dirs[:] = sorted(set(dirs) - set(links))
            for name in sorted(names + links):
                path = Path(directory) / name
                files.setdefault(path, (str(root), path.relative_to(root).as_posix()))
    for row in build.get("artifacts", []):
        path = Path(row["path"])
        files.setdefault(path, (str(path.parent), path.name))

    def module(scope, name, package=None, kernel_release=None):
        normalized = module_path(name)
        kernel_release = release(name) or kernel_release
        key = (scope, package, kernel_release, normalized)
        if key not in modules:
            modules[key] = {"id": identity("module", *key), "kind": "module",
                            "path": normalized, "artifact_scope": scope, "origin": origin,
                            "package": package, "kernel_release": kernel_release,
                            "evidence": [], "binary_artifacts": [], "build_states": [],
                            "deployment_state": "UNKNOWN", "load_state": "UNKNOWN",
                            "interface_state": "NOT_EVALUATED"}
        return modules[key]

    def consume(record, scope, relative, metadata=None, package=None):
        artifacts.append(record)
        if MODULE.search(relative):
            try:
                item = module(scope, relative, package)
            except ValueError as error:
                diagnostics.append({"reason": "INVALID_MODULE_PATH", "artifact": record["id"], "error": str(error)})
            else:
                item["binary_artifacts"].append(record["id"])
                item["build_states"].append("BINARY_PROVIDED")
        if metadata is None:
            return
        basename = PurePosixPath(relative).name
        if basename.endswith(".mod"):
            members = [line.strip() for line in metadata.splitlines() if line.strip()]
            if any(not OBJECT.search(member) or PurePosixPath(member).is_absolute()
                   for member in members):
                diagnostics.append({"reason": "INVALID_MODULE_OBJECT_LIST", "artifact": record["id"]})
                return
            module_object_lists.append({"artifact_id": record["id"],
                                        "module_path": module_path(relative[:-4] + ".ko"),
                                        "artifact_scope": scope, "package": package,
                                        "members": members, "state": "MODULE_OBJECT_LIST"})
            return
        state = "BUILTIN_MANIFEST" if basename == "modules.builtin" else "MODULE_ORDER_MANIFEST"
        for line, raw in enumerate(metadata.splitlines(), 1):
            name = raw.strip()
            if not name:
                continue
            try:
                if basename == "modules.order" and OBJECT.search(name):
                    object_path = PurePosixPath(name)
                    if object_path.is_absolute():
                        raise ValueError("Object order path must be relative")
                    # Kbuild commonly writes ../exynos/... paths relative to
                    # its output directory. Keep that spelling as evidence;
                    # do not resolve it against the artifact package or infer a .ko.
                    build_relative = ".." in object_path.parts
                    normalized = object_path.as_posix() if build_relative else module_path(name)
                    object_orders.append({"id": identity("object-order", scope, package, record["id"], line),
                                          "path": normalized, "artifact_scope": scope,
                                          "package": package, "kernel_release": release(name) or release(relative),
                                          "artifact_id": record["id"], "line": line,
                                          "state": "OBJECT_ORDER_MANIFEST",
                                          "path_resolution": "BUILD_CWD_REQUIRED" if build_relative else "NORMALIZED"})
                    continue
                if not MODULE.search(name):
                    raise ValueError("Expected a module file name")
                item = module(scope, name, package, release(relative))
            except ValueError as error:
                diagnostics.append({"reason": "INVALID_MODULE_METADATA", "artifact": record["id"],
                                    "line": line, "value": name, "error": str(error)})
                continue
            item["build_states"].append(state)
            item["evidence"].append({"artifact_id": record["id"], "line": line, "state": state})

    for path, (scope, relative) in sorted(files.items()):
        if path.is_symlink():
            artifacts.append({"id": identity("artifact", str(path)), "path": str(path),
                              "kind": "symlink", "target": os.readlink(path), "status": "NOT_FOLLOWED"})
            continue
        if not path.is_file():
            diagnostics.append({"path": str(path), "reason": "ARTIFACT_UNAVAILABLE"})
            continue
        try:
            before = stamp(path)
            record = {"id": identity("artifact", str(path)), "path": str(path), "kind": "file",
                      "size": path.stat().st_size, "sha256": digest(path), "status": "HASHED"}
            original = expected.get(path)
            record["build_snapshot_state"] = "NOT_CAPTURED"
            if original is not None:
                if original.get("role"):
                    record["artifact_role"] = original["role"]
                matched = original.get("exists") is True and all(
                    original.get(key) == record[key] for key in ("size", "sha256"))
                record["build_snapshot_state"] = "MATCHED" if matched else "MISMATCH"
                if not matched:
                    diagnostics.append({"artifact": record["id"], "reason": "BUILD_ARTIFACT_MISMATCH",
                                        "expected_sha256": original.get("sha256"), "actual_sha256": record["sha256"]})
            if (path.name in METADATA or path.name.endswith(".mod")) and before[2] > METADATA_LIMIT:
                raise ValueError("Module metadata exceeds 16 MiB")
            metadata = path.read_text(encoding="utf-8") if path.name in METADATA or path.name.endswith(".mod") else None
            consume(record, scope, relative, metadata)
            if not path.name.endswith((".tar", ".tar.gz", ".tgz", ".tar.xz", ".tar.bz2")):
                if before != stamp(path):
                    raise ValueError("Artifact changed while reading")
                continue
            with tarfile.open(path, mode="r|*") as archive:
                for member in archive:
                    if not member.isfile():
                        artifacts.append({"id": identity("archive-member", str(path), member.name, member.offset),
                                          "path": str(path), "member": member.name, "kind": "archive_nonregular",
                                          "target": member.linkname or None, "status": "NOT_READ"})
                        continue
                    stream = archive.extractfile(member)
                    if stream is None:
                        raise ValueError("Missing archive member stream")
                    h, body = hashlib.sha256(), []
                    member_basename = PurePosixPath(member.name).name
                    is_metadata = member_basename in METADATA or member_basename.endswith(".mod")
                    # Module lists are small; reject anomalous metadata rather than
                    # accumulating an unbounded archive member in memory.
                    if is_metadata and member.size > METADATA_LIMIT:
                        raise ValueError("Module metadata exceeds 16 MiB")
                    with stream:
                        for block in iter(lambda: stream.read(1024 * 1024), b""):
                            h.update(block)
                            if is_metadata:
                                body.append(block)
                    child = {"id": identity("archive-member", str(path), member.name, member.offset),
                             "path": str(path), "member": member.name, "kind": "archive_member",
                             "size": member.size, "sha256": h.hexdigest(), "status": "HASHED"}
                    consume(child, scope, member.name, b"".join(body).decode("utf-8") if is_metadata else None,
                            package=str(path))
            if before != stamp(path):
                raise ValueError("Artifact changed while reading")
        except (OSError, ValueError, UnicodeError, tarfile.TarError) as error:
            diagnostics.append({"path": str(path), "reason": "ARTIFACT_READ_ERROR", "error": str(error)})

    components = []
    for command in build.get("commands", []):
        components.append({"id": identity("translation-unit", command["id"]), "kind": "translation_unit",
                           "source": command["file"], "source_sha256": command.get("source_sha256"),
                           "command_id": command["id"], "object_output": command.get("output"),
                           "linkage": "MODULE_COMPILATION" if command["module"] else "BUILTIN_COMPILATION",
                           "build_state": "COMPILE_COMMAND_RECORDED", "origin": origin,
                           "deployment_state": "UNKNOWN", "load_state": "UNKNOWN",
                           "interface_state": "NOT_EVALUATED"})
    for item in modules.values():
        item["build_states"] = sorted(set(item["build_states"]))
        if "BUILTIN_MANIFEST" in item["build_states"] and "MODULE_ORDER_MANIFEST" in item["build_states"]:
            item["consistency"] = "CONFLICTING_MODULE_METADATA"
            diagnostics.append({"component_id": item["id"], "reason": "CONFLICTING_MODULE_METADATA"})
        else:
            item["consistency"] = "NO_CONFLICT_OBSERVED"
    components.extend(modules.values())
    return {"schema": SCHEMA, "kind": "inventory", "source_root": build["source_root"],
            "config_sha256": build["config"]["sha256"], "target": build["target"],
            "provenance": build.get("provenance", {}), "origin": {"value": origin, "basis": "CALLER_DECLARED"},
            "artifact_roots": [str(p) for p in roots], "artifacts": artifacts, "components": components,
            "object_order_entries": object_orders, "module_object_lists": module_object_lists,
            "diagnostics": diagnostics, "compile_database_diagnostics": build.get("diagnostics", []),
            "summary": {"translation_units": len(build.get("commands", [])), "modules": len(modules),
                        "object_order_entries": len(object_orders),
                        "module_object_lists": len(module_object_lists),
                        "artifacts": len(artifacts), "diagnostics": len(diagnostics),
                        "valid": not diagnostics,
                        "artifact_read_complete": not any(d["reason"] in {"ARTIFACT_UNAVAILABLE", "ARTIFACT_READ_ERROR"} for d in diagnostics),
                        "captured_build_artifacts": len(expected),
                        "build_snapshot_matches": None if not expected else not any(d["reason"] in {"BUILD_ARTIFACT_MISMATCH", "ARTIFACT_UNAVAILABLE", "ARTIFACT_READ_ERROR"} for d in diagnostics)},
            "limitations": ["Only supplied artifact files/directories are inventoried; missing vendor artifacts are not inferred.",
                            "A recorded compilation command is not proof of per-symbol final linkage.",
                            "Module metadata, binary presence, deployment and loading are independent evidence.",
                            "Translation units are not equated with drivers or linked to modules by basename.",
                            "Archive packages and kernel releases remain separate; symlinks and nonregular members are listed, not followed.",
                            "Interface connections are supplied by the separate source/AST analysis."]}

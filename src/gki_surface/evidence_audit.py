"""Recheck persisted source, build and binary evidence against current files."""
from __future__ import annotations

import copy
from collections import defaultdict
from pathlib import Path

import ijson

from .model import SCHEMA, digest, read_json, supports_schema


def _reference(record: dict | None) -> dict:
    if not isinstance(record, dict) or not isinstance(record.get("path"), str) or \
            not isinstance(record.get("sha256"), str):
        return {"state": "MISSING"}
    path = Path(record["path"])
    if not path.is_file():
        return {"state": "FAILED", "reason": "FILE_MISSING", "path": str(path)}
    actual = digest(path)
    return {"state": "VERIFIED" if actual == record["sha256"] else "FAILED",
            "reason": None if actual == record["sha256"] else "HASH_MISMATCH",
            "path": str(path.resolve()), "expected_sha256": record["sha256"],
            "actual_sha256": actual}


def _source_path(source: dict, default_root: Path, roots: dict[str, Path]) -> Path:
    if roots:
        component = source.get("component")
        relative = source.get("relative_path")
        if component not in roots or not isinstance(relative, str):
            path = source.get("path", "")
            component, separator, relative = path.partition("/")
            if not separator or component not in roots:
                raise ValueError(f"Analysis source has no valid component: {path}")
        root = roots[component]
    else:
        root, relative = default_root, source.get("path")
    if not isinstance(relative, str):
        raise ValueError("Analysis source path is missing")
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"Analysis source escapes its root: {relative}")
    return path


def _analysis_sources(path: Path) -> dict:
    metadata = {}
    with path.open("rb") as stream:
        for prefix, event, value in ijson.parse(stream):
            if prefix in {"schema", "kind", "source_root"} and event == "string":
                metadata[prefix] = value
            if len(metadata) == 3:
                break
    if not supports_schema(metadata.get("schema")) or metadata.get("kind") != "analysis" or \
            not isinstance(metadata.get("source_root"), str):
        raise ValueError("Analysis metadata is incomplete or invalid")
    default_root = Path(metadata["source_root"]).resolve()
    with path.open("rb") as stream:
        roots = {name: Path(value).resolve()
                 for name, value in ijson.kvitems(stream, "source_roots")}
    expected = {}
    conflicts = set()
    for collection in ("interfaces", "syscalls"):
        with path.open("rb") as stream:
            for row in ijson.items(stream, collection + ".item"):
                source = row.get("source")
                if not isinstance(source, dict) or not isinstance(source.get("sha256"), str):
                    continue
                source_path = _source_path(source, default_root, roots)
                previous = expected.setdefault(source_path, source["sha256"])
                if previous != source["sha256"]:
                    conflicts.add(source_path)
    counts = defaultdict(int)
    examples = []
    for source_path, wanted in expected.items():
        if source_path in conflicts:
            state = "CONFLICTING_RECORDED_HASH"
        elif not source_path.is_file():
            state = "MISSING"
        else:
            state = "MATCHED" if digest(source_path) == wanted else "CHANGED"
        counts[state] += 1
        if state != "MATCHED" and len(examples) < 20:
            examples.append({"path": str(source_path), "reason": state})
    valid = bool(expected) and counts.get("MATCHED", 0) == len(expected)
    return {"state": "VERIFIED" if valid else "FAILED", "checked_files": len(expected),
            "counts": dict(counts), "examples": examples}


def _build_inputs(path: Path) -> dict:
    build = read_json(path, "build")
    checks = []
    for role in ("config", "compile_database"):
        record = build.get(role)
        if record:
            checks.append({"role": role, **_reference(record)})
    root = Path(build["source_root"]).resolve()
    source_roots = {name: Path(value).resolve()
                    for name, value in build.get("source_roots", {}).items()}
    for number, command in enumerate(build.get("commands", [])):
        component = command.get("component")
        command_root = source_roots.get(component, root)
        source = (command_root / command["file"]).resolve()
        checks.append({"role": "compile_source", "index": number,
                       **_reference({"path": str(source),
                                     "sha256": command["source_sha256"]})})
    for number, artifact in enumerate(build.get("artifacts", [])):
        if artifact.get("exists") and artifact.get("sha256"):
            checks.append({"role": "artifact", "index": number,
                           **_reference(artifact)})
    failed = [row for row in checks if row["state"] != "VERIFIED"]
    return {"state": "VERIFIED" if checks and not failed else "FAILED",
            "checks": len(checks), "failed": len(failed), "examples": failed[:20],
            "compile_commands": len(build.get("commands", [])),
            "artifacts": len(build.get("artifacts", [])),
            "build_status": build.get("build_status")}


def _inventory_artifacts(path: Path) -> dict:
    inventory = read_json(path, "inventory")
    checked = failed = 0
    examples = []
    artifacts = inventory.get("artifacts", [])
    physical = {artifact.get("path") for artifact in artifacts
                if artifact.get("kind") == "file" and artifact.get("status") == "HASHED"}
    orphan_members = [artifact for artifact in artifacts
                      if artifact.get("kind") == "archive_member" and
                      artifact.get("status") == "HASHED" and artifact.get("path") not in physical]
    verified_physical = set()
    for artifact in artifacts:
        # One verified hash of the archive file covers all recorded member
        # bytes.  Treating a member hash as the archive's hash is incorrect.
        if artifact.get("kind") != "file" or artifact.get("status") != "HASHED":
            continue
        checked += 1
        result = _reference(artifact)
        if result["state"] == "VERIFIED":
            verified_physical.add(artifact.get("path"))
        else:
            failed += 1
            if len(examples) < 20:
                examples.append(result)
    failed += len(orphan_members)
    if orphan_members and len(examples) < 20:
        examples.extend({"state": "FAILED", "reason": "ARCHIVE_PARENT_NOT_HASHED",
                         "path": row.get("path"), "member": row.get("member")}
                        for row in orphan_members[:20 - len(examples)])
    covered_members = sum(artifact.get("kind") == "archive_member" and
                          artifact.get("status") == "HASHED" and
                          artifact.get("path") in verified_physical
                          for artifact in artifacts)
    return {"state": "VERIFIED" if checked and not failed else "FAILED",
            "checked": checked, "failed": failed, "examples": examples,
            "archive_members_covered_by_parent_hash": covered_members,
            "recorded_valid": inventory.get("summary", {}).get("valid")}


def _relocation_only(left: dict, right: dict) -> bool:
    old = left.get("source_root")
    new = right.get("source_root")
    if not isinstance(old, str) or not isinstance(new, str) or \
            Path(old).resolve() != Path(new).resolve():
        return False
    left, right = copy.deepcopy(left), copy.deepcopy(right)
    left["source_root"] = right["source_root"]
    return left == right


def _linkage(path: Path) -> dict:
    from .linkage import link_inventory
    recorded = read_json(path, "linkage")
    inputs = recorded.get("inputs", {})
    for name in ("build", "inventory", "analysis"):
        check = _reference(inputs.get(name))
        if check["state"] != "VERIFIED":
            return {"state": "FAILED", "reason": f"{name.upper()}_{check.get('reason', 'MISSING')}"}
    attestation = inputs.get("build_evidence")
    recomputed = link_inventory(Path(inputs["build"]["path"]),
                                Path(inputs["inventory"]["path"]),
                                Path(inputs["analysis"]["path"]),
                                Path(attestation["path"]) if attestation else None)
    if recorded == recomputed:
        state = "VERIFIED"
    elif _relocation_only(recorded, recomputed):
        state = "VERIFIED_RELOCATED"
    else:
        state = "FAILED"
    return {"state": state, "reason": None if state != "FAILED" else "RECOMPUTATION_MISMATCH",
            "summary": recomputed.get("summary", {})}


def _syscall_link(path: Path) -> dict:
    from .syscall_link import verify_syscall_link
    recorded = read_json(path, "syscall-link")
    inputs = recorded.get("inputs", {})
    for name in ("build", "analysis", "vmlinux", "system_map"):
        if name in inputs and inputs[name] is not None:
            check = _reference(inputs[name])
            if check["state"] != "VERIFIED":
                return {"state": "FAILED", "reason": f"{name.upper()}_{check.get('reason', 'MISSING')}"}
    preprocessor = inputs.get("preprocessor") or {}
    native, compat = preprocessor.get("native") or {}, preprocessor.get("compat") or {}
    for abi, row in (("native", native), ("compat", compat)):
        for role in ("record", "stdout"):
            check = _reference({"path": row.get(role),
                                "sha256": row.get(role + "_sha256")})
            if check["state"] != "VERIFIED":
                return {"state": "FAILED", "reason": f"{abi.upper()}_{role.upper()}_{check.get('reason', 'MISSING')}"}
    if not isinstance(inputs.get("build"), dict) or not native or not compat:
        return {"state": "FAILED", "reason": "INPUTS_MISSING"}
    recomputed = verify_syscall_link(
        Path(inputs["build"]["path"]), Path(native["record"]), Path(compat["record"]),
        Path(inputs["analysis"]["path"]) if inputs.get("analysis") else None)
    return {"state": "VERIFIED" if recorded == recomputed else "FAILED",
            "reason": None if recorded == recomputed else "RECOMPUTATION_MISMATCH",
            "summary": recomputed.get("summary", {})}


def audit_evidence(analysis_path: Path, *, build_path: Path | None = None,
                   inventory_path: Path | None = None, linkage_path: Path | None = None,
                   syscall_link_path: Path | None = None) -> dict:
    paths = {"analysis": analysis_path, "build": build_path, "inventory": inventory_path,
             "linkage": linkage_path, "syscall_link": syscall_link_path}
    documents = {name: ({"path": str(path.resolve()), "sha256": digest(path)} if path else None)
                 for name, path in paths.items()}
    axes = {
        "source": _analysis_sources(analysis_path),
        "build": _build_inputs(build_path) if build_path else {"state": "MISSING"},
        "inventory": (_inventory_artifacts(inventory_path)
                      if inventory_path else {"state": "MISSING"}),
        "linkage": _linkage(linkage_path) if linkage_path else {"state": "MISSING"},
        "syscall_link": (_syscall_link(syscall_link_path)
                         if syscall_link_path else {"state": "MISSING"}),
    }
    states = [axis["state"] for axis in axes.values()]
    status = ("FAILED" if "FAILED" in states else
              "COMPLETE" if all(state.startswith("VERIFIED") for state in states) else "PARTIAL")
    return {"schema": SCHEMA, "kind": "evidence-audit", "status": status,
            "inputs": documents, "axes": axes,
            "summary": {state: states.count(state) for state in sorted(set(states))}}

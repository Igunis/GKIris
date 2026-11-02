"""Project analyzer interfaces onto explicit manual-case locators, streaming large JSON."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import ijson

from evaluation.validate_cases import validate


CREATION_APIS = {"anon_inode_getfd", "anon_inode_getfile", "anon_inode_getfd_secure",
                 "anon_inode_getfile_secure", "alloc_file_pseudo", "alloc_file_clone"}
METADATA = {"schema", "kind", "source_root", "source_digest", "config_sha256", "build_status"}


def read_metadata(path: Path) -> dict:
    result = {}
    with path.open("rb") as stream:
        for prefix, event, value in ijson.parse(stream):
            if prefix in METADATA and event == "string":
                result[prefix] = value
                if result.keys() >= METADATA:
                    break
    if result.get("schema") != "gki-surface/1" or result.get("kind") != "analysis":
        raise ValueError("expected a gki-surface/1 analysis document")
    if result.keys() < METADATA:
        raise ValueError(f"analysis metadata is incomplete: {sorted(METADATA - result.keys())}")
    return result


def matches(interface: dict, locator: dict) -> bool:
    return (interface.get("source", {}).get("path") == locator["path"]
            and interface.get("operation") == locator["operation"]
            and interface.get("handler") == locator["handler"]
            and ("object" not in locator or interface.get("object") == locator["object"]))


def matches_syscall(syscall: dict, locator: dict) -> bool:
    return (syscall.get("source", {}).get("path") == locator["path"]
            and syscall.get("abi") == locator["abi"]
            and syscall.get("number") == locator["number"]
            and syscall.get("handler_expression") == locator["handler_expression"])


def project_one(case_id: str, items: list[dict], expected_source_hash: str | None = None) -> dict:
    record = {"id": case_id, "match_count": len(items)}
    if not items:
        return {**record, "source_presence": "NOT_FOUND", "handler_link": "UNKNOWN",
                "build_status": "UNKNOWN", "source_path_status": "UNKNOWN",
                "reason": "NO_MATCHING_ANALYZER_CANDIDATE_NOT_PROOF_OF_ABSENCE"}
    if len(items) > 1:
        return {**record, "source_presence": "UNKNOWN", "handler_link": "UNKNOWN",
                "build_status": "UNKNOWN", "source_path_status": "UNKNOWN",
                "reason": "AMBIGUOUS_ANALYSIS_LOCATOR"}
    item = items[0]
    if expected_source_hash is not None and item.get("source", {}).get("sha256") != expected_source_hash:
        return {**record, "source_presence": "UNKNOWN", "handler_link": "UNKNOWN",
                "build_status": "UNKNOWN", "source_path_status": "UNKNOWN",
                "analysis_id": item.get("id"), "reason": "ANALYSIS_SOURCE_HASH_MISMATCH"}
    if "handler_expression" in item:
        return {**record, "source_presence": "PRESENT",
                "handler_link": "TABLE_ENTRY_EVIDENCED", "build_status": "UNKNOWN",
                "source_path_status": "SYSCALL_ENTRY_FOUND", "analysis_id": item.get("id"),
                "raw_syscall_state": item.get("state", "UNKNOWN")}
    binding = item.get("binding_state", "UNKNOWN")
    registration = item.get("registration_state", "UNKNOWN")
    if binding == "SOURCE_SNAPSHOT_MISMATCH":
        return {**record, "source_presence": "UNKNOWN", "handler_link": "UNKNOWN",
                "build_status": "UNKNOWN", "source_path_status": "UNKNOWN",
                "analysis_id": item.get("id"), "raw_binding_state": binding,
                "raw_registration_state": registration, "reason": "SOURCE_SNAPSHOT_MISMATCH"}
    if binding in {"NULL", "CLANG_NULL"}:
        link = "NO_HANDLER"
    elif binding in {"SOURCE_CANDIDATE", "CLANG_CONFIRMED", "EXCLUDED_BY_CONFIG"}:
        link = "SOURCE_EVIDENCED"
    else:
        link = "UNKNOWN"
    if registration in {"PATH_FOUND", "CONDITIONAL"}:
        apis = {path.get("api") for path in item.get("registration_paths", [])
                if path.get("root_resolved") and path.get("state") in {"PATH_FOUND", "CONDITIONAL"}}
        path_status = "CREATION_PATH_FOUND" if apis & CREATION_APIS else "REGISTRATION_PATH_FOUND"
    elif registration == "INTERFACE_EXCLUDED":
        path_status = "INTERFACE_EXCLUDED"
    elif registration == "KNOWN_PATHS_BLOCKED":
        path_status = "KNOWN_PATHS_BLOCKED"
    else:
        path_status = "UNKNOWN"
    return {**record, "source_presence": "PRESENT", "handler_link": link,
            "build_status": "UNKNOWN", "raw_build_state": item.get("build", {}).get("state", "UNKNOWN"),
            "source_path_status": path_status,
            "analysis_id": item.get("id"), "raw_binding_state": binding,
            "raw_registration_state": registration}


def project(analysis_path: Path, cases: list[dict], expected_source_root: Path | None = None,
            expected_source_hashes: dict[str, str] | None = None) -> dict:
    metadata = read_metadata(analysis_path)
    if expected_source_root is not None and Path(metadata["source_root"]).resolve() != expected_source_root.resolve():
        raise ValueError("analysis and reviewed source roots differ")
    locators = {case["id"]: case["analysis_locator"] for case in cases}
    if expected_source_hashes is not None:
        missing = {locator["path"] for locator in locators.values()} - expected_source_hashes.keys()
        if missing:
            raise ValueError(f"review snapshot lacks locator source hashes: {sorted(missing)}")
    lookup: dict[tuple[str, str, str], list[tuple[str, dict]]] = {}
    syscall_lookup: dict[tuple[str, str, int, str], list[tuple[str, dict]]] = {}
    for case_id, locator in locators.items():
        if locator.get("kind") == "syscall":
            key = (locator["path"], locator["abi"], locator["number"],
                   locator["handler_expression"])
            syscall_lookup.setdefault(key, []).append((case_id, locator))
        else:
            key = (locator["path"], locator["operation"], locator["handler"])
            lookup.setdefault(key, []).append((case_id, locator))
    found: dict[str, list[dict]] = {case_id: [] for case_id in locators}
    with analysis_path.open("rb") as stream:
        for interface in ijson.items(stream, "interfaces.item"):
            key = (interface.get("source", {}).get("path"), interface.get("operation"),
                   interface.get("handler"))
            for case_id, locator in lookup.get(key, []):
                if matches(interface, locator) and len(found[case_id]) < 2:
                    found[case_id].append(interface)
    if syscall_lookup:
        with analysis_path.open("rb") as stream:
            for syscall in ijson.items(stream, "syscalls.item"):
                key = (syscall.get("source", {}).get("path"), syscall.get("abi"),
                       syscall.get("number"), syscall.get("handler_expression"))
                for case_id, locator in syscall_lookup.get(key, []):
                    if matches_syscall(syscall, locator) and len(found[case_id]) < 2:
                        found[case_id].append(syscall)
    # The current importer calls existing artifact files ARTIFACTS_PROVIDED. It
    # does not establish that they, the .config, and compdb are one build.
    predictions = [project_one(case_id, found[case_id],
                               expected_source_hashes[locator["path"]] if expected_source_hashes is not None else None)
                   for case_id, locator in locators.items()]
    return {"schema": "evaluation-predictions/1", "analysis_path": str(analysis_path.resolve()),
            "analysis_metadata": metadata, "predictions": predictions,
            "limitations": ["Exact locator matching only; unmatched is not source-absence proof",
                            "Registration predictions are source-path evidence, never runtime success",
                            "Build states are withheld pending a separate same-build attestation",
                            "Source hashes are checked against the review snapshot when provided"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--analysis", required=True, type=Path)
    parser.add_argument("--cases", required=True, type=Path)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--snapshot", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    validate(args.source, args.snapshot, args.cases)
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
    result = project(args.analysis, cases, args.source, snapshot["sha256"])
    content = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(content, encoding="utf-8")
    else:
        print(content, end="")


if __name__ == "__main__":
    main()

"""Project analyzer interfaces onto explicit manual-case locators, streaming large JSON."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import ijson

from evaluation.validate_cases import validate


CREATION_APIS = {"anon_inode_getfd", "anon_inode_getfile", "anon_inode_getfile_fmode",
                 "anon_inode_create_getfd", "anon_inode_create_getfile", "anon_inode_getfd_secure",
                 "anon_inode_getfile_secure", "alloc_file_pseudo", "alloc_file_clone",
                 "init_special_inode"}
METADATA = {"schema", "kind", "source_root", "source_digest", "config_sha256", "build_status"}


def read_metadata(path: Path) -> dict:
    result = {}
    with path.open("rb") as stream:
        for prefix, event, value in ijson.parse(stream):
            if prefix in METADATA and event == "string":
                result[prefix] = value
                if result.keys() >= METADATA:
                    break
    if result.get("schema") not in {"gki-surface/1", "gki-surface/2"} or result.get("kind") != "analysis":
        raise ValueError("expected a supported gki-surface analysis document")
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
                if (path.get("root_resolved") or path.get("source_entry_resolved"))
                and path.get("state") in {"PATH_FOUND", "CONDITIONAL"}}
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


def _sha256(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def attach_build_predictions(predictions: list[dict], cases: list[dict],
                             analysis_path: Path, metadata: dict,
                             linkage_path: Path | None,
                             syscall_link_path: Path | None) -> None:
    by_case = {case["id"]: case for case in cases}
    analysis_sha = _sha256(analysis_path)
    if linkage_path is not None:
        linkage = json.loads(linkage_path.read_text(encoding="utf-8"))
        inputs = linkage.get("inputs", {})
        attestation = inputs.get("build_evidence", {})
        attestation_path = attestation.get("path")
        build_ref = inputs.get("build", {})
        if (linkage.get("kind") != "linkage" or linkage.get("source_root") != metadata["source_root"]
                or linkage.get("source_digest") != metadata["source_digest"]
                or linkage.get("config_sha256") != metadata["config_sha256"]
                or inputs.get("analysis", {}).get("sha256") != analysis_sha
                or not isinstance(build_ref.get("path"), str)
                or _sha256(Path(build_ref["path"])) != build_ref.get("sha256")
                or attestation.get("state") != "BUILD_INVOCATION_AND_INPUT_HASHES_MATCHED"
                or not isinstance(attestation_path, str)
                or _sha256(Path(attestation_path)) != attestation.get("sha256")):
            raise ValueError("Linkage is not attested for this analysis and build")
        by_interface: dict[str, list[dict]] = {}
        for row in linkage["interface_links"]:
            by_interface.setdefault(row["interface_id"], []).append(row)
        for prediction in predictions:
            locator = by_case[prediction["id"]]["analysis_locator"]
            if (locator.get("kind") == "syscall" or prediction.get("match_count") != 1
                    or prediction.get("source_presence") != "PRESENT"):
                continue
            rows = by_interface.get(prediction.get("analysis_id"), ())
            if len(rows) != 1:
                continue
            row = rows[0]
            if (row.get("source") == locator["path"] and row.get("operation") == locator["operation"]
                    and row.get("handler") == locator["handler"]
                    and ("object" not in locator or row.get("object") == locator["object"])
                    and row.get("membership_state") == "BUILTIN_COMPILE_CONTEXT"
                    and row.get("build_status") == "BUILTIN_LINKED"
                    and row.get("builtin_handler_symbol", {}).get("state") == "SYSTEM_MAP_SYMBOL_FOUND"):
                prediction["build_status"] = "BUILTIN_LINKED"
                prediction["build_evidence"] = {"linkage_path": str(linkage_path.resolve()),
                    "linkage_sha256": _sha256(linkage_path),
                    "handler_symbol": row["builtin_handler_symbol"]["symbol"]}
    if syscall_link_path is not None:
        linked = json.loads(syscall_link_path.read_text(encoding="utf-8"))
        linked_inputs = linked.get("inputs", {})
        required_refs = ("build", "vmlinux", "system_map")
        refs_current = all(isinstance(linked_inputs.get(key, {}).get("path"), str)
                           and _sha256(Path(linked_inputs[key]["path"])) ==
                           linked_inputs[key].get("sha256") for key in required_refs)
        if (linked.get("kind") != "syscall-link" or linked.get("source_root") != metadata["source_root"]
                or linked.get("config_sha256") != metadata["config_sha256"]
                or linked_inputs.get("analysis", {}).get("sha256") != analysis_sha
                or not refs_current
                or (linkage_path is not None and linked_inputs.get("build", {}).get("sha256") !=
                    linkage.get("inputs", {}).get("build", {}).get("sha256"))):
            raise ValueError("Syscall linkage differs from this analysis and build")
        by_declaration: dict[str, list[dict]] = {}
        for slot in linked["slots"]:
            for declaration in slot.get("analysis_number_declarations", []):
                by_declaration.setdefault(declaration["id"], []).append((slot, declaration))
        for prediction in predictions:
            locator = by_case[prediction["id"]]["analysis_locator"]
            if (locator.get("kind") != "syscall" or prediction.get("match_count") != 1
                    or prediction.get("source_presence") != "PRESENT"):
                continue
            rows = by_declaration.get(prediction.get("analysis_id"), ())
            if len(rows) != 1:
                continue
            slot, declaration = rows[0]
            if (slot.get("abi") == locator["abi"] and slot.get("number") == locator["number"]
                    and slot.get("state") == "ELF_TABLE_TARGET_CONFIRMED"
                    and declaration.get("entry_matches_target") is True):
                prediction["build_status"] = "BUILTIN_LINKED"
                prediction["build_evidence"] = {"syscall_link_path": str(syscall_link_path.resolve()),
                    "syscall_link_sha256": _sha256(syscall_link_path),
                    "target_symbol": slot["target_symbol"], "target_address": slot["target_address"]}


def project(analysis_path: Path, cases: list[dict], expected_source_root: Path | None = None,
            expected_source_hashes: dict[str, str] | None = None,
            linkage_path: Path | None = None, syscall_link_path: Path | None = None) -> dict:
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
    if linkage_path is not None or syscall_link_path is not None:
        attach_build_predictions(predictions, cases, analysis_path, metadata,
                                 linkage_path, syscall_link_path)
    return {"schema": "evaluation-predictions/1", "analysis_path": str(analysis_path.resolve()),
            "analysis_metadata": metadata, "predictions": predictions,
            "limitations": ["Exact locator matching only; unmatched is not source-absence proof",
                            "Registration predictions are source-path evidence, never runtime success",
                            "Build states require a matching attested inventory linkage or verified syscall ELF slot",
                            "Source hashes are checked against the review snapshot when provided"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--analysis", required=True, type=Path)
    parser.add_argument("--cases", required=True, type=Path)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--snapshot", required=True, type=Path)
    parser.add_argument("--linkage", type=Path)
    parser.add_argument("--syscall-link", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    validate(args.source, args.snapshot, args.cases)
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
    result = project(args.analysis, cases, args.source, snapshot["sha256"],
                     args.linkage, args.syscall_link)
    content = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(content, encoding="utf-8")
    else:
        print(content, end="")


if __name__ == "__main__":
    main()

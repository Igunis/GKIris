"""Derived, reviewable views over raw interface candidates."""

from __future__ import annotations

import re
from collections import Counter

from .candidate_status import config_state


KBUILD_REASON = re.compile(r"\bKBUILD_[A-Z_0-9]+\b")


def uncertainty_reasons(candidate: dict, config_kind: str) -> list[str]:
    reasons = set()
    build = candidate["build"]
    if build["state"] == "UNKNOWN":
        guard = build.get("selection", {}).get("guard", "")
        reasons.update(re.sub(r"_\d+$", "", token)
                       if token.startswith("KBUILD_UNRESOLVED_CONDITIONAL_") else token
                       for token in KBUILD_REASON.findall(guard))
        if build.get("reason") in {"INDEX_SOURCE_MISMATCH", "SOURCE_BUILD_MISMATCH"}:
            reasons.add(build["reason"])
        if config_kind == "fragment":
            reasons.add("CONFIG_FRAGMENT_INCOMPLETE")
        if not reasons:
            reasons.add("KBUILD_SELECTION_UNRESOLVED")
    if "GUARD_UNRESOLVED" in candidate.get("reasons", ()):
        reasons.add("GUARD_UNRESOLVED")
    if candidate["registration_state"] == "UNKNOWN":
        reasons.update(reason for reason in candidate.get("reasons", ())
                       if reason in {"REGISTRATION_PATH_NOT_FOUND_NOT_PROOF_OF_ABSENCE",
                                     "PATH_SOURCE_CHANGED_SINCE_INDEX",
                                     "REGISTRATION_SEARCH_RESOURCE_LIMIT",
                                     "SOURCE_CHANGED_SINCE_INDEX", "HANDLER_TARGET_UNRESOLVED"})
        if not any(reason.startswith("REGISTRATION_") or reason == "PATH_SOURCE_CHANGED_SINCE_INDEX"
                   for reason in reasons):
            reasons.add("REGISTRATION_UNRESOLVED")
    return sorted(reasons)


def enrich_analysis(analysis: dict) -> dict:
    """Rebuild derived fields from candidate evidence; safe to call repeatedly."""
    groups = {}
    endpoints, commands = {}, {}
    kinds = analysis.get("component_config_kind", {})
    unknown, selection = Counter(), Counter()
    for candidate in analysis["interfaces"]:
        component = candidate["source"].get("component")
        kind = kinds.get(component, analysis.get("config_kind", "UNKNOWN"))
        candidate["candidate_config_state"] = config_state(candidate)
        candidate["unknown_reasons"] = uncertainty_reasons(candidate, kind)
        selection[candidate["candidate_config_state"]] += 1
        unknown.update(candidate["unknown_reasons"])

        source = candidate["source"]
        key = (source["path"], candidate["object_id"])
        if key not in groups:
            groups[key] = {"object_id": candidate["object_id"], "object": candidate["object"],
                           "family": candidate["family"], "struct": candidate["struct"],
                           "source": {field: source[field] for field in ("path", "sha256") if field in source},
                           "selectors": candidate["selectors"], "operations": [],
                           "registration_sites": [], "public_endpoint_ids": []}
        group = groups[key]
        operation = {"candidate_id": candidate["id"],
                     "operation": candidate["operation"], "handler": candidate["handler"],
                     "source_line": source["line"],
                     "candidate_config_state": candidate["candidate_config_state"],
                     "registration_state": candidate["registration_state"]}
        if candidate.get("compiled_evidence"):
            operation["compiled_evidence_state"] = candidate["compiled_evidence"]["state"]
        if candidate.get("runtime_observations"):
            operation["runtime_observation_states"] = sorted({
                row["state"] for row in candidate["runtime_observations"]})
        if candidate.get("ioctl_commands"):
            operation["ioctl_command_ids"] = [row["id"] for row in candidate["ioctl_commands"]]
        for row in candidate.get("ioctl_commands", []):
            commands[row["id"]] = row
        for row in candidate.get("public_endpoints", []):
            endpoints[row["id"]] = row
            if row["id"] not in group["public_endpoint_ids"]:
                group["public_endpoint_ids"].append(row["id"])
        group["operations"].append(operation)
        for path in candidate["registration_paths"]:
            conditions = tuple(sorted(set(path.get("runtime_conditions", ()))))
            site_key = (path["api"], path["path"], path["line"], path["state"],
                        path.get("root_resolved", False), path.get("guard"), conditions)
            site = next((row for row in group["registration_sites"]
                         if (row["api"], row["path"], row["line"], row["state"],
                             row["root_resolved"], row["guard"], tuple(row["runtime_conditions"])) == site_key), None)
            if site is None:
                site = {"api": path["api"], "path": path["path"], "line": path["line"],
                        "state": path["state"], "root_resolved": path.get("root_resolved", False),
                        "guard": path.get("guard"), "runtime_conditions": list(conditions),
                        "candidate_ids": []}
                group["registration_sites"].append(site)
            if candidate["id"] not in site["candidate_ids"]:
                site["candidate_ids"].append(candidate["id"])

    analysis["interface_groups"] = sorted(groups.values(),
        key=lambda row: (row["source"].get("path", ""), row["object"], row["object_id"]))
    analysis["public_endpoints"] = sorted(endpoints.values(),
        key=lambda row: (row["namespace"], row.get("path", ""), row.get("name") or "", row["id"]))
    analysis["ioctl_commands"] = sorted(commands.values(),
        key=lambda row: (row["case_source"]["path"], row["case_source"]["line"], row["expression"]))
    analysis["summary"]["interface_groups"] = len(groups)
    analysis["summary"]["public_endpoints"] = len(endpoints)
    analysis["summary"]["ioctl_commands"] = len(commands)
    analysis["summary"]["endpoint_resolution_states"] = dict(Counter(
        row["resolution"] for row in endpoints.values()))
    analysis["summary"]["candidate_config_states"] = dict(selection)
    analysis["summary"]["unknown_reasons"] = dict(unknown)
    return analysis

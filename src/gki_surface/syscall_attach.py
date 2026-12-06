"""Attach verified ELF table evidence to matching source syscall declarations."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from .model import digest
from .result_view import enrich_analysis


def attach_syscall_link(analysis: dict, analysis_path: Path, link: dict,
                        link_path: Path) -> dict:
    recorded = link.get("inputs", {}).get("analysis") or {}
    if (link.get("kind") != "syscall-link" or
            recorded.get("sha256") != digest(analysis_path) or
            link.get("source_root") != analysis.get("source_root") or
            link.get("config_sha256") != analysis.get("config_sha256")):
        raise ValueError("Syscall link does not match this exact analysis and configuration")
    inputs = link.get("inputs", {})
    build = inputs.get("build") or {}
    preprocessor = inputs.get("preprocessor") or {}
    native = preprocessor.get("native") or {}
    compat = preprocessor.get("compat") or {}
    if not all(isinstance(row.get("path"), str) for row in (build, recorded)) or not all(
            isinstance(row.get("record"), str) for row in (native, compat)):
        raise ValueError("Syscall link lacks the inputs needed for recomputation")
    from .syscall_link import verify_syscall_link
    recomputed = verify_syscall_link(Path(build["path"]), Path(native["record"]),
                                     Path(compat["record"]), analysis_path)
    if recomputed != link:
        raise ValueError("Syscall link differs from recomputed ELF evidence")
    slots = {}
    for slot in link.get("slots", ()):
        key = slot.get("abi"), slot.get("number")
        if key in slots or slot.get("state") != "ELF_TABLE_TARGET_CONFIRMED":
            raise ValueError("Syscall link has duplicate or unverified table slots")
        slots[key] = slot
    if len(slots) != link.get("summary", {}).get("verified_slots"):
        raise ValueError("Syscall link slot count is inconsistent")

    enrich_analysis(analysis)
    counts = Counter()
    for syscall in analysis.get("syscalls", ()):
        slot = slots.get((syscall["abi"], syscall["number"]))
        if slot is None:
            state = "NUMBER_OR_TABLE_SLOT_UNVERIFIED"
            evidence = None
        else:
            matches = [row for row in slot["analysis_number_declarations"]
                       if row["id"] == syscall["id"]]
            if len(matches) != 1:
                state = "DECLARATION_NOT_MATCHED"
            elif matches[0]["entry_matches_target"] and syscall["entry"] == slot["target_symbol"]:
                state = "ELF_TARGET_MATCHES_SOURCE"
            else:
                state = "ELF_TARGET_DIFFERS_FROM_SOURCE"
            evidence = {"target_symbol": slot["target_symbol"],
                        "table_slot_address": slot["table_slot_address"],
                        "target_semantics": slot["target_semantics"],
                        "runtime_invocation": slot["runtime_invocation"]}
        syscall["link_state"] = state
        syscall["link_evidence"] = evidence
        counts[state] += 1
    analysis["summary"]["syscall_link_states"] = dict(counts)
    analysis["syscall_link"] = {"path": str(link_path.resolve()), "sha256": digest(link_path),
                                "verified_slots": len(slots),
                                "note": "ELF table linkage does not prove successful runtime invocation."}
    return analysis

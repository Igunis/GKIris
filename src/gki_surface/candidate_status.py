"""Conservative configuration verdict for one callback candidate."""

from __future__ import annotations


def config_state(candidate: dict) -> str:
    """Combine file selection and callback guards without claiming runtime reachability."""
    build = candidate["build"]["state"]
    binding = candidate["binding_state"]
    if binding == "SOURCE_SNAPSHOT_MISMATCH":
        return "UNKNOWN"
    if build == "EXCLUDED" or binding == "EXCLUDED_BY_CONFIG":
        return "EXCLUDED_BY_CONFIG"
    if binding in {"NULL", "CLANG_NULL"}:
        return "NO_HANDLER"
    if "GUARD_UNRESOLVED" in candidate.get("reasons", ()):
        return "UNKNOWN"
    if build == "COMPILED":
        return "SOURCE_COMPILED"
    if build == "SELECTED":
        return "SELECTED"
    return "UNKNOWN"

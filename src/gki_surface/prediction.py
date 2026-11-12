"""Conservative pre-run model for selected direct opens.

The model only decides what its evidence proves. In particular, a policy digest
does not reveal SELinux allow rules, and mode bits do not reveal POSIX ACLs.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path, PurePosixPath

from . import __version__
from .device_transport import utc_now
from .model import SCHEMA, digest, identity, read_json, write_json
from .probe import _expected_subject, read_catalog

CAP_DAC_OVERRIDE = 1 << 1
CAP_DAC_READ_SEARCH = 1 << 2
ACCESS_BITS = {"read": 4, "write": 2, "read_write": 6}


def _metadata_index(snapshot):
    rows = {}
    conflicts = set()
    for item in snapshot.get("path_ancestors", []) + snapshot.get("objects", []):
        path = item.get("path")
        if not path:
            continue
        if path in rows and any(rows[path].get(key) != item.get(key) for key in
                                ("presence", "kind", "permissions_octal", "uid", "gid")):
            conflicts.add(path)
        else:
            rows[path] = item
    return rows, conflicts


def _one_dac_check(path, item, required, subject):
    check = {"path": path, "required_bits": required, "state": "UNKNOWN", "reason": None}
    if item is None or item.get("presence") != "PRESENT":
        check["reason"] = "PATH_METADATA_UNAVAILABLE"
        return check
    if required == 1 and item.get("kind") != "directory":
        check["reason"] = "PATH_KIND_UNSUPPORTED"
        return check
    if required != 1 and item.get("kind") not in {"char", "block"}:
        check["reason"] = "DEVICE_KIND_UNSUPPORTED"
        return check
    value = item.get("permissions_octal")
    uid, gid = item.get("uid"), item.get("gid")
    if value is None or type(uid) is not int or type(gid) is not int:
        check["reason"] = "DAC_METADATA_UNAVAILABLE"
        return check
    try:
        mode = int(value, 8)
    except (ValueError, TypeError):
        check.update(state="ANALYSIS_ERROR", reason="MALFORMED_DAC_MODE")
        return check
    credentials = subject.get("credentials", {})
    uids, gids, groups = (credentials.get(key) for key in ("Uid", "Gid", "Groups"))
    if (not isinstance(uids, list) or len(uids) != 4 or
            not isinstance(gids, list) or len(gids) != 4 or not isinstance(groups, list)):
        check["reason"] = "SUBJECT_DAC_CREDENTIALS_UNAVAILABLE"
        return check
    fsuid, fsgid = uids[3], gids[3]
    try:
        caps = int(credentials["CapEff"], 16)
    except (KeyError, TypeError, ValueError):
        check["reason"] = "SUBJECT_CAPABILITIES_UNAVAILABLE"
        return check
    if fsuid == uid:
        selected = (mode >> 6) & 7
        check["class"] = "OWNER"
        if (selected & required) == required:
            check.update(state="ALLOW", reason="OWNER_MODE_BITS_ALLOW")
        elif caps & (CAP_DAC_OVERRIDE | CAP_DAC_READ_SEARCH):
            check["reason"] = "CAPABILITY_EXCEPTION_POSSIBLE"
        else:
            # The POSIX ACL owner entry is represented by the owner mode bits.
            check.update(state="DENY", reason="OWNER_MODE_BITS_DENY")
    else:
        member = fsgid == gid or gid in groups
        selected = ((mode >> 3) if member else mode) & 7
        check["class"] = "GROUP_OR_OTHER"
        check["mode_bits_allow"] = (selected & required) == required
        check["reason"] = "POSIX_ACL_UNINSPECTED"
        # A named user/group ACL entry can override the apparent group/other
        # path. Until ACL absence is observed, neither direction is proved.
    check["permissions_octal"] = value
    check["owner_uid"] = uid
    check["owner_gid"] = gid
    check["fsuid"] = fsuid
    check["fsgid"] = fsgid
    return check


def _dac_prediction(path, mode, subject, metadata, conflicts):
    parents = list(reversed(PurePosixPath(path).parents))
    checks = []
    for directory in parents:
        key = str(directory)
        if key in conflicts:
            checks.append({"path": key, "required_bits": 1, "state": "UNKNOWN",
                           "reason": "SNAPSHOT_METADATA_CONFLICT"})
        else:
            checks.append(_one_dac_check(key, metadata.get(key), 1, subject))
    if path in conflicts:
        checks.append({"path": path, "required_bits": ACCESS_BITS[mode], "state": "UNKNOWN",
                       "reason": "SNAPSHOT_METADATA_CONFLICT"})
    else:
        checks.append(_one_dac_check(path, metadata.get(path), ACCESS_BITS[mode], subject))
    states = {check["state"] for check in checks}
    if "ANALYSIS_ERROR" in states:
        state = "ANALYSIS_ERROR"
    elif "DENY" in states:
        state = "DENY"
    elif states == {"ALLOW"}:
        state = "ALLOW"
    else:
        state = "UNKNOWN"
    return {"state": state, "checks": checks}


def _selinux_prediction(snapshot):
    device = snapshot.get("device", {})
    before = device.get("selinux_enforcement_before", {}).get("value")
    after = device.get("selinux_enforcement_after", {}).get("value")
    if not before or before != after:
        return {"state": "UNKNOWN", "reason": "SELINUX_ENFORCEMENT_UNSTABLE"}
    if before in {"Permissive", "Disabled"}:
        return {"state": "NO_ENFORCING_DENIAL", "reason": before.upper()}
    if before == "Enforcing":
        return {"state": "UNKNOWN", "reason": "SELINUX_POLICY_RULES_UNEVALUATED",
                "policy_sha256": device.get("policy_sha256", {}).get("digest")}
    return {"state": "UNKNOWN", "reason": "SELINUX_ENFORCEMENT_UNRECOGNIZED"}


def _seccomp_prediction(subject):
    mode = subject.get("credentials", {}).get("Seccomp")
    if mode == "0":
        return {"state": "NO_FILTER", "reason": "SECCOMP_DISABLED"}
    if mode == "1":
        return {"state": "DENY_OPENAT", "reason": "SECCOMP_STRICT_MODE"}
    if mode == "2":
        return {"state": "UNKNOWN", "reason": "SECCOMP_FILTER_UNREAD"}
    return {"state": "UNKNOWN", "reason": "SECCOMP_MODE_UNAVAILABLE"}


def predict_catalog(catalog_path, snapshot_path):
    catalog = read_catalog(catalog_path)
    snapshot = read_json(snapshot_path, "device")
    if not isinstance(snapshot.get("id"), str) or not snapshot["id"]:
        raise ValueError("Snapshot ID is required")
    catalog_hash, snapshot_hash = digest(Path(catalog_path)), digest(Path(snapshot_path))
    subject = _expected_subject(snapshot)
    metadata, conflicts = _metadata_index(snapshot)
    predictions = []
    for spec in catalog["specs"]:
        row = {"probe_id": spec["id"], "subject": spec["subject"], "state": "UNKNOWN",
               "reasons": [], "components": {"dac": None, "selinux": None, "seccomp": None},
               "subject_evidence": "ADB_COLLECTOR_SAMPLE" if subject else "UNAVAILABLE"}
        operation = spec["operation"]
        if operation["kind"] != "openat":
            row["reasons"].append("PREDICTION_SUPPORTS_DIRECT_OPEN_ONLY")
        elif spec["subject"] != "ADB_SHELL":
            row["reasons"].append("NO_ACTUAL_SERVICE_CONTEXT")
        elif snapshot.get("boot_consistency") != "SAME_BOOT":
            row["reasons"].append("SNAPSHOT_BOOT_UNVERIFIED")
        elif subject is None:
            row["reasons"].append("SUBJECT_SAMPLE_UNSTABLE_OR_INCOMPLETE")
        else:
            dac = _dac_prediction(operation["path"], operation["mode"],
                                  subject, metadata, conflicts)
            selinux = _selinux_prediction(snapshot)
            seccomp = _seccomp_prediction(subject)
            row["components"] = {"dac": dac, "selinux": selinux, "seccomp": seccomp}
            if dac["state"] == "ANALYSIS_ERROR":
                row.update(state="ANALYSIS_ERROR", reasons=["MALFORMED_DAC_INPUT"])
            elif dac["state"] == "DENY":
                row.update(state="DENY_IN_MODEL", reasons=["DAC_OWNER_MODE_DENIAL"])
            elif seccomp["state"] == "DENY_OPENAT":
                row.update(state="DENY_IN_MODEL", reasons=["SECCOMP_STRICT_OPENAT_DENIAL"])
            elif (dac["state"] == "ALLOW" and selinux["state"] == "NO_ENFORCING_DENIAL" and
                  seccomp["state"] == "NO_FILTER"):
                row.update(state="ALLOW_IN_MODEL", reasons=["SUPPORTED_CONDITIONS_ALLOW"])
            else:
                row["reasons"] = sorted({check["reason"] for check in dac["checks"]
                                         if check["state"] == "UNKNOWN"} |
                                        {item["reason"] for item in (selinux, seccomp)
                                         if item["state"] == "UNKNOWN"})
                if not row["reasons"]:
                    row["reasons"] = ["SUPPORT_CONDITIONS_INCOMPLETE"]
        predictions.append(row)
    started = utc_now()
    return {"schema": SCHEMA, "kind": "prediction",
            "id": identity(catalog_hash, snapshot_hash, started),
            "tool_version": __version__, "created_utc": started,
            "catalog_sha256": catalog_hash, "snapshot_sha256": snapshot_hash,
            "snapshot_id": snapshot["id"], "serial": snapshot.get("serial"),
            "model_scope": "DIRECT_OPEN_DAC_MODE_SELINUX_ENFORCEMENT_SECCOMP_MODE",
            "predictions": predictions,
            "summary": dict(Counter(row["state"] for row in predictions)),
            "limitations": [
                "Predictions use stable ADB collector credentials sampled before and after collection.",
                "POSIX ACLs, mount restrictions, SELinux allow rules and seccomp filter bodies are not collected.",
                "A policy SHA-256 is identity evidence, not an allow decision.",
                "ALLOW_IN_MODEL does not include driver-internal checks or guarantee open success.",
                "Observation results are stored separately and never update this prediction file.",
            ]}


def write_prediction(catalog_path, snapshot_path, output):
    output = Path(output)
    if output.exists() or output.is_symlink():
        raise ValueError(f"Prediction output already exists: {output}")
    result = predict_catalog(catalog_path, snapshot_path)
    write_json(output, result)
    return result

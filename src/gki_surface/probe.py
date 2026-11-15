"""Evidence-bound, deliberately small direct-open and getpid probe pipeline."""
from __future__ import annotations

import importlib.resources
import json
import os
import re
import secrets
import struct
import subprocess
from pathlib import Path

from . import __version__
from .device_transport import AdbTransport, utc_now
from .model import SCHEMA, digest, identity, read_json, write_json

PROTOCOL = "gki-probe/1"
ABI_ELF = {
    "arm64-v8a": (2, 183),
    "armeabi-v7a": (1, 40),
    "x86_64": (2, 62),
    "x86": (1, 3),
}
ANDROID_LINKERS = {
    "/system/bin/linker", "/system/bin/linker64",
    "/apex/com.android.runtime/bin/linker",
    "/apex/com.android.runtime/bin/linker64",
}
ID_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,80}\Z")
SUBJECTS = {"ADB_SHELL", "SYSTEM_SERVICE", "RADIO_SERVICE"}


def _nonempty(value, label, limit=4096):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
        raise ValueError(f"{label} must be nonempty text without NUL")
    return value


def _device_path(value):
    _nonempty(value, "probe path")
    if not value.startswith("/dev/") or any(part in {"", ".", ".."} for part in value[5:].split("/")):
        raise ValueError("Probe path must be a normalized child of /dev")
    return value


def validate_spec(spec):
    if not isinstance(spec, dict):
        raise ValueError("Probe spec must be an object")
    if not isinstance(spec.get("id"), str) or not ID_PATTERN.fullmatch(spec["id"]):
        raise ValueError("Probe ID must contain only letters, numbers, dot, dash or underscore")
    if "target_id" in spec and (not isinstance(spec["target_id"], str) or
                                not re.fullmatch(r"[0-9a-f]{24}", spec["target_id"])):
        raise ValueError(f"Static target ID must be a 24-digit lowercase hex ID in {spec['id']}")
    for key in ("version", "purpose", "cleanup"):
        _nonempty(spec.get(key), key)
    if spec.get("subject") not in SUBJECTS:
        raise ValueError(f"Unsupported probe subject in {spec['id']}")
    if spec["subject"] != "ADB_SHELL":
        _nonempty(spec.get("service_name"), "service_name")
    abis = spec.get("abis")
    if not isinstance(abis, list) or not abis or any(
            not isinstance(abi, str) or abi not in ABI_ELF for abi in abis):
        raise ValueError(f"Unsupported ABI list in {spec['id']}")
    if len(set(abis)) != len(abis):
        raise ValueError(f"Duplicate ABI in {spec['id']}")
    for key in ("preconditions", "state_changes"):
        values = spec.get(key)
        if not isinstance(values, list) or (key == "preconditions" and not values):
            raise ValueError(f"{key} must be a list in {spec['id']}")
        for value in values:
            _nonempty(value, key)
    evidence = spec.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        raise ValueError(f"Evidence is required for {spec['id']}")
    kinds = set()
    for item in evidence:
        if not isinstance(item, dict) or item.get("kind") not in {"SOURCE", "UAPI", "NORMAL_USE"}:
            raise ValueError(f"Unsupported evidence in {spec['id']}")
        _nonempty(item.get("reference"), "evidence reference")
        kinds.add(item["kind"])
    if "NORMAL_USE" not in kinds or not kinds.intersection({"SOURCE", "UAPI"}):
        raise ValueError(f"Source/UAPI and normal-use evidence are both required for {spec['id']}")
    timeout = spec.get("timeout_seconds")
    if type(timeout) is not int or not 1 <= timeout <= 60:
        raise ValueError(f"Probe timeout must be 1..60 seconds in {spec['id']}")
    operation = spec.get("operation")
    if not isinstance(operation, dict):
        raise ValueError(f"Operation is required in {spec['id']}")
    kind = operation.get("kind")
    success = spec.get("success")
    if kind == "openat":
        _device_path(operation.get("path"))
        if operation.get("mode") not in {"read", "write", "read_write"}:
            raise ValueError(f"Unsupported open mode in {spec['id']}")
        if type(operation.get("nonblocking")) is not bool:
            raise ValueError(f"Nonblocking must be explicit in {spec['id']}")
        if success != "OPEN_SUCCEEDED":
            raise ValueError(f"Open success rule mismatch in {spec['id']}")
    elif kind == "getpid":
        if set(operation) != {"kind"} or success != "PID_POSITIVE":
            raise ValueError(f"getpid needs only its kind and PID_POSITIVE in {spec['id']}")
    else:
        raise ValueError(f"Unsupported probe operation in {spec['id']}")
    return spec


def read_catalog(path):
    catalog = read_json(path, "probe_catalog")
    specs = catalog.get("specs")
    if not isinstance(specs, list) or not 1 <= len(specs) <= 256:
        raise ValueError("Probe catalog needs 1..256 specs")
    seen = set()
    for spec in specs:
        validate_spec(spec)
        if spec["id"] in seen:
            raise ValueError(f"Duplicate probe ID: {spec['id']}")
        seen.add(spec["id"])
    return catalog


def runner_elf(path):
    with Path(path).open("rb") as stream:
        header = stream.read(64)
        if len(header) < 52 or header[:4] != b"\x7fELF" or header[4] not in (1, 2) or header[5] not in (1, 2):
            raise ValueError("Runner must be a supported ELF binary")
        encoding = "<" if header[5] == 1 else ">"
        elf_class, machine = header[4], struct.unpack_from(encoding + "H", header, 18)[0]
        if elf_class == 2 and len(header) < 64:
            raise ValueError("Truncated 64-bit ELF header")
        abi = next((name for name, pair in ABI_ELF.items() if pair == (elf_class, machine)), None)
        if not abi:
            raise ValueError(f"Unsupported runner ELF class/machine: {elf_class}/{machine}")
        if elf_class == 2:
            offset = struct.unpack_from(encoding + "Q", header, 32)[0]
            entry_size = struct.unpack_from(encoding + "H", header, 54)[0]
            count = struct.unpack_from(encoding + "H", header, 56)[0]
            minimum = 56
        else:
            offset = struct.unpack_from(encoding + "I", header, 28)[0]
            entry_size = struct.unpack_from(encoding + "H", header, 42)[0]
            count = struct.unpack_from(encoding + "H", header, 44)[0]
            minimum = 32
        if entry_size < minimum or count > 1024:
            raise ValueError("Invalid ELF program headers")
        interpreter = None
        for number in range(count):
            stream.seek(offset + number * entry_size)
            program = stream.read(minimum)
            if len(program) != minimum:
                raise ValueError("Truncated ELF program header")
            if struct.unpack_from(encoding + "I", program, 0)[0] != 3:
                continue
            if interpreter is not None:
                raise ValueError("Multiple ELF interpreters")
            if elf_class == 2:
                location = struct.unpack_from(encoding + "Q", program, 8)[0]
                size = struct.unpack_from(encoding + "Q", program, 32)[0]
            else:
                location = struct.unpack_from(encoding + "I", program, 4)[0]
                size = struct.unpack_from(encoding + "I", program, 16)[0]
            if not 2 <= size <= 4096:
                raise ValueError("Invalid ELF interpreter size")
            stream.seek(location)
            raw = stream.read(size)
            if len(raw) != size or not raw.endswith(b"\0"):
                raise ValueError("Truncated ELF interpreter")
            interpreter = raw[:-1].decode("ascii")
        return {"abi": abi, "interpreter": interpreter}


def runner_abi(path):
    return runner_elf(path)["abi"]


def build_runner(compiler, output):
    """Compile the packaged C runner using the caller's chosen host or NDK compiler."""
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() or output.is_symlink():
        raise ValueError(f"Runner output already exists: {output}")
    temporary = output.with_name(output.name + ".tmp-" + secrets.token_hex(6))
    source = importlib.resources.files("gki_surface").joinpath("probe_runner.c")
    command = [str(compiler), "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
               str(source), "-o", str(temporary)]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=120)
        if completed.returncode:
            raise ValueError(f"Runner compilation failed ({completed.returncode}): {completed.stderr[-4000:]}")
        elf = runner_elf(temporary)
        try:
            os.link(temporary, output)
        except FileExistsError as error:
            raise ValueError(f"Runner output already exists: {output}") from error
    except subprocess.TimeoutExpired as error:
        raise ValueError("Runner compilation exceeded 120 seconds") from error
    finally:
        temporary.unlink(missing_ok=True)
    try:
        version = subprocess.run([str(compiler), "--version"], capture_output=True,
                                 text=True, timeout=10)
        compiler_version = version.stdout.splitlines()[0] if version.returncode == 0 and version.stdout else None
    except (OSError, subprocess.TimeoutExpired):
        compiler_version = None
    return {"compiler": str(compiler), "command": command, "source_sha256": digest(Path(source)),
            "compiler_version": compiler_version, "runner_sha256": digest(output),
            "runner_abi": elf["abi"], "elf_interpreter": elf["interpreter"],
            "output": str(output)}


def _snapshot_abis(snapshot):
    properties = snapshot.get("device", {}).get("properties", {})
    for name in ("ro.product.cpu.abilist", "ro.product.cpu.abi"):
        value = properties.get(name, {}).get("value")
        if isinstance(value, str) and value:
            supported = {part.strip() for part in value.split(",") if part.strip() in ABI_ELF}
            if supported:
                return supported
    return set()


def _expected_subject(snapshot):
    subjects = snapshot.get("subjects") or []
    if len(subjects) != 2 or any(row.get("status") != "OBSERVED" for row in subjects):
        return None
    first, second = subjects
    fields = ("credentials", "selinux", "namespaces")
    if any(first.get(key) != second.get(key) for key in fields):
        return None
    return first


def _subject_match(context, expected):
    if not context or not expected:
        return "UNKNOWN"
    credentials = expected["credentials"]
    if (context.get("uid") != credentials.get("Uid") or
            context.get("gid") != credentials.get("Gid") or
            context.get("groups") != credentials.get("Groups") or
            context.get("cap_eff") != credentials.get("CapEff") or
            context.get("seccomp") != credentials.get("Seccomp") or
            context.get("seccomp_filters") != credentials.get("Seccomp_filters") or
            context.get("no_new_privs") != credentials.get("NoNewPrivs") or
            context.get("selinux_context") != expected["selinux"].get("value")):
        return "MISMATCH"
    for name, entry in expected["namespaces"].items():
        if context.get("namespaces", {}).get(name) != entry.get("value"):
            return "MISMATCH"
    return "MATCHED"


def _parse_runner_output(body, request_id, operation):
    try:
        lines = body.decode("utf-8").splitlines()
        if len(lines) > 2:
            raise ValueError("Unexpected extra runner output")
        records = [json.loads(line) for line in lines]
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Malformed runner JSON: {error}") from error
    for number, item in enumerate(records):
        if (not isinstance(item, dict) or item.get("protocol") != PROTOCOL or
                item.get("request_id") != request_id or
                item.get("type") != ("context" if number == 0 else "result")):
            raise ValueError("Runner protocol or request ID mismatch")
    context = records[0] if records else None
    result = records[1] if len(records) == 2 else None
    if result is not None:
        if result.get("operation") != operation:
            raise ValueError("Runner operation mismatch")
        for key in ("raw_return", "errno", "elapsed_ns", "cleanup_errno"):
            if type(result.get(key)) is not int:
                raise ValueError(f"Missing runner result field: {key}")
        if result["raw_return"] < -1 or result["errno"] < 0 or result["cleanup_errno"] < 0:
            raise ValueError("Invalid runner result values")
    return context, result


def _observation(record, body, spec, expected):
    row = {"status": "TOOL_ERROR", "reason": None, "command_id": record["id"],
           "context": None, "subject_match": "UNKNOWN", "result": None}
    request_id = spec["id"]
    timed_out = record["status"] == "TIMEOUT" or record.get("exit_code") == 124
    try:
        context, result = _parse_runner_output(body, request_id, spec["operation"]["kind"])
        row["context"] = context
        row["subject_match"] = _subject_match(context, expected)
    except ValueError as error:
        row["status"] = "TIMEOUT" if timed_out else "TOOL_ERROR"
        row["reason"] = "PROBE_TIMEOUT" if timed_out else "RUNNER_PROTOCOL_ERROR"
        row["detail"] = str(error)
        return row
    if timed_out:
        row.update(status="TIMEOUT", reason="PROBE_TIMEOUT")
    elif record["status"] != "OK":
        row["reason"] = "RUNNER_COMMAND_FAILED"
    elif result is None:
        row["reason"] = "MISSING_RUNNER_RESULT"
    else:
        row["result"] = result
        value, error = result["raw_return"], result["errno"]
        if (value >= 0 and error == 0 and
                (spec["success"] != "PID_POSITIVE" or
                 (value > 0 and context is not None and value == context.get("pid")))):
            row.update(status="SUCCESS", reason=None)
        elif value == -1 and error > 0:
            row.update(status="FAILURE", reason="OPERATION_ERRNO")
        else:
            row["reason"] = "INCONSISTENT_RUNNER_RESULT"
        if result["cleanup_errno"]:
            row["cleanup_status"] = "FAILED"
        else:
            row["cleanup_status"] = "OK"
    return row


def run_shell_probes(snapshot_path, catalog_path, prediction_path, runner_path, output_dir, *,
                     adb="adb", serial=None, allow_unverified_build=False,
                     build_path=None, vmlinux_path=None,
                     confirmed_preconditions=(), accepted_state_changes=(),
                     transport_factory=AdbTransport, allow_host_runner=False):
    snapshot = read_json(snapshot_path, "device")
    catalog = read_catalog(catalog_path)
    prediction = read_json(prediction_path, "prediction")
    if not isinstance(snapshot.get("id"), str) or not snapshot["id"]:
        raise ValueError("Snapshot ID is required")
    catalog_hash, snapshot_hash = digest(Path(catalog_path)), digest(Path(snapshot_path))
    if (prediction.get("catalog_sha256") != catalog_hash or
            prediction.get("snapshot_sha256") != snapshot_hash or
            prediction.get("snapshot_id") != snapshot["id"]):
        raise ValueError("Prediction, catalog and snapshot provenance do not match")
    entries = prediction.get("predictions")
    if not isinstance(entries, list) or any(not isinstance(row, dict) for row in entries):
        raise ValueError("Prediction entries must be objects")
    predicted_ids = [row.get("probe_id") for row in entries]
    if (any(not isinstance(item, str) for item in predicted_ids) or
            any(row.get("state") not in {"ALLOW_IN_MODEL", "DENY_IN_MODEL",
                                         "UNKNOWN", "ANALYSIS_ERROR"} for row in entries) or
            len(predicted_ids) != len(catalog["specs"]) or
            set(predicted_ids) != {spec["id"] for spec in catalog["specs"]}):
        raise ValueError("Prediction does not cover the catalog exactly")
    runner_path = Path(runner_path).resolve()
    elf = runner_elf(runner_path)
    abi = elf["abi"]
    if not allow_host_runner and elf["interpreter"] not in ANDROID_LINKERS | {None}:
        raise ValueError(f"Runner uses a non-Android ELF interpreter: {elf['interpreter']}")
    if serial is None or serial != snapshot.get("serial"):
        raise ValueError("An explicit serial matching the snapshot is required")
    if bool(build_path) != bool(vmlinux_path):
        raise ValueError("--build and --vmlinux must be supplied together")
    build_match = {"state": "UNKNOWN", "reason": "BUILD_EVIDENCE_NOT_SUPPLIED"}
    if build_path:
        from .build_match import verify_build_match
        build_match = verify_build_match(build_path, vmlinux_path, snapshot)
    known_ids = {spec["id"] for spec in catalog["specs"]}
    confirmed_preconditions = set(confirmed_preconditions)
    accepted_state_changes = set(accepted_state_changes)
    if not confirmed_preconditions <= known_ids or not accepted_state_changes <= known_ids:
        raise ValueError("An attested probe ID is absent from the catalog")
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=False)
    transport = transport_factory(adb, serial, output, timeout=10, max_bytes=1024 * 1024)
    started = utc_now()
    run = {"schema": SCHEMA, "kind": "probe_run", "id": identity(snapshot["id"], catalog_hash, started),
           "tool_version": __version__, "started_utc": started, "status": "RUNNING",
           "serial": serial, "snapshot_id": snapshot["id"],
           "snapshot_sha256": snapshot_hash, "catalog_sha256": catalog_hash,
           "prediction_sha256": digest(Path(prediction_path)),
           "prediction_id": prediction.get("id"), "prediction_frozen_before_run": True,
           "runner_sha256": digest(runner_path), "runner_abi": abi,
           "runner_elf_interpreter": elf["interpreter"],
           "build_match": build_match["state"], "build_match_evidence": build_match,
           "build_match_override": bool(allow_unverified_build),
           "confirmed_preconditions": sorted(confirmed_preconditions),
           "accepted_state_changes": sorted(accepted_state_changes),
           "observations": [],
           "commands": [], "diagnostics": [],
           "limitations": ["Build-to-device matching is limited to the recorded vmlinux GNU build ID.",
                           "ADB shell child context is compared with the collector sample; actual credentials are preserved.",
                           "A successful open proves only this operation, arguments, subject and time.",
                           "A host timeout may leave a remote process until its own alarm fires."]}
    write_json(output / "run.json", run)
    device_abis = _snapshot_abis(snapshot)
    present = {item["path"] for item in snapshot.get("objects", [])
               if item.get("presence") == "PRESENT" and item.get("kind") in {"char", "block"}}
    expected = _expected_subject(snapshot)
    baseline_boot = snapshot.get("device", {}).get("boot_id_after", {}).get("value")
    pending = []
    for spec in catalog["specs"]:
        row = {"id": identity(run["id"], spec["id"]), "probe_id": spec["id"],
               "subject": spec["subject"], "service_name": spec.get("service_name"),
               "operation": spec["operation"],
               "status": "SKIPPED", "reason": None, "command_id": None,
               "context": None, "subject_match": "UNKNOWN", "result": None}
        if spec["subject"] != "ADB_SHELL":
            row["reason"] = "NO_TEST_CONTEXT"
        elif build_match["state"] == "MISMATCH":
            row["reason"] = "BUILD_MISMATCH"
        elif build_match["state"] != "MATCHED" and not allow_unverified_build:
            row["reason"] = "BUILD_MATCH_UNVERIFIED"
        elif snapshot.get("boot_consistency") != "SAME_BOOT" or not baseline_boot:
            row["reason"] = "SNAPSHOT_BOOT_UNVERIFIED"
        elif abi not in spec["abis"] or abi not in device_abis:
            row["reason"] = "ABI_MISMATCH"
        elif spec["operation"]["kind"] == "openat" and spec["operation"]["path"] not in present:
            row["reason"] = "PRECONDITION_UNMET"
        elif spec["id"] not in confirmed_preconditions:
            row["reason"] = "PRECONDITION_UNCONFIRMED"
        elif spec["state_changes"] and spec["id"] not in accepted_state_changes:
            row["reason"] = "STATE_CHANGE_UNACCEPTED"
        else:
            pending.append((spec, row))
        run["observations"].append(row)

    remote_path = "/data/local/tmp/gki-surface-probe-" + secrets.token_hex(12)
    pushed = False
    try:
        if pending:
            before_record, before_body = transport.remote("boot_before", ["cat", "/proc/sys/kernel/random/boot_id"])
            current_boot = before_body.decode("ascii", errors="replace").strip() if before_record["status"] == "OK" else None
            if current_boot != baseline_boot:
                run["diagnostics"].append({"reason": "STATE_CHANGED", "command_id": before_record["id"]})
                for _, row in pending:
                    row["reason"] = "STATE_CHANGED"
            else:
                push_record, _ = transport.run("push_runner",
                    [str(adb), "-s", serial, "push", str(runner_path), remote_path])
                pushed = push_record["status"] == "OK"
                chmod_record = None
                if pushed:
                    chmod_record, _ = transport.remote("chmod_runner", ["chmod", "700", remote_path])
                if not pushed or chmod_record["status"] != "OK":
                    run["diagnostics"].append({"reason": "RUNNER_DEPLOY_FAILED",
                        "command_id": push_record["id"] if not pushed else chmod_record["id"]})
                    for _, row in pending:
                        row.update(status="TOOL_ERROR", reason="RUNNER_DEPLOY_FAILED")
                else:
                    for spec, row in pending:
                        operation = spec["operation"]
                        argv = [remote_path, spec["id"], operation["kind"],
                                operation.get("path", "-"), operation.get("mode", "-"),
                                "1" if operation.get("nonblocking", False) else "0",
                                str(spec["timeout_seconds"])]
                        transport.timeout = spec["timeout_seconds"] + 5
                        record, body = transport.remote("probe:" + spec["id"], argv)
                        row.update(_observation(record, body, spec, expected))
                        if row["status"] in {"SUCCESS", "FAILURE"} and row["subject_match"] != "MATCHED":
                            run["diagnostics"].append({"reason": "PROBE_SUBJECT_UNVERIFIED",
                                "probe_id": spec["id"], "subject_match": row["subject_match"]})
                        if row.get("cleanup_status") == "FAILED":
                            run["diagnostics"].append({"reason": "PROBE_CLEANUP_FAILED",
                                "probe_id": spec["id"], "command_id": record["id"]})
                    transport.timeout = 10
                    after_record, after_body = transport.remote("boot_after", ["cat", "/proc/sys/kernel/random/boot_id"])
                    after_boot = after_body.decode("ascii", errors="replace").strip() if after_record["status"] == "OK" else None
                    if after_boot != baseline_boot:
                        run["diagnostics"].append({"reason": "STATE_CHANGED", "command_id": after_record["id"]})
    except BaseException as error:
        run["diagnostics"].append({"reason": "RUN_INTERRUPTED", "error": type(error).__name__})
        for _, row in pending:
            if row["status"] == "SKIPPED" and row["reason"] is None:
                row.update(status="TOOL_ERROR", reason="RUN_INTERRUPTED")
        raise
    finally:
        try:
            if pushed:
                transport.timeout = 10
                cleanup_record, _ = transport.remote("remove_runner", ["rm", "-f", "--", remote_path])
                if cleanup_record["status"] != "OK":
                    run["diagnostics"].append({"reason": "RUNNER_CLEANUP_FAILED",
                        "command_id": cleanup_record["id"], "remote_path": remote_path})
        except BaseException as error:
            run["diagnostics"].append({"reason": "RUNNER_CLEANUP_INTERRUPTED",
                "error": type(error).__name__, "remote_path": remote_path})
            raise
        finally:
            run["finished_utc"] = utc_now()
            run["commands"] = transport.records
            run["status"] = "COMPLETE" if not run["diagnostics"] and all(
                row["status"] in {"SUCCESS", "FAILURE"} for row in run["observations"]) else "PARTIAL"
            run["summary"] = {state: sum(row["status"] == state for row in run["observations"])
                              for state in ("SUCCESS", "FAILURE", "TIMEOUT", "SKIPPED", "TOOL_ERROR")}
            write_json(output / "run.json", run)
    return run

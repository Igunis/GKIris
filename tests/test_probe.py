import importlib.resources
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from gki_surface.build_match import vmlinux_build_id
from gki_surface.model import SCHEMA, digest, read_json, write_json
from gki_surface.probe import build_runner, read_catalog, run_shell_probes, validate_spec


def open_spec(probe_id="null-open", path="/dev/null"):
    return {
        "id": probe_id,
        "version": "1",
        "purpose": "Confirm direct openat of the selected character device",
        "subject": "ADB_SHELL",
        "abis": ["x86_64"],
        "operation": {"kind": "openat", "path": path, "mode": "read", "nonblocking": True},
        "evidence": [
            {"kind": "UAPI", "reference": "Linux openat(2), O_RDONLY | O_NONBLOCK"},
            {"kind": "NORMAL_USE", "reference": "Explicit reviewed /dev/null read-only open"},
        ],
        "preconditions": ["Selected node appears in the device snapshot"],
        "success": "OPEN_SUCCEEDED",
        "cleanup": "Close the acquired descriptor",
        "state_changes": [],
        "timeout_seconds": 3,
    }


def pid_spec():
    spec = open_spec("self-pid")
    spec["purpose"] = "Confirm the normal getpid syscall in the probe context"
    spec["operation"] = {"kind": "getpid"}
    spec["success"] = "PID_POSITIVE"
    return spec


class LocalAdb:
    runner = None
    timeout_result = False
    deployment_failure = False

    def __init__(self, adb, serial, output, **options):
        self.records = []
        self.timeout = options["timeout"]

    def _record(self, key, status="OK", code=0):
        row = {"id": f"command-{len(self.records):05d}", "key": key,
               "status": status, "exit_code": code}
        self.records.append(row)
        return row

    def run(self, key, argv):
        if self.deployment_failure:
            return self._record(key, "TOOL_ERROR", None), b""
        return self._record(key), b""

    def remote(self, key, command):
        if key.startswith("boot_"):
            return self._record(key), b"boot-one\n"
        if key.startswith("probe:"):
            completed = subprocess.run([str(self.runner), *command[1:]],
                                       capture_output=True, timeout=self.timeout)
            if self.timeout_result:
                context = completed.stdout.splitlines()[0] + b"\n"
                return self._record(key, "TIMEOUT", -9), context
            status = "OK" if completed.returncode == 0 else "COMMAND_FAILED"
            return self._record(key, status, completed.returncode), completed.stdout
        return self._record(key), b""


@unittest.skipUnless(shutil.which("cc"), "A host C compiler is required")
class ProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compiler_output = tempfile.TemporaryDirectory()
        cls.runner = Path(cls.compiler_output.name) / "gki-probe"
        cls.build = build_runner("cc", cls.runner)
        cls.context = json.loads(subprocess.run(
            [str(cls.runner), "fixture", "getpid", "-", "-", "0", "3"],
            capture_output=True, check=True, text=True).stdout.splitlines()[0])

    @classmethod
    def tearDownClass(cls):
        cls.compiler_output.cleanup()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.catalog_path = self.root / "catalog.json"
        self.snapshot_path = self.root / "snapshot.json"
        self.prediction_path = self.root / "prediction.json"
        self.output = self.root / "run"
        self.specs = [open_spec(), pid_spec()]
        self.snapshot = self._snapshot()
        self._write_inputs()
        class Transport(LocalAdb):
            pass
        Transport.runner = self.runner
        self.transport = Transport

    def _snapshot(self):
        context = self.context
        subject = {"status": "OBSERVED",
                   "credentials": {"Uid": context["uid"], "Gid": context["gid"],
                                   "Groups": context["groups"], "CapEff": context["cap_eff"],
                                   "Seccomp": context["seccomp"],
                                   "Seccomp_filters": context["seccomp_filters"],
                                   "NoNewPrivs": context["no_new_privs"]},
                   "selinux": {"value": context["selinux_context"]},
                   "namespaces": {name: {"value": value}
                                  for name, value in context["namespaces"].items()}}
        return {"schema": SCHEMA, "kind": "device", "id": "device-1", "serial": "emulator-5554",
                "boot_consistency": "SAME_BOOT",
                "device": {"boot_id_after": {"value": "boot-one"},
                           "properties": {"ro.product.cpu.abilist": {"value": "x86_64,x86"}}},
                "objects": [{"path": "/dev/null", "presence": "PRESENT", "kind": "char"},
                            {"path": "/dev/doesnotexist", "presence": "PRESENT", "kind": "char"}],
                "subjects": [subject, subject]}

    def _write_inputs(self):
        write_json(self.catalog_path, {"schema": SCHEMA, "kind": "probe_catalog",
                                       "specs": self.specs})
        write_json(self.snapshot_path, self.snapshot)
        write_json(self.prediction_path, {
            "schema": SCHEMA, "kind": "prediction", "id": "fixture-prediction",
            "snapshot_id": self.snapshot["id"],
            "catalog_sha256": digest(self.catalog_path),
            "snapshot_sha256": digest(self.snapshot_path),
            "predictions": [{"probe_id": spec["id"], "state": "UNKNOWN"} for spec in self.specs],
        })

    def _run(self, *, allow=True):
        return run_shell_probes(self.snapshot_path, self.catalog_path, self.prediction_path,
                                self.runner, self.output,
                                serial="emulator-5554", allow_unverified_build=allow,
                                confirmed_preconditions=[spec["id"] for spec in self.specs],
                                transport_factory=self.transport, allow_host_runner=True)

    def test_runner_records_real_credentials_and_target_errno(self):
        self.assertEqual(self.build["runner_abi"], "x86_64")
        output = subprocess.run([str(self.runner), "missing", "openat", "/dev/doesnotexist",
                                 "read", "1", "3"], capture_output=True, check=True, text=True)
        context, result = map(json.loads, output.stdout.splitlines())
        self.assertEqual(context["uid"][1], self.context["uid"][1])
        self.assertEqual(result["raw_return"], -1)
        self.assertEqual(result["errno"], 2)
        forbidden = subprocess.run([str(self.runner), "bad", "openat", "/dev/../etc/passwd",
                                    "read", "1", "3"], capture_output=True)
        self.assertEqual(forbidden.returncode, 64)
        self.assertEqual(forbidden.stdout, b"")
        if Path("/dev/fd").is_symlink():
            no_follow = subprocess.run([str(self.runner), "symlink", "openat", "/dev/fd/0",
                                        "read", "1", "3"], capture_output=True, check=True, text=True)
            result = json.loads(no_follow.stdout.splitlines()[1])
            self.assertEqual(result["raw_return"], -1)
            self.assertIn(result["errno"], {20, 40})  # ENOTDIR or ELOOP

    @unittest.skipUnless(sys.platform.startswith("linux"), "GNU linker wrapping is required")
    def test_runner_timeout_covers_device_close(self):
        shim = self.root / "slow-close.c"
        shim.write_text("""
#include <fcntl.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>
int __real_close(int fd);
int __wrap_close(int fd) {
    struct stat details;
    if (fstat(fd, &details) == 0 && S_ISCHR(details.st_mode)) {
        const char *marker = getenv("GKI_CLOSE_MARKER");
        if (marker) {
            int marker_fd = open(marker, O_WRONLY | O_CREAT | O_EXCL, 0600);
            if (marker_fd >= 0) __real_close(marker_fd);
        }
        sleep(3);
    }
    return __real_close(fd);
}
""")
        runner = self.root / "slow-close-runner"
        source = importlib.resources.files("gki_surface").joinpath("probe_runner.c")
        subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                        str(source), str(shim), "-Wl,--wrap=close", "-o", str(runner)],
                       capture_output=True, check=True, timeout=30)
        marker = self.root / "device-close-started"
        environment = os.environ.copy()
        environment["GKI_CLOSE_MARKER"] = str(marker)
        started = time.monotonic()
        completed = subprocess.run([str(runner), "slow-close", "openat", "/dev/null",
                                    "read", "1", "1"], capture_output=True, timeout=3,
                                   env=environment)
        self.assertEqual(completed.returncode, 124)
        self.assertTrue(marker.is_file())
        self.assertLess(time.monotonic() - started, 2.5)
        self.assertNotIn(b'"type":"result"', completed.stdout)

    def test_catalog_requires_evidence_preconditions_and_safe_operation(self):
        validate_spec(self.specs[0])
        invalid = open_spec(path="/dev/../etc/passwd")
        with self.assertRaisesRegex(ValueError, "normalized child"):
            validate_spec(invalid)
        invalid = open_spec()
        invalid["evidence"] = [{"kind": "UAPI", "reference": "openat"}]
        with self.assertRaisesRegex(ValueError, "normal-use"):
            validate_spec(invalid)
        invalid = open_spec()
        invalid["operation"]["kind"] = "ioctl"
        with self.assertRaisesRegex(ValueError, "Unsupported probe operation"):
            validate_spec(invalid)
        invalid = open_spec()
        invalid["subject"] = "RADIO_SERVICE"
        with self.assertRaisesRegex(ValueError, "service_name"):
            validate_spec(invalid)
        self.specs.append(open_spec())
        self._write_inputs()
        with self.assertRaisesRegex(ValueError, "Duplicate probe ID"):
            read_catalog(self.catalog_path)

    def test_shell_run_preserves_success_failure_context_and_raw_evidence(self):
        self.specs.append(open_spec("stale-node", "/dev/doesnotexist"))
        self._write_inputs()
        run = self._run()
        self.assertEqual(run["status"], "COMPLETE")
        self.assertEqual(run["build_match"], "UNKNOWN")
        self.assertTrue(run["build_match_override"])
        self.assertEqual(run["summary"], {"SUCCESS": 2, "FAILURE": 1, "TIMEOUT": 0,
                                          "SKIPPED": 0, "TOOL_ERROR": 0})
        rows = {row["probe_id"]: row for row in run["observations"]}
        self.assertEqual(rows["null-open"]["subject_match"], "MATCHED")
        self.assertGreater(rows["self-pid"]["result"]["raw_return"], 0)
        self.assertEqual(rows["stale-node"]["result"]["errno"], 2)
        self.assertEqual(rows["stale-node"]["reason"], "OPERATION_ERRNO")
        self.assertEqual(read_json(self.output / "run.json", "probe_run"), run)
        self.assertEqual(len(run["commands"]), 8)
        self.assertEqual(run["commands"][-1]["key"], "remove_runner")

    def test_unverified_build_skips_without_adb_or_deployment(self):
        run = self._run(allow=False)
        self.assertEqual(run["status"], "PARTIAL")
        self.assertEqual(run["commands"], [])
        self.assertTrue(all(row["reason"] == "BUILD_MATCH_UNVERIFIED"
                            for row in run["observations"]))

    def test_changed_snapshot_rejects_frozen_prediction_before_adb(self):
        self.snapshot["id"] = "different-snapshot"
        write_json(self.snapshot_path, self.snapshot)
        with self.assertRaisesRegex(ValueError, "provenance"):
            self._run()
        self.assertFalse(self.output.exists())

    def test_host_linker_binary_is_rejected_for_android_deployment(self):
        if self.build["elf_interpreter"] is None:
            self.skipTest("Host compiler produced a static ELF")
        self.assertNotIn(self.build["elf_interpreter"],
                         {"/system/bin/linker", "/system/bin/linker64"})
        with self.assertRaisesRegex(ValueError, "non-Android ELF interpreter"):
            run_shell_probes(self.snapshot_path, self.catalog_path, self.prediction_path,
                             self.runner, self.output, serial="emulator-5554",
                             transport_factory=self.transport)
        self.assertFalse(self.output.exists())

    def test_declared_preconditions_and_state_changes_need_attestation(self):
        self.specs[0]["state_changes"] = ["A selected driver may update device state on open"]
        self._write_inputs()
        run = run_shell_probes(self.snapshot_path, self.catalog_path, self.prediction_path,
                               self.runner, self.output,
                               serial="emulator-5554", allow_unverified_build=True,
                               confirmed_preconditions=["self-pid"],
                               transport_factory=self.transport, allow_host_runner=True)
        self.assertEqual(run["observations"][0]["reason"], "PRECONDITION_UNCONFIRMED")
        self.assertEqual(run["observations"][1]["status"], "SUCCESS")
        self.output = self.root / "state-not-accepted"
        run = run_shell_probes(self.snapshot_path, self.catalog_path, self.prediction_path,
                               self.runner, self.output,
                               serial="emulator-5554", allow_unverified_build=True,
                               confirmed_preconditions=["null-open", "self-pid"],
                               transport_factory=self.transport, allow_host_runner=True)
        self.assertEqual(run["observations"][0]["reason"], "STATE_CHANGE_UNACCEPTED")
        self.output = self.root / "state-accepted"
        run = run_shell_probes(self.snapshot_path, self.catalog_path, self.prediction_path,
                               self.runner, self.output,
                               serial="emulator-5554", allow_unverified_build=True,
                               confirmed_preconditions=["null-open", "self-pid"],
                               accepted_state_changes=["null-open"],
                               transport_factory=self.transport, allow_host_runner=True)
        self.assertEqual(run["observations"][0]["status"], "SUCCESS")
        self.assertEqual(run["accepted_state_changes"], ["null-open"])

    def test_service_probe_without_actual_context_keeps_run_partial(self):
        self.specs[0]["subject"] = "SYSTEM_SERVICE"
        self.specs[0]["service_name"] = "system_server"
        self._write_inputs()
        run = self._run()
        self.assertEqual(run["observations"][0]["reason"], "NO_TEST_CONTEXT")
        self.assertEqual(run["observations"][1]["status"], "SUCCESS")
        self.assertEqual(run["status"], "PARTIAL")

    def test_matching_build_runs_without_override_and_mismatch_stays_skipped(self):
        build_id = vmlinux_build_id(self.runner)
        if build_id is None:
            self.skipTest("Host linker omitted a GNU build ID")
        build_path = self.root / "build.json"
        write_json(build_path, {"schema": SCHEMA, "kind": "build",
                                "artifacts": [{"path": "/old/vmlinux", "sha256": digest(self.runner)}]})
        self.snapshot["device"]["kernel_build_id"] = {"status": "OBSERVED", "value": build_id}
        self._write_inputs()
        run = run_shell_probes(self.snapshot_path, self.catalog_path, self.prediction_path,
                               self.runner, self.output, serial="emulator-5554",
                               build_path=build_path, vmlinux_path=self.runner,
                               confirmed_preconditions=[spec["id"] for spec in self.specs],
                               transport_factory=self.transport, allow_host_runner=True)
        self.assertEqual(run["build_match"], "MATCHED")
        self.assertEqual(run["summary"]["SUCCESS"], 2)
        self.output = self.root / "mismatch"
        self.snapshot["device"]["kernel_build_id"]["value"] = "ab" * 20
        self._write_inputs()
        run = run_shell_probes(self.snapshot_path, self.catalog_path, self.prediction_path,
                               self.runner, self.output, serial="emulator-5554",
                               build_path=build_path, vmlinux_path=self.runner,
                               allow_unverified_build=True,
                               confirmed_preconditions=[spec["id"] for spec in self.specs],
                               transport_factory=self.transport, allow_host_runner=True)
        self.assertEqual(run["build_match"], "MISMATCH")
        self.assertEqual(run["commands"], [])
        self.assertTrue(all(row["reason"] == "BUILD_MISMATCH" for row in run["observations"]))

    def test_context_mismatch_and_boot_change_are_visible(self):
        self.snapshot["subjects"][0]["credentials"]["Uid"] = [0, 0, 0, 0]
        self._write_inputs()
        run = self._run()
        self.assertEqual(run["observations"][0]["subject_match"], "MISMATCH")
        self.assertEqual(run["status"], "PARTIAL")
        self.assertIn("PROBE_SUBJECT_UNVERIFIED", [item["reason"] for item in run["diagnostics"]])
        self.output = self.root / "boot-changed"
        self.snapshot["device"]["boot_id_after"]["value"] = "old-boot"
        self._write_inputs()
        run = self._run()
        self.assertEqual(run["summary"]["SKIPPED"], 2)
        self.assertIn("STATE_CHANGED", [item["reason"] for item in run["diagnostics"]])

    def test_timeout_and_deployment_failure_are_not_target_denials(self):
        self.transport.timeout_result = True
        run = self._run()
        self.assertEqual(run["summary"]["TIMEOUT"], 2)
        self.assertEqual(run["summary"]["FAILURE"], 0)
        self.output = self.root / "deploy-failed"
        self.transport.timeout_result = False
        self.transport.deployment_failure = True
        run = self._run()
        self.assertEqual(run["summary"]["TOOL_ERROR"], 2)
        self.assertIn("RUNNER_DEPLOY_FAILED", [item["reason"] for item in run["diagnostics"]])


if __name__ == "__main__":
    unittest.main()

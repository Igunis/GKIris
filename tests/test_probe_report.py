import csv
import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from gki_surface.model import SCHEMA, digest, read_json, write_json
from gki_surface.build_match import verify_build_match, vmlinux_build_id
from gki_surface.evidence_attach import attach_probe_report
from gki_surface.probe import build_runner
from gki_surface.probe_report import write_report


class ProbeReportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.catalog_path = self.root / "catalog.json"
        self.snapshot_path = self.root / "snapshot.json"
        self.run_path = self.root / "run.json"
        self.analysis_path = self.root / "analysis.json"
        self.prediction_path = self.root / "prediction.json"
        self.output = self.root / "report"
        self.catalog = {
            "schema": SCHEMA, "kind": "probe_catalog",
            "specs": [{
                "id": "null-open", "version": "1", "purpose": "Inspect <script>alert(1)</script>",
                "subject": "ADB_SHELL", "abis": ["x86_64"],
                "operation": {"kind": "openat", "path": "/dev/null", "mode": "read", "nonblocking": True},
                "evidence": [{"kind": "SOURCE", "reference": "drivers/char/mem.c:null_fops"},
                             {"kind": "NORMAL_USE", "reference": "ordinary /dev/null read"}],
                "preconditions": ["node present"], "success": "OPEN_SUCCEEDED",
                "cleanup": "close fd", "state_changes": [], "timeout_seconds": 3,
                "target_id": "0123456789abcdef01234567",
            }],
        }
        self.snapshot = {
            "schema": SCHEMA, "kind": "device", "id": "snapshot-one", "serial": "emulator-5554",
            "objects": [{"path": "/dev/null", "presence": "PRESENT", "kind": "char",
                         "permissions_octal": "0o666"}],
        }
        self.analysis = {
            "schema": SCHEMA, "kind": "analysis",
            "interfaces": [{"id": "0123456789abcdef01234567", "family": "fops", "operation": "open",
                            "source": {"path": "drivers/char/mem.c", "line": 664},
                            "build": {"state": "COMPILED"},
                            "registration_state": "CONDITIONAL", "configs": ["DEVMEM"]}],
            "syscalls": [],
        }
        write_json(self.catalog_path, self.catalog)
        write_json(self.snapshot_path, self.snapshot)
        write_json(self.analysis_path, self.analysis)
        raw = self.root / "raw"
        raw.mkdir()
        self.stdout_path = raw / "00001.stdout"
        self.stderr_path = raw / "00001.stderr"
        self.stdout_path.write_bytes(b'probe context and result\n')
        self.stderr_path.write_bytes(b'')
        self.run = {
            "schema": SCHEMA, "kind": "probe_run", "id": "run-one", "status": "COMPLETE",
            "catalog_sha256": digest(self.catalog_path),
            "snapshot_sha256": digest(self.snapshot_path),
            "snapshot_id": "snapshot-one", "serial": "emulator-5554",
            "build_match": "UNKNOWN",
            "observations": [{"probe_id": "null-open", "status": "SUCCESS",
                              "subject_match": "MATCHED", "command_id": "command-00001",
                              "result": {"raw_return": 3, "errno": 0, "cleanup_errno": 0}}],
            "commands": [{"id": "command-00001", "key": "probe:null-open", "status": "OK",
                          "stdout": {"path": "raw/00001.stdout", "sha256": digest(self.stdout_path),
                                     "size": self.stdout_path.stat().st_size},
                          "stderr": {"path": "raw/00001.stderr", "sha256": digest(self.stderr_path),
                                     "size": 0}}],
        }
        write_json(self.run_path, self.run)
        write_json(self.prediction_path, {
            "schema": SCHEMA, "kind": "prediction",
            "catalog_sha256": digest(self.catalog_path),
            "snapshot_sha256": digest(self.snapshot_path),
            "predictions": [{"probe_id": "null-open", "state": "DENY_IN_MODEL",
                             "reasons": ["synthetic fixture"]}],
        })

    def matched_build(self):
        if not shutil.which("cc"):
            self.skipTest("Host C compiler is unavailable")
        vmlinux = self.root / "vmlinux"
        build_runner("cc", vmlinux)
        system_map = self.root / "System.map"
        system_map.write_text("1234 T null_open\n1234 T __arm64_sys_getpid\n")
        config_path = self.root / ".config"
        config_path.write_text("CONFIG_TEST=y\n")
        compdb_path = self.root / "compile_commands.json"
        compdb_path.write_text("[]\n")
        config = {"path": str(config_path), "sha256": digest(config_path)}
        compdb = {"path": str(compdb_path), "sha256": digest(compdb_path)}
        artifacts = [{"path": str(vmlinux), "sha256": digest(vmlinux), "exists": True},
                     {"path": str(system_map), "sha256": digest(system_map), "exists": True}]
        build_path = self.root / "build.json"
        write_json(build_path, {"schema": SCHEMA, "kind": "build",
            "source_root": str(self.root), "target": "synthetic",
            "config": config, "compile_database": compdb, "artifacts": artifacts})
        self.evidence_path = self.root / "build-evidence.json"
        self.evidence_path.write_text(json.dumps({
            "format": "gki-surface/ast-merge-build-evidence", "version": 1,
            "source_root": str(self.root), "target": "synthetic",
            "invocation": {"exit_code": 0}, "config": config, "compile_database": compdb,
            "artifacts": [{"path": item["path"], "sha256": item["sha256"]}
                          for item in artifacts]}))
        self.snapshot["device"] = {"kernel_build_id": {"status": "OBSERVED",
            "value": vmlinux_build_id(vmlinux), "command_id": "command-00003"}}
        write_json(self.snapshot_path, self.snapshot)
        self.run["snapshot_sha256"] = digest(self.snapshot_path)
        self.run["build_match_evidence"] = verify_build_match(build_path, vmlinux, self.snapshot)
        self.run["build_match"] = self.run["build_match_evidence"]["state"]
        write_json(self.run_path, self.run)
        prediction = read_json(self.prediction_path, "prediction")
        prediction["snapshot_sha256"] = digest(self.snapshot_path)
        write_json(self.prediction_path, prediction)
        return build_path, vmlinux

    def test_join_keeps_evidence_axes_and_escapes_html(self):
        report = write_report(self.catalog_path, self.snapshot_path, self.run_path, self.output,
                              analysis_path=self.analysis_path, prediction_path=self.prediction_path)
        row = report["rows"][0]
        self.assertEqual(row["static_mapping"], "LINKED")
        self.assertEqual(row["static_evidence"]["source_build_state"], "COMPILED")
        self.assertEqual(row["binary_inclusion"], "UNKNOWN")
        self.assertEqual(row["runtime_presence"], "PRESENT")
        self.assertEqual(row["comparison"], "DISAGREEMENT_CANDIDATE")
        self.assertEqual(row["raw_evidence"]["state"], "VERIFIED")
        self.assertEqual(row["command"]["id"], "command-00001")
        self.assertEqual(read_json(self.output / "report.json", "probe_report"), report)
        with (self.output / "report.csv").open(newline="", encoding="utf-8") as stream:
            csv_row = next(csv.DictReader(stream))
            self.assertEqual(csv_row["observation"], "SUCCESS")
            self.assertEqual(csv_row["raw_evidence"], "VERIFIED")
        document = (self.output / "report.html").read_text()
        self.assertIn("&lt;script&gt;", document)
        self.assertNotIn("<script>", document)

    def test_report_is_recomputed_before_attachment(self):
        self.run["prediction_sha256"] = digest(self.prediction_path)
        write_json(self.run_path, self.run)
        report = write_report(self.catalog_path, self.snapshot_path, self.run_path, self.output,
                              analysis_path=self.analysis_path, prediction_path=self.prediction_path)
        analysis = copy.deepcopy(self.analysis)
        analysis["summary"] = {}
        attached = attach_probe_report(analysis, self.analysis_path, report,
                                       self.output / "report.json", self.run_path)
        self.assertEqual(attached["interfaces"][0]["runtime_observations"][0]["state"],
                         "OBSERVATION_NOT_ATTRIBUTED_TO_CANDIDATE")
        report["rows"][0]["runtime_presence"] = "ABSENT"
        with self.assertRaisesRegex(ValueError, "differs from recomputed"):
            attach_probe_report(copy.deepcopy(analysis), self.analysis_path, report,
                                self.output / "report.json", self.run_path)

    def test_matched_running_build_and_attested_handler_symbol(self):
        build_path, vmlinux = self.matched_build()
        self.assertEqual(self.run["build_match"], "MATCHED")
        evidence_path = self.evidence_path
        linkage_path = self.root / "linkage.json"
        system_map = self.root / "System.map"
        write_json(linkage_path, {"schema": SCHEMA, "kind": "linkage",
            "inputs": {"analysis": {"sha256": digest(self.analysis_path)},
                       "build": {"sha256": digest(build_path)},
                       "build_evidence": {"path": str(evidence_path),
                                          "sha256": digest(evidence_path),
                                          "state": "BUILD_INVOCATION_AND_INPUT_HASHES_MATCHED"}},
            "interface_links": [{"interface_id": "0123456789abcdef01234567",
                "membership_state": "BUILTIN_COMPILE_CONTEXT", "build_status": "BUILTIN_LINKED",
                "handler": "null_open",
                "builtin_handler_symbol": {"state": "SYSTEM_MAP_SYMBOL_FOUND",
                                           "symbol": {"name": "null_open"},
                                           "system_map": {"path": str(system_map),
                                                          "sha256": digest(system_map)}}}]} )
        report = write_report(self.catalog_path, self.snapshot_path, self.run_path,
                              self.output, analysis_path=self.analysis_path,
                              prediction_path=self.prediction_path, build_path=build_path,
                              vmlinux_path=vmlinux, linkage_path=linkage_path)
        self.assertEqual(report["rows"][0]["binary_inclusion"],
                         "HANDLER_SYMBOL_IN_RUNNING_BINARY")
        self.assertEqual(report["summary"]["binary_inclusion"],
                         {"HANDLER_SYMBOL_IN_RUNNING_BINARY": 1})
        self.run["status"] = "PARTIAL"
        self.run["diagnostics"] = [{"reason": "STATE_CHANGED"}]
        write_json(self.run_path, self.run)
        changed = write_report(self.catalog_path, self.snapshot_path, self.run_path,
                               self.root / "changed-report", analysis_path=self.analysis_path,
                               build_path=build_path, vmlinux_path=vmlinux,
                               linkage_path=linkage_path)
        self.assertEqual(changed["rows"][0]["binary_inclusion"], "UNKNOWN")
        system_map.write_text("1234 T other_open\n")
        with self.assertRaisesRegex(ValueError, "linkage provenance"):
            write_report(self.catalog_path, self.snapshot_path, self.run_path,
                         self.root / "stale-report", analysis_path=self.analysis_path,
                         build_path=build_path, vmlinux_path=vmlinux,
                         linkage_path=linkage_path)
        system_map.write_text("1234 T null_open\n1234 T __arm64_sys_getpid\n")
        evidence = json.loads(evidence_path.read_text())
        evidence["invocation"]["exit_code"] = 1
        evidence_path.write_text(json.dumps(evidence))
        linkage = read_json(linkage_path, "linkage")
        linkage["inputs"]["build_evidence"]["sha256"] = digest(evidence_path)
        write_json(linkage_path, linkage)
        with self.assertRaisesRegex(ValueError, "Build attestation metadata"):
            write_report(self.catalog_path, self.snapshot_path, self.run_path,
                         self.root / "false-attestation", analysis_path=self.analysis_path,
                         build_path=build_path, vmlinux_path=vmlinux,
                         linkage_path=linkage_path)

    def test_matched_running_build_and_verified_syscall_slot(self):
        build_path, vmlinux = self.matched_build()
        self.catalog["specs"][0]["operation"] = {"kind": "getpid"}
        self.catalog["specs"][0]["success"] = "PID_POSITIVE"
        self.catalog["specs"][0]["abis"] = ["arm64-v8a"]
        write_json(self.catalog_path, self.catalog)
        self.run["catalog_sha256"] = digest(self.catalog_path)
        self.run["runner_abi"] = "arm64-v8a"
        write_json(self.run_path, self.run)
        prediction = read_json(self.prediction_path, "prediction")
        prediction["catalog_sha256"] = digest(self.catalog_path)
        write_json(self.prediction_path, prediction)
        self.analysis["interfaces"] = []
        self.analysis["syscalls"] = [{"id": "0123456789abcdef01234567",
            "entry": "__arm64_sys_getpid", "abi": "native", "source": {"path": "table.h"}}]
        write_json(self.analysis_path, self.analysis)
        system_map = self.root / "System.map"
        syscall_link_path = self.root / "syscall-link.json"
        write_json(syscall_link_path, {"schema": SCHEMA, "kind": "syscall-link",
            "inputs": {"analysis": {"sha256": digest(self.analysis_path)},
                       "build": {"sha256": digest(build_path)},
                       "vmlinux": {"sha256": digest(vmlinux)},
                       "system_map": {"path": str(system_map), "sha256": digest(system_map)}},
            "slots": [{"abi": "native", "number": 172, "target_symbol": "__arm64_sys_getpid",
                "target_address": "0x1234", "state": "ELF_TABLE_TARGET_CONFIRMED",
                "analysis_number_declarations": [{"id": "0123456789abcdef01234567",
                                                  "entry_matches_target": True}]}]})
        report = write_report(self.catalog_path, self.snapshot_path, self.run_path,
                              self.output, analysis_path=self.analysis_path,
                              build_path=build_path, vmlinux_path=vmlinux,
                              syscall_link_path=syscall_link_path)
        self.assertEqual(report["rows"][0]["binary_inclusion"],
                         "SYSCALL_SLOT_IN_RUNNING_BINARY")
        self.run["runner_abi"] = "armeabi-v7a"
        write_json(self.run_path, self.run)
        other_abi = write_report(self.catalog_path, self.snapshot_path, self.run_path,
                                 self.root / "wrong-abi", analysis_path=self.analysis_path,
                                 build_path=build_path, vmlinux_path=vmlinux,
                                 syscall_link_path=syscall_link_path)
        self.assertEqual(other_abi["rows"][0]["binary_inclusion"], "UNKNOWN")

    def test_provenance_mismatch_fails_before_output(self):
        self.snapshot["id"] = "other"
        write_json(self.snapshot_path, self.snapshot)
        with self.assertRaisesRegex(ValueError, "provenance"):
            write_report(self.catalog_path, self.snapshot_path, self.run_path, self.output)
        self.assertFalse(self.output.exists())

    def test_run_frozen_prediction_hash_rejects_later_rewrite(self):
        self.run["prediction_sha256"] = digest(self.prediction_path)
        write_json(self.run_path, self.run)
        prediction = read_json(self.prediction_path, "prediction")
        prediction["predictions"][0]["state"] = "ALLOW_IN_MODEL"
        write_json(self.prediction_path, prediction)
        with self.assertRaisesRegex(ValueError, "Prediction provenance"):
            write_report(self.catalog_path, self.snapshot_path, self.run_path, self.output,
                         prediction_path=self.prediction_path)

    def test_unlinked_static_and_missing_prediction_are_unknown(self):
        report = write_report(self.catalog_path, self.snapshot_path, self.run_path, self.output)
        row = report["rows"][0]
        self.assertEqual(row["static_mapping"], "UNKNOWN")
        self.assertEqual(row["access_prediction"]["state"], "UNKNOWN")
        self.assertEqual(row["comparison"], "UNCOMPARABLE")

    def test_wrong_static_operation_cannot_be_reported_as_linked(self):
        self.analysis["interfaces"][0]["operation"] = "read"
        write_json(self.analysis_path, self.analysis)
        report = write_report(self.catalog_path, self.snapshot_path, self.run_path, self.output,
                              analysis_path=self.analysis_path)
        self.assertEqual(report["rows"][0]["static_mapping"], "INCOMPATIBLE")

    def test_only_access_denial_errno_is_compared_with_access_model(self):
        cases = [
            ("DENY_IN_MODEL", "FAILURE", 13, "AGREES_WITH_MODEL"),
            ("DENY_IN_MODEL", "FAILURE", 16, "UNCOMPARABLE_FAILURE_ERRNO"),
            ("ALLOW_IN_MODEL", "FAILURE", 1, "DISAGREEMENT_CANDIDATE"),
            ("ALLOW_IN_MODEL", "FAILURE", 2, "UNCOMPARABLE_FAILURE_ERRNO"),
            ("ALLOW_IN_MODEL", "SUCCESS", 0, "AGREES_WITH_MODEL"),
            ("DENY_IN_MODEL", "SUCCESS", 0, "DISAGREEMENT_CANDIDATE"),
        ]
        for number, (predicted, observed, actual_errno, expected) in enumerate(cases):
            with self.subTest(predicted=predicted, observed=observed, actual_errno=actual_errno):
                prediction = read_json(self.prediction_path, "prediction")
                prediction["predictions"][0]["state"] = predicted
                write_json(self.prediction_path, prediction)
                self.run["observations"][0]["status"] = observed
                self.run["observations"][0]["result"] = {
                    "raw_return": -1 if observed == "FAILURE" else 3,
                    "errno": actual_errno, "cleanup_errno": 0,
                }
                write_json(self.run_path, self.run)
                report = write_report(self.catalog_path, self.snapshot_path, self.run_path,
                                      self.root / f"report-{number}", prediction_path=self.prediction_path)
                self.assertEqual(report["rows"][0]["comparison"], expected)
                self.assertEqual(report["summary"]["disagreement_candidates"],
                                 int(expected == "DISAGREEMENT_CANDIDATE"))

    def test_boot_change_prevents_model_comparison(self):
        self.run["status"] = "PARTIAL"
        self.run["diagnostics"] = [{"reason": "STATE_CHANGED", "command_id": "command-00002"}]
        write_json(self.run_path, self.run)
        report = write_report(self.catalog_path, self.snapshot_path, self.run_path, self.output,
                              prediction_path=self.prediction_path)
        self.assertEqual(report["rows"][0]["comparison"], "UNCOMPARABLE_STATE_CHANGED")
        self.assertEqual(report["summary"]["disagreement_candidates"], 0)

    def test_changed_or_missing_raw_output_cannot_support_comparison(self):
        for state in ("MISMATCH", "MISSING"):
            with self.subTest(state=state):
                if state == "MISMATCH":
                    self.stdout_path.write_bytes(b'changed after probe')
                else:
                    self.stdout_path.unlink()
                report = write_report(self.catalog_path, self.snapshot_path, self.run_path,
                                      self.root / f"report-{state}", prediction_path=self.prediction_path)
                self.assertEqual(report["rows"][0]["raw_evidence"]["state"], state)
                self.assertEqual(report["rows"][0]["comparison"], "UNCOMPARABLE_RAW_EVIDENCE")
                self.assertEqual(report["summary"]["disagreement_candidates"], 0)

    def test_raw_path_cannot_escape_run_directory(self):
        self.run["commands"][0]["stdout"]["path"] = "../outside"
        write_json(self.run_path, self.run)
        report = write_report(self.catalog_path, self.snapshot_path, self.run_path, self.output,
                              prediction_path=self.prediction_path)
        self.assertEqual(report["rows"][0]["raw_evidence"]["state"], "INVALID_PATH")
        self.assertEqual(report["rows"][0]["comparison"], "UNCOMPARABLE_RAW_EVIDENCE")

    def test_other_command_output_cannot_support_probe_observation(self):
        self.run["commands"][0]["key"] = "push_runner"
        write_json(self.run_path, self.run)
        report = write_report(self.catalog_path, self.snapshot_path, self.run_path, self.output,
                              prediction_path=self.prediction_path)
        self.assertEqual(report["rows"][0]["raw_evidence"]["state"], "COMMAND_MISMATCH")
        self.assertEqual(report["rows"][0]["comparison"], "UNCOMPARABLE_RAW_EVIDENCE")


if __name__ == "__main__":
    unittest.main()

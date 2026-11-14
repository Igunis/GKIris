import csv
import json
import tempfile
import unittest
from pathlib import Path

from gki_surface.model import SCHEMA, digest, read_json, write_json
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

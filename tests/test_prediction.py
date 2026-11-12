import tempfile
import unittest
from pathlib import Path

from gki_surface.model import SCHEMA, read_json, write_json
from gki_surface.prediction import predict_catalog, write_prediction


def selected_open():
    return {
        "id": "null-open", "version": "1", "purpose": "Selected direct open",
        "subject": "ADB_SHELL", "abis": ["x86_64"],
        "operation": {"kind": "openat", "path": "/dev/null", "mode": "read", "nonblocking": True},
        "evidence": [{"kind": "UAPI", "reference": "openat(2)"},
                     {"kind": "NORMAL_USE", "reference": "ordinary /dev/null read"}],
        "preconditions": ["node present"], "success": "OPEN_SUCCEEDED",
        "cleanup": "close fd", "state_changes": [], "timeout_seconds": 3,
    }


class PredictionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.catalog_path = self.root / "catalog.json"
        self.snapshot_path = self.root / "snapshot.json"
        self.spec = selected_open()
        credentials = {"Uid": [2000] * 4, "Gid": [2000] * 4,
                       "Groups": [2000], "CapEff": "0000000000000000", "Seccomp": "0"}
        subject = {"status": "OBSERVED", "credentials": credentials,
                   "selinux": {"value": "u:r:shell:s0"}, "namespaces": {}}
        self.snapshot = {
            "schema": SCHEMA, "kind": "device", "id": "device-one", "serial": "emulator-5554",
            "boot_consistency": "SAME_BOOT",
            "device": {"selinux_enforcement_before": {"value": "Permissive"},
                       "selinux_enforcement_after": {"value": "Permissive"}},
            "subjects": [subject, subject],
            "path_ancestors": [{"path": "/", "presence": "PRESENT", "kind": "directory",
                                "permissions_octal": "0o700", "uid": 2000, "gid": 2000}],
            "objects": [{"path": "/dev", "presence": "PRESENT", "kind": "directory",
                         "permissions_octal": "0o700", "uid": 2000, "gid": 2000},
                        {"path": "/dev/null", "presence": "PRESENT", "kind": "char",
                         "permissions_octal": "0o600", "uid": 2000, "gid": 2000}],
        }
        self._write()

    def _write(self):
        write_json(self.catalog_path, {"schema": SCHEMA, "kind": "probe_catalog",
                                       "specs": [self.spec]})
        write_json(self.snapshot_path, self.snapshot)

    def _state(self):
        self._write()
        return predict_catalog(self.catalog_path, self.snapshot_path)["predictions"][0]

    def test_complete_supported_conditions_allow_within_model(self):
        row = self._state()
        self.assertEqual(row["state"], "ALLOW_IN_MODEL")
        self.assertEqual(row["components"]["dac"]["state"], "ALLOW")
        self.assertEqual(row["subject_evidence"], "ADB_COLLECTOR_SAMPLE")

    def test_owner_mode_denial_remains_proved_with_unknown_selinux_filter(self):
        self.snapshot["objects"][1]["permissions_octal"] = "0o000"
        self.snapshot["device"]["selinux_enforcement_before"]["value"] = "Enforcing"
        self.snapshot["device"]["selinux_enforcement_after"]["value"] = "Enforcing"
        self.snapshot["subjects"][0]["credentials"]["Seccomp"] = "2"
        row = self._state()
        self.assertEqual(row["state"], "DENY_IN_MODEL")
        self.assertIn("DAC_OWNER_MODE_DENIAL", row["reasons"])
        self.assertEqual(row["components"]["selinux"]["state"], "UNKNOWN")

    def test_group_other_mode_and_acl_gap_remain_unknown(self):
        self.snapshot["objects"][1]["uid"] = 0
        self.snapshot["objects"][1]["gid"] = 0
        self.snapshot["objects"][1]["permissions_octal"] = "0o666"
        row = self._state()
        self.assertEqual(row["state"], "UNKNOWN")
        self.assertIn("POSIX_ACL_UNINSPECTED", row["reasons"])
        self.assertTrue(row["components"]["dac"]["checks"][-1]["mode_bits_allow"])

    def test_missing_parent_and_malformed_mode_are_distinct(self):
        self.snapshot["path_ancestors"] = []
        row = self._state()
        self.assertEqual(row["state"], "UNKNOWN")
        self.assertIn("PATH_METADATA_UNAVAILABLE", row["reasons"])
        self.snapshot["path_ancestors"] = [{"path": "/", "presence": "PRESENT", "kind": "directory",
                                            "permissions_octal": "0o700", "uid": 2000, "gid": 2000}]
        self.snapshot["objects"][1]["permissions_octal"] = "invalid"
        row = self._state()
        self.assertEqual(row["state"], "ANALYSIS_ERROR")

    def test_actual_service_and_syscall_outside_model_are_unknown(self):
        self.spec["subject"] = "SYSTEM_SERVICE"
        self.spec["service_name"] = "system_server"
        row = self._state()
        self.assertEqual(row["state"], "UNKNOWN")
        self.assertEqual(row["reasons"], ["NO_ACTUAL_SERVICE_CONTEXT"])
        self.spec["subject"] = "ADB_SHELL"
        del self.spec["service_name"]
        self.spec["operation"] = {"kind": "getpid"}
        self.spec["success"] = "PID_POSITIVE"
        row = self._state()
        self.assertEqual(row["state"], "UNKNOWN")
        self.assertIn("PREDICTION_SUPPORTS_DIRECT_OPEN_ONLY", row["reasons"])

    def test_prediction_is_frozen_separately_from_run(self):
        output = self.root / "prediction.json"
        result = write_prediction(self.catalog_path, self.snapshot_path, output)
        self.assertEqual(read_json(output, "prediction"), result)
        with self.assertRaisesRegex(ValueError, "already exists"):
            write_prediction(self.catalog_path, self.snapshot_path, output)


if __name__ == "__main__":
    unittest.main()

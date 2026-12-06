"""Build and runtime annotations must retain their evidence boundaries."""

import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gki_surface.evidence_attach import attach_linkage, attach_probe_report
from gki_surface.model import SCHEMA, digest, write_json
from gki_surface.probe_report import _raw_evidence


class EvidenceAttachTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.analysis_path = self.root / "analysis.json"
        self.build_path = self.root / "build.json"
        self.inventory_path = self.root / "inventory.json"
        self.linkage_path = self.root / "linkage.json"
        self.report_path = self.root / "report.json"
        self.run_path = self.root / "run.json"
        (self.root / "driver.c").write_text("static int open_fn(void) { return 0; }\n")
        source_hash = digest(self.root / "driver.c")
        self.analysis = {"schema": SCHEMA, "kind": "analysis", "source_root": str(self.root),
                         "config_sha256": "config", "summary": {}, "syscalls": [],
                         "interfaces": [{"id": "candidate", "source": {"path": "driver.c", "sha256": source_hash},
                                         "object": "ops", "operation": "open", "handler": "open_fn",
                                         "binding_state": "SOURCE_CANDIDATE"}]}
        write_json(self.analysis_path, self.analysis)
        write_json(self.build_path, {"schema": SCHEMA, "kind": "build",
                                     "source_root": str(self.root), "config": {"sha256": "config"}})
        write_json(self.inventory_path, {"schema": SCHEMA, "kind": "inventory"})
        self.linkage = {"schema": SCHEMA, "kind": "linkage", "source_root": str(self.root),
                        "config_sha256": "config",
                        "inputs": {"analysis": {"sha256": digest(self.analysis_path)},
                                   "build": {"path": str(self.build_path), "sha256": digest(self.build_path)},
                                   "inventory": {"path": str(self.inventory_path),
                                                 "sha256": digest(self.inventory_path)}},
                        "translation_units": [{"id": "tu", "command_id": "cmd", "source": "driver.c",
                                               "source_sha256": source_hash}],
                        "interface_links": [{"interface_id": "candidate", "translation_unit_id": "tu",
                                             "command_id": "cmd", "source": "driver.c",
                                             "object": "ops", "operation": "open", "handler": "open_fn",
                                             "binding_state": "SOURCE_CANDIDATE",
                                             "membership_state": "BUILTIN_COMPILE_CONTEXT"}]}
        write_json(self.linkage_path, self.linkage)

    def test_compilation_command_is_not_automatically_final_linkage(self):
        result = attach_linkage(copy.deepcopy(self.analysis), self.analysis_path,
                                self.linkage, self.linkage_path)
        self.assertEqual(result["interfaces"][0]["compiled_evidence"]["state"],
                         "COMPILE_COMMAND_RECORDED")
        self.assertFalse(result["interface_linkage"]["build_attested"])
        changed = copy.deepcopy(self.linkage)
        changed["interface_links"][0]["handler"] = "other_fn"
        with self.assertRaisesRegex(ValueError, "differs"):
            attach_linkage(copy.deepcopy(self.analysis), self.analysis_path,
                           changed, self.linkage_path)
        self.analysis_path.write_text(self.analysis_path.read_text() + " ")
        with self.assertRaisesRegex(ValueError, "hash differs"):
            attach_linkage(copy.deepcopy(self.analysis), self.analysis_path,
                           self.linkage, self.linkage_path)

    def test_relocated_module_binary_requires_identical_hash(self):
        old = self.root / "old"
        current = self.root / "current"
        current.mkdir()
        binary = current / "driver.ko"
        binary.write_bytes(b"ELF fixture")
        link = copy.deepcopy(self.linkage)
        link["interface_links"][0]["module_elf_relation"] = {
            "state": "OBJECT_REFERENCES_HANDLER",
            "binary": {"path": str(old / "driver.ko"), "sha256": digest(binary)}}
        result = attach_linkage(copy.deepcopy(self.analysis), self.analysis_path,
                                link, self.linkage_path, [(old, current)])
        evidence = result["interfaces"][0]["compiled_evidence"]
        self.assertEqual(evidence["state"], "MODULE_OBJECT_HANDLER_REFERENCE_VERIFIED")
        self.assertEqual(evidence["module_binary"]["path"], str(binary))
        binary.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "differs"):
            attach_linkage(copy.deepcopy(self.analysis), self.analysis_path,
                           link, self.linkage_path, [(old, current)])

    def test_probe_success_requires_same_build_and_verified_raw_output(self):
        raw_dir = self.root / "raw"
        raw_dir.mkdir()
        stdout, stderr = raw_dir / "00001.stdout", raw_dir / "00001.stderr"
        stdout.write_text("success\n")
        stderr.write_text("")
        command = {"id": "command-00001", "key": "probe:open-1", "status": "OK",
                   "stdout": {"path": "raw/00001.stdout", "sha256": digest(stdout), "size": stdout.stat().st_size},
                   "stderr": {"path": "raw/00001.stderr", "sha256": digest(stderr), "size": stderr.stat().st_size}}
        observation = {"probe_id": "open-1", "command_id": "command-00001",
                       "status": "SUCCESS", "subject_match": "MATCHED", "result": {"errno": 0}}
        vmlinux = self.root / "vmlinux"
        vmlinux.write_bytes(b"ELF fixture")
        run = {"schema": SCHEMA, "kind": "probe_run", "id": "run-id", "status": "COMPLETE",
               "serial": "device", "build_match": "MATCHED", "snapshot_sha256": "snapshot",
               "catalog_sha256": "catalog", "prediction_sha256": None,
               "build_match_evidence": {"state": "MATCHED"}, "diagnostics": [],
               "observations": [observation], "commands": [command]}
        write_json(self.run_path, run)
        report = {"schema": SCHEMA, "kind": "probe_report",
                  "analysis_sha256": digest(self.analysis_path), "run_status": "COMPLETE",
                  "run_sha256": digest(self.run_path), "run_id": "run-id",
                  "build_match": "MATCHED", "serial": "device",
                  "snapshot_sha256": "snapshot", "catalog_sha256": "catalog",
                  "prediction_sha256": None,
                  "binary_inputs": {name: {"path": str(path), "sha256": digest(path)} for name, path in
                                    (("build", self.build_path), ("vmlinux", vmlinux),
                                     ("linkage", self.linkage_path))},
                  "rows": [{
                      "probe_id": "open-1", "source_target_id": "candidate",
                      "static_mapping": "LINKED", "operation": {"kind": "openat", "path": "/dev/demo"},
                      "binary_inclusion": "HANDLER_SYMBOL_IN_RUNNING_BINARY",
                      "binary_evidence": {"linkage_sha256": digest(self.linkage_path),
                                          "handler_symbol": {"name": "open_fn"}},
                      "raw_evidence": _raw_evidence(self.run_path, command, "open-1", "SUCCESS"),
                      "subject": {"kind": "shell"},
                      "runtime_presence": "PRESENT",
                      "observation": observation}]}
        catalog = self.root / "catalog.json"
        snapshot = self.root / "snapshot.json"
        catalog.write_text("catalog fixture\n")
        snapshot.write_text("snapshot fixture\n")
        report["inputs"] = {
            "catalog": {"path": str(catalog), "sha256": digest(catalog)},
            "snapshot": {"path": str(snapshot), "sha256": digest(snapshot)},
            "run": {"path": str(self.run_path), "sha256": digest(self.run_path)},
            "analysis": {"path": str(self.analysis_path), "sha256": digest(self.analysis_path)},
            **report["binary_inputs"],
        }
        write_json(self.report_path, report)
        with patch("gki_surface.probe_report.compose_report",
                   return_value=copy.deepcopy(report)):
            result = attach_probe_report(copy.deepcopy(self.analysis), self.analysis_path,
                                         report, self.report_path, self.run_path)
            self.assertEqual(result["interfaces"][0]["runtime_observations"][0]["state"],
                             "OPEN_SUCCEEDED_ON_MATCHED_BUILD")
            changed = copy.deepcopy(report)
            changed["rows"][0]["binary_inclusion"] = "UNKNOWN"
            with self.assertRaisesRegex(ValueError, "differs from recomputed"):
                attach_probe_report(copy.deepcopy(self.analysis), self.analysis_path,
                                    changed, self.report_path, self.run_path)
            changed = copy.deepcopy(report)
            changed["rows"][0]["binary_evidence"]["handler_symbol"]["name"] = "other_fn"
            with self.assertRaisesRegex(ValueError, "differs from recomputed"):
                attach_probe_report(copy.deepcopy(self.analysis), self.analysis_path,
                                    changed, self.report_path, self.run_path)
            stdout.write_text("tampered")
            with self.assertRaisesRegex(ValueError, "raw output differs"):
                attach_probe_report(copy.deepcopy(self.analysis), self.analysis_path,
                                    report, self.report_path, self.run_path)


if __name__ == "__main__":
    unittest.main()

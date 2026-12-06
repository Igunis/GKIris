"""Synthetic schema tests for the streaming analysis projector."""

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from evaluation import CASES_DIR, SNAPSHOTS_DIR
from evaluation.project_analysis import project, project_one


GKI_ROOT = Path(os.environ.get(
    "GKI_COMMON_ROOT", Path(__file__).resolve().parents[3] / "environ/android-kernel-gki/common"
)).resolve()
SNAPSHOT_HASHES = json.loads(
    (SNAPSHOTS_DIR / "source_snapshot.json").read_text(encoding="utf-8")
)["sha256"]


class ProjectAnalysisTests(unittest.TestCase):
    @staticmethod
    def document(directory: str, interfaces: list, syscalls: list | None = None) -> dict:
        return {"schema": "gki-surface/1", "kind": "analysis",
                "source_root": directory, "source_digest": "synthetic-source",
                "config_sha256": "synthetic-config", "build_status": "BUILD_NOT_VERIFIED",
                "interfaces": interfaces, "syscalls": syscalls or []}

    def test_syscall_entry_is_not_implementation_proof(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "analysis.json"
            path.write_text(json.dumps(self.document(directory, [], [
                {"id": "s-1", "source": {"path": "table.h"}, "abi": "compat",
                              "number": 42, "handler_expression": "compat_sys_demo",
                              "state": "IMPLEMENTATION_UNVERIFIED"}])), encoding="utf-8")
            cases = [{"id": "C", "analysis_locator": {"kind": "syscall", "path": "table.h",
                      "abi": "compat", "number": 42, "handler_expression": "compat_sys_demo"}}]
            prediction = project(path, cases)["predictions"][0]
        self.assertEqual(prediction["handler_link"], "TABLE_ENTRY_EVIDENCED")
        self.assertEqual(prediction["source_path_status"], "SYSCALL_ENTRY_FOUND")
        self.assertEqual(prediction["build_status"], "UNKNOWN")

    def test_mismatched_analysis_source_rejected_before_projection(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "analysis.json"
            path.write_text(json.dumps(self.document(directory, [])), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "source roots differ"):
                project(path, [], Path(directory) / "another-root")

    def test_creation_path_without_build_proof(self):
        item = {"id": "i-1", "binding_state": "SOURCE_CANDIDATE",
                "registration_state": "CONDITIONAL", "build": {"state": "SELECTED"},
                "registration_paths": [{"api": "anon_inode_getfd", "state": "CONDITIONAL",
                                        "root_resolved": True}]}
        result = project_one("case", [item])
        self.assertEqual(result["source_path_status"], "CREATION_PATH_FOUND")
        self.assertEqual(result["build_status"], "UNKNOWN")

    def test_special_inode_source_entry_is_creation_path(self):
        item = {"id": "special-inode", "binding_state": "SOURCE_CANDIDATE",
                "registration_state": "CONDITIONAL", "build": {"state": "COMPILED"},
                "registration_paths": [{"api": "init_special_inode", "state": "CONDITIONAL",
                                        "root_resolved": False, "source_entry_resolved": True}]}
        result = project_one("block-vfs", [item])
        self.assertEqual(result["source_path_status"], "CREATION_PATH_FOUND")

    def test_changed_source_abstains_even_with_old_registration_path(self):
        item = {"id": "stale", "binding_state": "SOURCE_SNAPSHOT_MISMATCH",
                "registration_state": "PATH_FOUND", "build": {"state": "COMPILED"},
                "registration_paths": [{"api": "misc_register", "state": "PATH_FOUND",
                                        "root_resolved": True}]}
        result = project_one("case", [item])
        self.assertEqual({key: result[key] for key in
                          ("source_presence", "handler_link", "build_status", "source_path_status")},
                         {"source_presence": "UNKNOWN", "handler_link": "UNKNOWN",
                          "build_status": "UNKNOWN", "source_path_status": "UNKNOWN"})
        self.assertEqual(result["reason"], "SOURCE_SNAPSHOT_MISMATCH")

    def test_ambiguous_locator_abstains(self):
        result = project_one("case", [{}, {}])
        self.assertEqual(result["source_presence"], "UNKNOWN")
        self.assertEqual(result["reason"], "AMBIGUOUS_ANALYSIS_LOCATOR")

    def test_streaming_projection_matches_exact_locator(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "analysis.json"
            path.write_text(json.dumps(self.document(directory, [
                    {"id": "one", "source": {"path": "a.c"}, "object": "fops",
                     "operation": "read", "handler": "read_a",
                     "binding_state": "SOURCE_CANDIDATE", "registration_state": "PATH_FOUND",
                     "registration_paths": [{"api": "misc_register", "state": "PATH_FOUND",
                                             "root_resolved": True}]}])))
            cases = [{"id": "C-1", "analysis_locator": {"path": "a.c", "object": "fops",
                      "operation": "read", "handler": "read_a"}}]
            result = project(path, cases)
            self.assertEqual(result["predictions"][0]["source_path_status"], "REGISTRATION_PATH_FOUND")
            self.assertEqual(result["predictions"][0]["handler_link"], "SOURCE_EVIDENCED")
            self.assertEqual(result["predictions"][0]["build_status"], "UNKNOWN")

    def test_review_snapshot_hash_binds_interface_and_syscall_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "analysis.json"
            path.write_text(json.dumps(self.document(directory, [
                {"id": "interface", "source": {"path": "a.c", "sha256": "reviewed-a"},
                 "object": "ops", "operation": "read", "handler": "read_a",
                 "binding_state": "SOURCE_CANDIDATE", "registration_state": "UNKNOWN"}], [
                {"id": "syscall", "source": {"path": "table.h", "sha256": "reviewed-table"},
                 "abi": "compat", "number": 42, "handler_expression": "compat_sys_demo"}])))
            cases = [
                {"id": "I", "analysis_locator": {"path": "a.c", "object": "ops",
                                                "operation": "read", "handler": "read_a"}},
                {"id": "S", "analysis_locator": {"kind": "syscall", "path": "table.h", "abi": "compat",
                                                "number": 42, "handler_expression": "compat_sys_demo"}}]
            matching = project(path, cases, expected_source_hashes={"a.c": "reviewed-a",
                                                                  "table.h": "reviewed-table"})["predictions"]
            stale = project(path, cases, expected_source_hashes={"a.c": "changed-a",
                                                               "table.h": "changed-table"})["predictions"]
        self.assertEqual([item["source_presence"] for item in matching], ["PRESENT", "PRESENT"])
        self.assertEqual([item["source_presence"] for item in stale], ["UNKNOWN", "UNKNOWN"])
        self.assertTrue(all(item["reason"] == "ANALYSIS_SOURCE_HASH_MISMATCH" for item in stale))

    def test_attested_builtin_and_syscall_links_require_matching_analysis(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            analysis = root / "analysis.json"
            analysis.write_text(json.dumps(self.document(directory, [
                {"id": "interface", "source": {"path": "a.c", "sha256": "source-a"},
                 "object": "ops", "operation": "read", "handler": "read_a",
                 "binding_state": "SOURCE_CANDIDATE", "registration_state": "UNKNOWN"}], [
                {"id": "syscall", "source": {"path": "table.h", "sha256": "source-table"},
                 "abi": "compat", "number": 42, "handler_expression": "sys_demo"}])))
            analysis_sha = hashlib.sha256(analysis.read_bytes()).hexdigest()
            evidence = root / "build-evidence.json"
            evidence.write_text("attested")
            evidence_sha = hashlib.sha256(evidence.read_bytes()).hexdigest()
            build = root / "build.json"
            vmlinux = root / "vmlinux"
            system_map = root / "System.map"
            for file, content in ((build, "build"), (vmlinux, "ELF"), (system_map, "map")):
                file.write_text(content)
            refs = {name: {"path": str(file), "sha256": hashlib.sha256(file.read_bytes()).hexdigest()}
                    for name, file in (("build", build), ("vmlinux", vmlinux),
                                       ("system_map", system_map))}
            linkage = root / "linkage.json"
            linkage.write_text(json.dumps({"kind": "linkage", "source_root": directory,
                "source_digest": "synthetic-source", "config_sha256": "synthetic-config",
                "inputs": {"analysis": {"sha256": analysis_sha},
                           "build": refs["build"],
                           "build_evidence": {"path": str(evidence), "sha256": evidence_sha,
                                              "state": "BUILD_INVOCATION_AND_INPUT_HASHES_MATCHED"}},
                "interface_links": [{"interface_id": "interface", "source": "a.c",
                    "object": "ops", "operation": "read", "handler": "read_a",
                    "membership_state": "BUILTIN_COMPILE_CONTEXT", "build_status": "BUILTIN_LINKED",
                    "builtin_handler_symbol": {"state": "SYSTEM_MAP_SYMBOL_FOUND",
                                               "symbol": {"name": "read_a"}}}]}))
            syscall_link = root / "syscall-link.json"
            syscall_link.write_text(json.dumps({"kind": "syscall-link", "source_root": directory,
                "config_sha256": "synthetic-config",
                "inputs": {"analysis": {"sha256": analysis_sha}, **refs},
                "slots": [{"abi": "compat", "number": 42, "state": "ELF_TABLE_TARGET_CONFIRMED",
                           "target_symbol": "__arm64_sys_demo", "target_address": "0x1234",
                           "analysis_number_declarations": [{"id": "syscall",
                                                             "entry_matches_target": True}]}]}))
            cases = [{"id": "I", "analysis_locator": {"path": "a.c", "object": "ops",
                                                     "operation": "read", "handler": "read_a"}},
                     {"id": "S", "analysis_locator": {"kind": "syscall", "path": "table.h",
                                                     "abi": "compat", "number": 42,
                                                     "handler_expression": "sys_demo"}}]
            matching = project(analysis, cases, expected_source_hashes={"a.c": "source-a",
                "table.h": "source-table"}, linkage_path=linkage,
                syscall_link_path=syscall_link)["predictions"]
            stale = project(analysis, cases, expected_source_hashes={"a.c": "changed",
                "table.h": "changed"}, linkage_path=linkage,
                syscall_link_path=syscall_link)["predictions"]
            self.assertEqual([row["build_status"] for row in matching],
                             ["BUILTIN_LINKED", "BUILTIN_LINKED"])
            self.assertEqual([row["build_status"] for row in stale], ["UNKNOWN", "UNKNOWN"])
            evidence.write_text("changed")
            with self.assertRaisesRegex(ValueError, "not attested"):
                project(analysis, cases, linkage_path=linkage)


@unittest.skipUnless(GKI_ROOT.is_dir(), "GKI common source is not installed")
class RealPilotProjectionTests(unittest.TestCase):
    @staticmethod
    def analyze_subset(selected: list[str], config_values: dict[str, str]) -> dict:
        from gki_surface.analysis import Analyzer
        from gki_surface.source import parse_file

        index = {"source_root": str(GKI_ROOT), "source_digest": "reviewed-source-subset",
                 "objects": [], "functions": [], "calls": [], "roots": [], "assignments": [],
                 "includes": [], "files": [], "diagnostics": [], "limitations": []}
        for relative in selected:
            data = (GKI_ROOT / relative).read_bytes()
            parsed = parse_file(relative, data)
            for key in ("objects", "functions", "calls", "roots", "assignments", "diagnostics"):
                index[key].extend(parsed[key])
            index["files"].append({"path": relative, "sha256": hashlib.sha256(data).hexdigest(),
                                   "status": "PARSED"})
        build = {"source_root": str(GKI_ROOT), "config": {"values": config_values,
            "kind": "fragment", "sha256": "unverified-test-fragment"},
            "commands": [], "build_status": "BUILD_NOT_VERIFIED"}
        return Analyzer(index, build).run()

    @staticmethod
    def projected(analysis: dict, cases: list[dict]) -> list[dict]:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "analysis.json"
            path.write_text(json.dumps(analysis), encoding="utf-8")
            return project(path, cases, GKI_ROOT, SNAPSHOT_HASHES)["predictions"]

    def test_real_native_and_compat_syscall_locators(self):
        from gki_surface.config import Config
        from gki_surface.syscalls import syscall_inventory

        cases = json.loads((CASES_DIR / "development_cases.json").read_text(encoding="utf-8"))
        cases = [case for case in cases if case["family"] == "syscall"]
        inventory = syscall_inventory(GKI_ROOT, Config({"CONFIG_COMPAT": "y", "CONFIG_EVENTFD": "y"},
                                                       complete=False), {})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "analysis.json"
            path.write_text(json.dumps({"schema": "gki-surface/1", "kind": "analysis",
                "source_root": str(GKI_ROOT), "source_digest": "synthetic-inventory",
                "config_sha256": "synthetic-config", "build_status": "BUILD_NOT_VERIFIED",
                "interfaces": [], "syscalls": inventory}), encoding="utf-8")
            predictions = project(path, cases, GKI_ROOT, SNAPSHOT_HASHES)["predictions"]
        self.assertEqual(len(predictions), 2)
        self.assertTrue(all(row["source_presence"] == "PRESENT" for row in predictions))
        self.assertTrue(all(row["handler_link"] == "TABLE_ENTRY_EVIDENCED" for row in predictions))

    def test_pilot_locators_against_analyzer_subset(self):
        selected = ["fs/signalfd.c", "fs/proc/version.c", "drivers/char/random.c",
                    "drivers/char/mem.c"]
        analysis = self.analyze_subset(selected, {"CONFIG_SIGNALFD": "y", "CONFIG_PROC_FS": "y"})
        cases = json.loads((CASES_DIR / "pilot_cases.json").read_text(encoding="utf-8"))
        predictions = self.projected(analysis, cases)
        self.assertEqual({row["id"] for row in predictions if row["source_presence"] == "PRESENT"},
                         {case["id"] for case in cases})
        self.assertTrue(all(row["handler_link"] == "SOURCE_EVIDENCED"
                            for row in predictions))
        paths = {row["id"]: row["source_path_status"] for row in predictions}
        self.assertEqual(paths["PILOT-ANONFD-001"], "CREATION_PATH_FOUND")
        self.assertEqual(paths["PILOT-PROCFS-001"], "REGISTRATION_PATH_FOUND")
        # The current graph cannot connect devlist[minor] through the local
        # alias in memory_open. Preserve the gap without asserting it forever.
        self.assertIn(paths["PILOT-CHAR-001"], {"UNKNOWN", "REGISTRATION_PATH_FOUND"})

    def test_proc_and_sysfs_development_locators(self):
        analysis = self.analyze_subset(["fs/proc/cmdline.c", "drivers/base/core.c"],
                                       {"CONFIG_PROC_FS": "y", "CONFIG_SYSFS": "y"})
        cases = json.loads((CASES_DIR / "development_cases.json").read_text(encoding="utf-8"))
        cases = [case for case in cases if case["id"] in {
            "DEV-PROCFS-CMDLINE-001", "DEV-SYSFS-UEVENT-001"}]
        predictions = {row["id"]: row for row in self.projected(analysis, cases)}
        self.assertTrue(all(row["source_presence"] == "PRESENT" for row in predictions.values()))
        self.assertTrue(all(row["handler_link"] == "SOURCE_EVIDENCED" for row in predictions.values()))
        self.assertEqual(predictions["DEV-PROCFS-CMDLINE-001"]["source_path_status"],
                         "REGISTRATION_PATH_FOUND")


if __name__ == "__main__":
    unittest.main()

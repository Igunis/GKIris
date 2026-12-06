"""Derived groups and ELF link annotations preserve raw candidate meaning."""

import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gki_surface.model import SCHEMA, digest, write_json
from gki_surface.result_view import enrich_analysis
from gki_surface.syscall_attach import attach_syscall_link


class ResultViewTests(unittest.TestCase):
    def test_groups_operations_without_claiming_device_registration(self):
        path = {"api": "misc_register", "path": "driver.c", "line": 20,
                "state": "CONDITIONAL", "root_resolved": True,
                "runtime_conditions": ["DEVICE_MATCH"]}
        base = {"object_id": "object", "object": "fops", "family": "file",
                "struct": "file_operations", "source": {"path": "driver.c", "line": 5,
                "sha256": "source"}, "selectors": [],
                "build": {"state": "SELECTED"}, "binding_state": "SOURCE_CANDIDATE",
                "registration_state": "CONDITIONAL", "registration_paths": [path], "reasons": []}
        first = {**base, "id": "read-id", "operation": "read", "handler": "read_fn"}
        second = {**base, "id": "write-id", "operation": "write", "handler": "write_fn"}
        analysis = {"config_kind": "final", "interfaces": [first, second], "summary": {}}
        enrich_analysis(analysis)
        group = analysis["interface_groups"][0]
        self.assertEqual(len(analysis["interface_groups"]), 1)
        self.assertEqual({row["operation"] for row in group["operations"]}, {"read", "write"})
        self.assertEqual(group["registration_sites"][0]["candidate_ids"], ["read-id", "write-id"])
        self.assertEqual(group["registration_sites"][0]["state"], "CONDITIONAL")
        self.assertEqual(analysis["summary"]["candidate_config_states"], {"SELECTED": 2})
        before = copy.deepcopy(analysis["interface_groups"])
        self.assertEqual(enrich_analysis(analysis)["interface_groups"], before)

    def test_unknown_reason_names_identify_kbuild_cause(self):
        candidate = {"id": "id", "object_id": "object", "object": "fops", "family": "file",
                     "struct": "file_operations", "source": {"path": "driver.c", "line": 5},
                     "selectors": [], "operation": "read", "handler": "fn",
                     "build": {"state": "UNKNOWN", "selection": {"guard": "KBUILD_UNRESOLVED_VALUE && KBUILD_UNRESOLVED_CONDITIONAL_42"}},
                     "binding_state": "SOURCE_CANDIDATE", "registration_state": "UNKNOWN",
                     "registration_paths": [], "reasons": ["REGISTRATION_PATH_NOT_FOUND_NOT_PROOF_OF_ABSENCE"]}
        analysis = {"config_kind": "fragment", "interfaces": [candidate], "summary": {}}
        enrich_analysis(analysis)
        self.assertEqual(set(candidate["unknown_reasons"]), {
            "CONFIG_FRAGMENT_INCOMPLETE", "KBUILD_UNRESOLVED_VALUE",
            "KBUILD_UNRESOLVED_CONDITIONAL", "REGISTRATION_PATH_NOT_FOUND_NOT_PROOF_OF_ABSENCE"})

    def test_syscall_link_requires_matching_analysis_hash_and_declaration(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            input_path, link_path = root / "analysis.json", root / "link.json"
            analysis = {"schema": SCHEMA, "kind": "analysis", "source_root": str(root),
                        "config_sha256": "config", "config_kind": "final", "interfaces": [],
                        "syscalls": [{"id": "syscall", "abi": "native", "number": 1,
                                      "entry": "__arm64_sys_write", "state": "IMPLEMENTATION_UNVERIFIED"}],
                        "summary": {}}
            write_json(input_path, analysis)
            link = {"schema": SCHEMA, "kind": "syscall-link", "source_root": str(root),
                    "config_sha256": "config", "inputs": {
                        "analysis": {"path": str(input_path), "sha256": digest(input_path)},
                        "build": {"path": str(root / "build.json"), "sha256": "build"},
                        "preprocessor": {
                            "native": {"record": str(root / "native.json")},
                            "compat": {"record": str(root / "compat.json")},
                        }},
                    "summary": {"verified_slots": 1},
                    "slots": [{"abi": "native", "number": 1, "state": "ELF_TABLE_TARGET_CONFIRMED",
                               "target_symbol": "__arm64_sys_write", "table_slot_address": "0x10",
                               "target_semantics": "UNKNOWN", "runtime_invocation": "UNKNOWN",
                               "analysis_number_declarations": [{"id": "syscall", "entry_matches_target": True}]}]}
            write_json(link_path, link)
            verified = copy.deepcopy(link)
            with patch("gki_surface.syscall_link.verify_syscall_link", return_value=verified):
                enriched = attach_syscall_link(copy.deepcopy(analysis), input_path, link, link_path)
                syscall = enriched["syscalls"][0]
                self.assertEqual(syscall["link_state"], "ELF_TARGET_MATCHES_SOURCE")
                self.assertEqual(syscall["state"], "IMPLEMENTATION_UNVERIFIED")
                self.assertEqual(enriched["summary"]["syscall_link_states"], {"ELF_TARGET_MATCHES_SOURCE": 1})
                link["slots"][0]["target_symbol"] = "__arm64_sys_ni_syscall"
                link["slots"][0]["analysis_number_declarations"][0]["entry_matches_target"] = False
                with self.assertRaisesRegex(ValueError, "differs from recomputed"):
                    attach_syscall_link(copy.deepcopy(analysis), input_path, link, link_path)
            input_path.write_text(input_path.read_text() + " ")
            with self.assertRaisesRegex(ValueError, "does not match"):
                attach_syscall_link(copy.deepcopy(analysis), input_path, link, link_path)

"""Tests for the independent case-record validator."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from evaluation.validate_cases import validate


class ValidateCasesTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / "source").mkdir()
        (self.root / "source" / "case.c").write_text("int handler(void) { return 0; }\n", encoding="utf-8")
        source = (self.root / "source" / "case.c").read_bytes()
        self.snapshot = self.root / "snapshot.json"
        self.snapshot.write_text(json.dumps({"sha256": {"case.c": hashlib.sha256(source).hexdigest()}}))
        self.cases = self.root / "cases.json"
        self.case = {
            "id": "C-1", "split": "pilot", "family": "syscall", "abi": "arm64_native",
            "endpoint": "example", "operation": "call", "object": "example",
            "handler": "handler", "source_presence": "PRESENT",
            "analysis_locator": {"path": "case.c", "operation": "read", "handler": "handler"},
            "handler_link": "SOURCE_EVIDENCED", "build_status": "PENDING_VERIFIED_BUILD",
            "source_path_status": "CREATION_PATH_FOUND", "runtime_status": "NOT_CHECKED",
            "build_conditions": [], "runtime_conditions": [],
            "evidence": [{"path": "case.c", "line": 1, "claim": "handler definition"}],
            "limitations": [],
        }

    def test_valid_case(self):
        self.cases.write_text(json.dumps([self.case]))
        self.assertEqual(validate(self.root / "source", self.snapshot, self.cases), (1, 1))

    def test_duplicate_id_rejected(self):
        self.cases.write_text(json.dumps([self.case, self.case]))
        with self.assertRaisesRegex(ValueError, "duplicate case id"):
            validate(self.root / "source", self.snapshot, self.cases)

    def test_changed_source_rejected(self):
        self.cases.write_text(json.dumps([self.case]))
        (self.root / "source" / "case.c").write_text("changed\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "source hash differs"):
            validate(self.root / "source", self.snapshot, self.cases)


if __name__ == "__main__":
    unittest.main()

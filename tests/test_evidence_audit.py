import tempfile
import unittest
from pathlib import Path

from gki_surface.evidence_audit import _inventory_artifacts, audit_evidence
from gki_surface.model import SCHEMA, digest, write_json


class EvidenceAuditTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "demo.c"
        self.source.write_text("long demo_read(void) { return 0; }\n")
        self.analysis = self.root / "analysis.json"
        write_json(self.analysis, {
            "schema": SCHEMA, "kind": "analysis", "source_root": str(self.root),
            "interfaces": [{"source": {"path": "demo.c", "sha256": digest(self.source)}}],
            "syscalls": [],
        })

    def test_source_only_audit_is_explicitly_partial(self):
        result = audit_evidence(self.analysis)
        self.assertEqual(result["status"], "PARTIAL")
        self.assertEqual(result["axes"]["source"]["state"], "VERIFIED")
        self.assertEqual(result["axes"]["build"]["state"], "MISSING")

    def test_source_change_fails_audit(self):
        self.source.write_text("changed\n")
        result = audit_evidence(self.analysis)
        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(result["axes"]["source"]["counts"], {"CHANGED": 1})

    def test_archive_members_are_covered_by_the_archive_file_hash(self):
        archive = self.root / "modules.tar.gz"
        archive.write_bytes(b"fixed archive bytes")
        inventory_path = self.root / "inventory.json"
        write_json(inventory_path, {
            "schema": SCHEMA, "kind": "inventory", "summary": {"valid": True},
            "artifacts": [
                {"kind": "file", "status": "HASHED", "path": str(archive),
                 "sha256": digest(archive)},
                {"kind": "archive_member", "status": "HASHED", "path": str(archive),
                 "member": "demo.ko", "sha256": "1" * 64},
            ],
        })
        result = _inventory_artifacts(inventory_path)
        self.assertEqual(result["state"], "VERIFIED")
        self.assertEqual(result["checked"], 1)
        self.assertEqual(result["archive_members_covered_by_parent_hash"], 1)


if __name__ == "__main__":
    unittest.main()

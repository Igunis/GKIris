import shutil
import struct
import tempfile
import unittest
from pathlib import Path

from gki_surface.build_match import gnu_build_id_from_notes, verify_build_match, vmlinux_build_id
from gki_surface.model import SCHEMA, digest, write_json
from gki_surface.probe import build_runner


class BuildIdParsingTests(unittest.TestCase):
    def test_raw_kernel_notes_and_corruption(self):
        note = struct.pack("<III", 4, 20, 3) + b"GNU\0" + b"\x12" * 20
        self.assertEqual(gnu_build_id_from_notes(note), "12" * 20)
        self.assertIsNone(gnu_build_id_from_notes(b""))
        with self.assertRaisesRegex(ValueError, "Truncated"):
            gnu_build_id_from_notes(note[:-1])


@unittest.skipUnless(shutil.which("cc"), "A host C compiler is required")
class BuildMatchTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.vmlinux = self.root / "vmlinux"
        build_runner("cc", self.vmlinux)
        self.build_id = vmlinux_build_id(self.vmlinux)
        if self.build_id is None:
            self.skipTest("Host linker omitted a GNU build ID")
        self.build_path = self.root / "build.json"
        self.build = {"schema": SCHEMA, "kind": "build",
                      "artifacts": [{"path": "/old/location/vmlinux",
                                     "sha256": digest(self.vmlinux)}]}
        write_json(self.build_path, self.build)
        self.snapshot = {"device": {"kernel_build_id": {
            "status": "OBSERVED", "value": self.build_id, "command_id": "command-00003"}}}

    def test_matching_and_different_build_ids(self):
        matched = verify_build_match(self.build_path, self.vmlinux, self.snapshot)
        self.assertEqual((matched["state"], matched["reason"]), ("MATCHED", "GNU_BUILD_ID_EQUAL"))
        self.assertEqual(matched["device_command_id"], "command-00003")
        self.snapshot["device"]["kernel_build_id"]["value"] = "ab" * 20
        different = verify_build_match(self.build_path, self.vmlinux, self.snapshot)
        self.assertEqual(different["state"], "MISMATCH")
        self.snapshot["device"]["kernel_build_id"]["status"] = "UNKNOWN"
        self.assertEqual(verify_build_match(self.build_path, self.vmlinux, self.snapshot)["state"], "UNKNOWN")

    def test_vmlinux_must_match_the_build_record_hash(self):
        self.build["artifacts"][0]["sha256"] = "0" * 64
        write_json(self.build_path, self.build)
        with self.assertRaisesRegex(ValueError, "hash does not match"):
            verify_build_match(self.build_path, self.vmlinux, self.snapshot)


if __name__ == "__main__":
    unittest.main()

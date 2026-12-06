"""Contract checks for the intentionally limited text-search baseline."""

import tempfile
import unittest
from pathlib import Path

from baselines.lexical import scan_file


class LexicalBaselineTests(unittest.TestCase):
    def test_field_and_nearby_object_guess(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sample.c").write_text(
                "static const struct file_operations sample_fops = {\n"
                "    .unlocked_ioctl = sample_ioctl,\n"
                "};\n",
                encoding="utf-8",
            )
            self.assertEqual(scan_file(root, Path("sample.c")), [{
                "path": "sample.c", "line": 2, "structure_guess": "file_operations",
                "object_guess": "sample_fops", "field": "unlocked_ioctl",
                "handler": "sample_ioctl", "value_kind": "IDENTIFIER_CANDIDATE",
            }])

    def test_null_slot_is_not_marked_as_handler(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "null.c").write_text("struct file_operations f = { .compat_ioctl = NULL };\n",
                                         encoding="utf-8")
            self.assertEqual(scan_file(root, Path("null.c"))[0]["value_kind"], "NULL_SLOT")

    def test_inactive_branch_is_not_filtered(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "inactive.c").write_text(
                "#if 0\nstruct file_operations dead = {\n.read = unreachable,\n};\n#endif\n",
                encoding="utf-8",
            )
            self.assertEqual(scan_file(root, Path("inactive.c"))[0]["handler"], "unreachable")


if __name__ == "__main__":
    unittest.main()

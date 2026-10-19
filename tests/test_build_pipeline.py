import json
import tempfile
import unittest
from pathlib import Path

from gki_surface.build import load_commands


class LoadCommandsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.compdb = self.root / "compile_commands.json"
        self.valid = []
        for name in ("first.c", "second.c"):
            (self.root / name).write_text("int example;\n")
            self.valid.append({"directory": str(self.root), "file": name,
                               "arguments": ["clang", "-c", name]})

    def assert_invalid_middle_entry(self, invalid, message):
        self.compdb.write_text(json.dumps([self.valid[0], invalid, self.valid[1]]))

        commands, diagnostics = load_commands(self.compdb, self.root)

        self.assertEqual([command["file"] for command in commands], ["first.c", "second.c"])
        self.assertEqual([command["arguments"] for command in commands],
                         [entry["arguments"] for entry in self.valid])
        self.assertEqual(len(diagnostics), 1)
        self.assertEqual(diagnostics[0]["entry"], 1)
        self.assertEqual(diagnostics[0]["reason"], "INVALID_COMPILE_COMMAND")
        self.assertIn(message, diagnostics[0]["error"])

    def test_null_entry_preserves_valid_commands(self):
        self.assert_invalid_middle_entry(None, "object")

    def test_null_path_fields_preserve_valid_commands(self):
        for field in ("directory", "file"):
            with self.subTest(field=field):
                invalid = dict(self.valid[0], **{field: None})
                self.assert_invalid_middle_entry(invalid, field)


if __name__ == "__main__":
    unittest.main()

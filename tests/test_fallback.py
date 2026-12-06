import tempfile
import unittest
from pathlib import Path

from gki_surface.fallback import ast_fallback_plan, plan_files
from gki_surface.model import SCHEMA


class FallbackPlanTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve()
        self.index = {"schema": SCHEMA, "kind": "index", "source_root": str(self.root),
            "source_digest": "source", "includes": [
                {"path": "driver.c", "target": "include/driver.h", "guard": "1"}],
            "diagnostics": [
                {"path": "include/driver.h", "line": 8, "reason": "UNMODELED_INTERFACE_MACRO",
                 "macro": "VENDOR_ATTR"},
                {"path": "unused.h", "line": 2, "reason": "C_SYNTAX_UNRESOLVED"},
                {"path": "note.c", "line": 1, "reason": "UNRELATED"}]}
        self.build = {"schema": SCHEMA, "kind": "build", "source_root": str(self.root),
            "config": {"sha256": "config"}, "commands": [
                {"id": "driver-command", "file": "driver.c"},
                {"id": "other-command", "file": "other.c"}]}

    def tearDown(self):
        self.temporary.cleanup()

    def test_header_diagnostic_selects_reaching_translation_unit(self):
        plan = ast_fallback_plan(self.index, self.build)
        self.assertEqual(plan["summary"]["selected_translation_units"], 1)
        self.assertEqual(plan["entries"][0]["file"], "driver.c")
        self.assertEqual(plan["entries"][0]["trigger_paths"], ["include/driver.h"])
        self.assertEqual(plan["unmatched"][0]["path"], "unused.h")
        self.assertEqual(plan_files(plan, self.build), ["driver.c"])

    def test_plan_is_bound_to_config_and_commands(self):
        plan = ast_fallback_plan(self.index, self.build)
        changed = {**self.build, "config": {"sha256": "changed"}}
        with self.assertRaisesRegex(ValueError, "does not match"):
            plan_files(plan, changed)
        missing = {**self.build, "commands": []}
        with self.assertRaisesRegex(ValueError, "commands absent"):
            plan_files(plan, missing)


if __name__ == "__main__":
    unittest.main()

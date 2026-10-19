import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from gki_surface.build import extract_ast, import_build, load_commands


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


@unittest.skipUnless(os.environ.get("GKI_TEST_CLANG"), "Set GKI_TEST_CLANG to run real Clang integration")
class ExtractAstFailureTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.compiler = os.environ["GKI_TEST_CLANG"]
        self.out = self.root / "ast"
        self.config = self.root / "final.config"
        self.config.write_text("CONFIG_DEMO=y\n")
        (self.root / "first.c").write_text("int first(void) { return 0; }\n")
        (self.root / "second.c").write_text("int second(void) { return 0; }\n")

    def build_input(self, first_compiler=None):
        entries = []
        for name, compiler in (("first.c", first_compiler or self.compiler),
                               ("second.c", self.compiler)):
            entries.append({"directory": str(self.root), "file": name,
                            "arguments": [compiler, "-c", name]})
        compdb = self.root / "compile_commands.json"
        compdb.write_text(json.dumps(entries))
        return import_build(self.root, self.config, compdb, [], "fixture", capture_git=False)

    def assert_saved_results(self, build, result, first_status):
        self.assertEqual(json.loads((self.out / "manifest.json").read_text()), result)
        self.assertEqual([entry["file"] for entry in result["entries"]], ["first.c", "second.c"])
        self.assertEqual([entry["id"] for entry in result["entries"]],
                         [entry["id"] for entry in build["commands"]])
        first, second = result["entries"]
        self.assertEqual(first["status"], first_status)
        self.assertEqual(second["status"], "OK", second)
        self.assertEqual(second["returncode"], 0)
        self.assertEqual([(fn["translation_unit"], fn["name"]) for fn in result["functions"]],
                         [("second.c", "second")])
        return first

    def test_compiler_error_continues_to_next_command(self):
        (self.root / "first.c").write_text("int first(void) { return ;\n")
        build = self.build_input()

        result = extract_ast(build, self.out)

        first = self.assert_saved_results(build, result, "COMPILER_ERROR")
        self.assertNotEqual(first["returncode"], 0)
        diagnostic = Path(first["stderr"]).read_text()
        self.assertIn("error:", diagnostic)
        self.assertIn("first.c", diagnostic)

    def test_missing_compiler_continues_to_next_command(self):
        missing = str(self.root / "missing" / "clang")
        build = self.build_input(first_compiler=missing)

        result = extract_ast(build, self.out)

        first = self.assert_saved_results(build, result, "AST_ERROR")
        self.assertIn(missing, first["error"])
        self.assertNotIn("returncode", first)

    def test_timeout_reaps_process_before_next_command(self):
        build = self.build_input()
        real_popen = subprocess.Popen
        timed_process = Mock(spec=real_popen)
        timeout = 180
        cleanup_calls = [call.wait(timeout=timeout), call.kill(), call.wait()]

        def launch(command, **kwargs):
            self.assertEqual(kwargs["cwd"], str(self.root))
            self.assertTrue(kwargs["start_new_session"])
            if "first.c" in command:
                timed_process.wait.side_effect = [subprocess.TimeoutExpired(command, timeout), -9]
                return timed_process
            # The timed-out process must be killed and reaped before the next launch.
            self.assertEqual(timed_process.mock_calls, cleanup_calls)
            return real_popen(command, **kwargs)

        with patch("gki_surface.build.subprocess.Popen", side_effect=launch) as popen:
            result = extract_ast(build, self.out, timeout=timeout)

        self.assertEqual(popen.call_count, 2)
        self.assertEqual(timed_process.mock_calls, cleanup_calls)
        first = self.assert_saved_results(build, result, "AST_ERROR")
        self.assertIn("timed out", first["error"])
        self.assertIn("first.c", first["error"])


if __name__ == "__main__":
    unittest.main()

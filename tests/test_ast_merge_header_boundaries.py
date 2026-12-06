"""Real Clang regressions for forwarded headers and the trace's primary TU."""
import json
import os
import re
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from ast_merge_fixtures import ref, write_build_evidence, write_json, write_provenance, write_run_evidence
from gki_surface.ast_merge import merge_ast
from gki_surface.ast_run import read_ast_build
from gki_surface.build import extract_ast, import_build
import test_ast_merge_forced_headers as forced_headers


@unittest.skipUnless(os.environ.get("GKI_TEST_CLANG"), "Set GKI_TEST_CLANG for header boundary regressions")
class ForcedHeaderBoundaryTests(unittest.TestCase):
    setUp = forced_headers.ForcedHeaderMergeTests.setUp
    prepare = forced_headers.ForcedHeaderMergeTests.prepare

    def reject_without_running_clang(self, build, run, provenance, output):
        with patch("subprocess.Popen", side_effect=AssertionError("merge must not execute Clang")):
            with self.assertRaises(ValueError):
                merge_ast(build, [run], provenance, output)
        self.assertFalse(output.exists())

    def test_forwarded_forced_header_options_are_explicitly_refused(self):
        for route in ("-Wp", "-Wp-response", "-Xpreprocessor", "-Xclang=", "-Xarch_host"):
            for option in ("-include", "-imacros"):
                with self.subTest(route=route, option=option):
                    self.number += 1
                    work = self.root / str(self.number)
                    source = work / "source"
                    source.mkdir(parents=True)
                    header = source / "forced.h"
                    header.write_text("#define HANDLER handler_one\n")
                    (source / "unit.c").write_text(
                        "struct file_operations { long (*unlocked_ioctl)(void); };\n"
                        "long handler_one(void) { return 1; }\n"
                        "long handler_two(void) { return 2; }\n"
                        "const struct file_operations demo_fops = { .unlocked_ioctl = HANDLER };\n")
                    config = source / "config"
                    config.write_text("CONFIG_DEMO=y\n")
                    response = work / "headers.rsp"
                    response.write_text(f"{option} {header}\n")
                    forwarding = {
                        "-Wp": [f"-Wp,{option},{header}"],
                        "-Wp-response": [f"-Wp,@{response}"],
                        "-Xpreprocessor": ["-Xpreprocessor", option, "-Xpreprocessor", str(header)],
                        "-Xclang=": [f"-Xclang={option}", f"-Xclang={header}"],
                        "-Xarch_host": ["-Xarch_host", f"{option}{header}"],
                    }[route]
                    argv = [os.environ["GKI_TEST_CLANG"], *forwarding, "-c", "unit.c"]
                    database = write_json(work / "compile_commands.json", [{
                        "file": "unit.c", "directory": str(source), "arguments": argv}])
                    build_data = import_build(source, config, database, [], "forwarded-header", capture_git=False)
                    build = write_json(work / "build.json", build_data)
                    build_evidence = write_build_evidence(build)
                    evidence = write_run_evidence(build, build_evidence, [0], work / "run-evidence.json")
                    observed_header = ref(header)
                    build_data, reference = read_ast_build(build)
                    run = work / "run"
                    manifest = extract_ast(build_data, run, build_input=reference, evidence=[evidence])
                    self.assertEqual(manifest["entries"][0]["status"], "OK")
                    self.assertEqual(manifest["entries"][0]["returncode"], 0)
                    fact = next(row for row in manifest["facts"] if row["name"] == "demo_fops")
                    self.assertEqual(fact["bindings"]["unlocked_ioctl"], "handler_one")
                    events = [json.loads(line) for line in (run / "run-events.jsonl").read_text().splitlines()]
                    observation = next(row for row in events if row["event"] == "INPUT_OBSERVED"
                                       and row["role"] == "provided_evidence")
                    first_command = next(row for row in events if row["event"] == "COMMAND")
                    self.assertLess(observation["seq"], first_command["seq"])
                    provenance = write_provenance(build, build_evidence, [run], work / "provenance.json")
                    header.write_text("#define HANDLER handler_two\n")
                    self.assertNotEqual(ref(header)["sha256"], observed_header["sha256"])
                    with patch("subprocess.Popen", side_effect=AssertionError("merge must not execute Clang")):
                        with self.assertRaisesRegex(ValueError, "Unsupported.*forward"):
                            merge_ast(build, [run], provenance, work / "merged")
                    self.assertFalse((work / "merged").exists())

    def test_another_translation_unit_trace_is_refused_even_when_observed_before_ast(self):
        for other_name in ("other.c", "elsewhere/unit.c", "unit.c-lookalike.c"):
            with self.subTest(other_name=other_name):
                def change(row, work):
                    other = work / "source" / other_name
                    other.parent.mkdir(parents=True, exist_ok=True)
                    other.write_bytes((work / "source/unit.c").read_bytes())
                    declared = row["forced_header_scan"]
                    actual = [str(other) if argument == "unit.c" else argument for argument in declared["argv"]]
                    stdout = Path(declared["stdout"]["path"])
                    stderr = Path(declared["stderr"]["path"])
                    with stdout.open("wb") as output, stderr.open("wb") as errors:
                        scan = subprocess.run(actual, cwd=declared["directory"], stdout=output, stderr=errors, check=False)
                    self.assertEqual(scan.returncode, 0, stderr.read_text())
                    declared.update(stdout=ref(stdout), stderr=ref(stderr))
                    self.assertIn(str(other), stdout.read_text())
                work, _, build, run, provenance, _ = self.prepare(relative=True, change=change)
                self.reject_without_running_clang(build, run, provenance, work / "merged")

    def test_missing_primary_source_initial_or_return_marker_is_refused(self):
        for missing in ("initial", "return", "wrong_return"):
            with self.subTest(missing=missing):
                def change(row, _):
                    path = Path(row["forced_header_scan"]["stdout"]["path"])
                    text = path.read_text()
                    expression = r'^# 1 "unit\.c"' + (r' 2' if missing != "initial" else '') + r'\n'
                    replacement = '# 1 "elsewhere/unit.c" 2\n' if missing == "wrong_return" else ''
                    replaced, count = re.subn(expression, replacement, text, count=1, flags=re.MULTILINE)
                    self.assertEqual(count, 1)
                    path.write_text(replaced)
                    row["forced_header_scan"]["stdout"] = ref(path)
                work, _, build, run, provenance, _ = self.prepare(relative=True, change=change)
                self.reject_without_running_clang(build, run, provenance, work / "merged")

    def test_normalized_primary_source_markers_are_allowed_without_running_clang(self):
        for option in ("-include", "-imacros"):
            with self.subTest(option=option):
                def change(row, _):
                    path = Path(row["forced_header_scan"]["stdout"]["path"])
                    text = path.read_text()
                    self.assertGreaterEqual(text.count('"unit.c"'), 2)
                    path.write_text(text.replace('"unit.c"', '"./include/../unit.c"'))
                    row["forced_header_scan"]["stdout"] = ref(path)
                work, _, build, run, provenance, original = self.prepare(option, relative=True, change=change)
                with patch("subprocess.Popen", side_effect=AssertionError("merge must not execute Clang")):
                    result = merge_ast(build, [run], provenance, work / "merged")
                self.assertTrue(result["all_build_commands_ok"])
                self.assertEqual(json.loads((work / "merged/manifest.json").read_bytes()), original)

    def test_removed_dependency_forwarding_does_not_reject_supported_headers(self):
        for option in ("-include", "-imacros"):
            with self.subTest(option=option):
                work, _, build, run, provenance, original = self.prepare(
                    option, relative=True, extra_arguments=("-Wp,-MMD,unit.d",))
                self.assertNotIn("-Wp,-MMD,unit.d", original["entries"][0]["command"])
                with patch("subprocess.Popen", side_effect=AssertionError("merge must not execute Clang")):
                    result = merge_ast(build, [run], provenance, work / "merged")
                self.assertTrue(result["all_build_commands_ok"])
                self.assertEqual(json.loads((work / "merged/manifest.json").read_bytes()), original)


if __name__ == "__main__":
    unittest.main()

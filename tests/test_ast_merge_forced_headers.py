"""Real small Clang reproductions: the merger must use pre-execution resolution."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from ast_merge_fixtures import ref, write_build_evidence, write_json, write_provenance, write_run_evidence
from gki_surface.ast_merge import merge_ast
from gki_surface.ast_run import read_ast_build
from gki_surface.build import ast_command, extract_ast, import_build


@unittest.skipUnless(os.environ.get("GKI_TEST_CLANG"), "Set GKI_TEST_CLANG for forced-header reproductions")
class ForcedHeaderMergeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.number = 0

    def prepare(self, option="-include", relative=False, proof=True, change=None, compiler_error=False,
                extra_arguments=()):
        self.number += 1
        work = self.root / str(self.number)
        source = work / "source"
        (source / "include").mkdir(parents=True)
        header = source / "include/forced.h"
        header.write_text("#define HANDLER handler_one\n")
        unit = source / "unit.c"
        unit.write_text(
            "struct file_operations { long (*unlocked_ioctl)(void); };\n"
            "long handler_one(void) { return 1; }\n"
            "long handler_two(void) { return 2; }\n"
            "const struct file_operations demo_fops = { .unlocked_ioctl = HANDLER };\n")
        if compiler_error:
            with unit.open("a") as stream:
                stream.write("int broken = ;\n")
        config = source / "config"
        config.write_text("CONFIG_DEMO=y\n")
        spelling = "forced.h" if relative else str(header)
        argv = [os.environ["GKI_TEST_CLANG"], "-Iinclude", option, spelling, "-c", "unit.c", *extra_arguments]
        database = write_json(work / "compile_commands.json", [{"file": "unit.c", "directory": str(source), "arguments": argv}])
        build = import_build(source, config, database, [], "forced-header-fixture", capture_git=False)
        build_path = write_json(work / "build.json", build)
        build_evidence = write_build_evidence(build_path)
        evidence = write_run_evidence(build_path, build_evidence, [0], work / "run-evidence.json")
        data = json.loads(evidence.read_bytes())
        if proof:
            scan_argv = ast_command(build["commands"][0])[:-4] + ["-E", "-dI", "-Wno-error"]
            stdout, stderr = work / "preprocessor.stdout", work / "preprocessor.stderr"
            with stdout.open("wb") as output, stderr.open("wb") as errors:
                scan = subprocess.run(scan_argv, cwd=source, stdout=output, stderr=errors, check=False)
            self.assertEqual(scan.returncode, 0, stderr.read_text())
            data["commands"][0]["forced_headers"] = [{
                "argument_index": 2, "option": option, "spelling": spelling, "resolved": ref(header)}]
            data["commands"][0]["forced_header_scan"] = {
                "format": "gki-surface/clang-forced-header-scan", "version": 1,
                "argv": scan_argv, "directory": str(source), "exit_code": scan.returncode,
                "stdout": ref(stdout), "stderr": ref(stderr)}
            if change:
                change(data["commands"][0], work)
            write_json(evidence, data)
        build_data, reference = read_ast_build(build_path)
        run = work / "run"
        manifest = extract_ast(build_data, run, build_input=reference, evidence=[evidence])
        self.assertEqual(manifest["entries"][0]["status"], "COMPILER_ERROR" if compiler_error else "OK")
        self.assertEqual(manifest["entries"][0]["returncode"] == 0, not compiler_error)
        provenance = write_provenance(build_path, build_evidence, [run], work / "provenance.json")
        return work, header, build_path, run, provenance, manifest

    def test_changed_forced_include_or_imacros_is_refused(self):
        for option in ("-include", "-imacros"):
            with self.subTest(option=option):
                work, header, build, run, provenance, manifest = self.prepare(option)
                fact = next(f for f in manifest["facts"] if f["name"] == "demo_fops")
                self.assertEqual(fact["bindings"]["unlocked_ioctl"], "handler_one")
                header.write_text("#define HANDLER handler_two\n")
                with self.assertRaisesRegex(ValueError, "hash|changed"):
                    merge_ast(build, [run], provenance, work / "merged")
                self.assertFalse((work / "merged").exists())

    def test_relative_forced_headers_resolved_by_real_clang_include_search(self):
        for option in ("-include", "-imacros"):
            with self.subTest(option=option):
                work, _, build, run, provenance, original = self.prepare(option, relative=True)
                result = merge_ast(build, [run], provenance, work / "merged")
                self.assertTrue(result["all_build_commands_ok"])
                merged = json.loads((work / "merged/manifest.json").read_bytes())
                self.assertEqual(merged, original)

    def test_missing_pre_run_forced_header_proof_is_refused(self):
        work, _, build, run, provenance, _ = self.prepare(proof=False)
        with self.assertRaisesRegex(ValueError, "forced|Forced"):
            merge_ast(build, [run], provenance, work / "merged")
        self.assertFalse((work / "merged").exists())

    def test_matching_hash_with_wrong_resolved_header_is_refused(self):
        def change(row, work):
            other = work / "other.h"
            other.write_text("#define HANDLER handler_one\n")
            row["forced_headers"][0]["resolved"] = ref(other)
        work, _, build, run, provenance, _ = self.prepare(change=change)
        with self.assertRaisesRegex(ValueError, "forced|Forced|resolution"):
            merge_ast(build, [run], provenance, work / "merged")

    def test_wrong_scan_invocation_is_refused(self):
        def change(row, _):
            row["forced_header_scan"]["argv"] = ["unrelated-tool"]
        work, _, build, run, provenance, _ = self.prepare(change=change)
        with self.assertRaisesRegex(ValueError, "scan|preprocess"):
            merge_ast(build, [run], provenance, work / "merged")

    def test_trace_without_clang_resolution_is_refused_even_with_matching_hash(self):
        def change(row, work):
            path = work / "preprocessor.stdout"
            path.write_text("/* no file-entry evidence */\n")
            row["forced_header_scan"]["stdout"] = ref(path)
        work, _, build, run, provenance, _ = self.prepare(change=change)
        with self.assertRaisesRegex(ValueError, "forced|Forced|resolution"):
            merge_ast(build, [run], provenance, work / "merged")

    def test_scan_and_option_content_tampering_is_refused_with_matching_hashes(self):
        mutations = [
            lambda row, _: row["forced_headers"][0].update(argument_index=1),
            lambda row, _: row["forced_headers"][0].update(option="-imacros"),
            lambda row, _: row["forced_headers"][0].update(spelling="different.h"),
            lambda row, _: row["forced_header_scan"].update(directory="/"),
            lambda row, _: row["forced_header_scan"].update(exit_code=1),
            lambda row, _: row["forced_header_scan"].update(version=True),
        ]
        for number, mutation in enumerate(mutations):
            with self.subTest(mutation=number):
                work, _, build, run, provenance, _ = self.prepare(change=mutation)
                with self.assertRaises(ValueError):
                    merge_ast(build, [run], provenance, work / "merged")
                self.assertFalse((work / "merged").exists())

    def test_compiler_error_with_complete_header_proof_is_preserved(self):
        work, _, build, run, provenance, _ = self.prepare(compiler_error=True)
        result = merge_ast(build, [run], provenance, work / "merged")
        self.assertFalse(result["all_build_commands_ok"])
        merged = json.loads((work / "merged/manifest.json").read_bytes())
        self.assertEqual(merged["entries"][0]["status"], "COMPILER_ERROR")
        self.assertNotEqual(merged["entries"][0]["returncode"], 0)

    def test_compiler_error_still_requires_pre_run_header_evidence(self):
        work, _, build, run, provenance, _ = self.prepare(proof=False, compiler_error=True)
        with self.assertRaisesRegex(ValueError, "forced|Forced"):
            merge_ast(build, [run], provenance, work / "merged")
        self.assertFalse((work / "merged").exists())


if __name__ == "__main__":
    unittest.main()

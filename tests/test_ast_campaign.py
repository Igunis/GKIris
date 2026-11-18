import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gki_surface.ast_merge import merge_ast
from gki_surface.build import import_build

from tests.ast_merge_fixtures import write_build_evidence, write_json, write_provenance


class AstCampaignTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("GKI_TEST_CLANG"), "Set GKI_TEST_CLANG for real Clang integration")
    def test_forced_header_batch_merges_and_resumes(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            source = root / "source"
            source.mkdir()
            (source / "unit.c").write_text("int f(void) { return VALUE; }\n")
            (source / "forced.h").write_text("#define VALUE 1\n")
            (source / "final.config").write_text("CONFIG_DEMO=y\n")
            compiler = Path(os.environ["GKI_TEST_CLANG"]).resolve()
            db = write_json(root / "compile_commands.json", [{
                "directory": str(source), "file": "unit.c",
                "arguments": [str(compiler), "-include", str(source / "forced.h"), "-c", "unit.c"],
            }])
            build = import_build(source, source / "final.config", db, [], "fixture", capture_git=False)
            build_path = write_json(root / "build.json", build)
            evidence = write_build_evidence(build_path)
            campaign = root / "campaign"
            command = [sys.executable, str(Path(__file__).resolve().parents[1] / "scripts/run_ast_campaign.py"),
                       "--build", str(build_path), "--build-evidence", str(evidence),
                       "--compiler", str(compiler), "--output-root", str(campaign),
                       "--batch-size", "1", "--max-batches", "1"]
            first = subprocess.run(command, text=True, capture_output=True, timeout=30)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertIn('"OK": 1', first.stdout)
            second = subprocess.run(command, text=True, capture_output=True, timeout=30)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertIn('"skipped_batches": 1', second.stdout)
            run = campaign / "ast-batch-0000"
            run_evidence = json.loads((campaign / "batch-evidence-0000/run-evidence.json").read_text())
            self.assertEqual(len(run_evidence["commands"][0]["forced_headers"]), 1)
            provenance = write_provenance(build_path, evidence, [run], root / "provenance.json")
            merged = merge_ast(build_path, [run], provenance, root / "merged")
            self.assertEqual(merged["validation_status"], "VALID")
            self.assertTrue(merged["all_build_commands_ok"])
            finalizer = [sys.executable, str(Path(__file__).resolve().parents[1] / "scripts/finalize_ast_campaign.py"),
                         "--build", str(build_path), "--build-evidence", str(evidence),
                         "--output-root", str(campaign), "--batch-size", "1",
                         "--provenance", str(root / "campaign-provenance.json"),
                         "--merged-output", str(root / "campaign-merged")]
            final = subprocess.run(finalizer, text=True, capture_output=True, timeout=30)
            self.assertEqual(final.returncode, 0, final.stderr)
            self.assertTrue(json.loads(final.stdout)["all_build_commands_ok"])

    @unittest.skipUnless(os.environ.get("GKI_TEST_CLANG"), "Set GKI_TEST_CLANG for real Clang integration")
    def test_compiler_failure_is_not_counted_as_completed_batch(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            source = root / "source"
            source.mkdir()
            (source / "unit.c").write_text("int f(void) { return; }\n")
            (source / "final.config").write_text("CONFIG_DEMO=y\n")
            compiler = Path(os.environ["GKI_TEST_CLANG"]).resolve()
            db = write_json(root / "compile_commands.json", [{
                "directory": str(source), "file": "unit.c",
                "arguments": [str(compiler), "-c", "unit.c"],
            }])
            build_path = write_json(root / "build.json", import_build(
                source, source / "final.config", db, [], "fixture", capture_git=False))
            evidence = write_build_evidence(build_path)
            command = [sys.executable, str(Path(__file__).resolve().parents[1] / "scripts/run_ast_campaign.py"),
                       "--build", str(build_path), "--build-evidence", str(evidence),
                       "--compiler", str(compiler), "--output-root", str(root / "campaign"),
                       "--batch-size", "1", "--max-batches", "1"]
            first = subprocess.run(command, text=True, capture_output=True, timeout=30)
            self.assertNotEqual(first.returncode, 0)
            self.assertIn("unsuccessful commands", first.stderr)
            second = subprocess.run(command, text=True, capture_output=True, timeout=30)
            self.assertNotEqual(second.returncode, 0)
            self.assertIn("Existing AST batch has unsuccessful commands", second.stderr)


if __name__ == "__main__":
    unittest.main()

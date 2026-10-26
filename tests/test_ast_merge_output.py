"""Output protection must reject before allocating files in any input tree."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ast_merge_fixtures import MergeFixture, ref, write_run_evidence
from gki_surface import ast_merge
from gki_surface.build import extract_ast


class AstMergeOutputProtectionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.fixture = MergeFixture(self.root)

    def prepare(self, generated_roots=None):
        if generated_roots is not None:
            self.fixture.generated_roots = generated_roots
        runs = [self.fixture.make_run("complete", [0, 1])]
        return runs, self.fixture.write_provenance(runs)

    def assert_refused_without_temporary_files(self, out, runs, provenance):
        before = {str(path.relative_to(self.root)) for path in self.root.rglob("*")}
        with patch.object(ast_merge.tempfile, "TemporaryDirectory",
                          wraps=tempfile.TemporaryDirectory) as allocate:
            with self.assertRaisesRegex(ValueError, "Output overlaps an input"):
                ast_merge.merge_ast(self.fixture.build_path, runs, provenance, out)
            allocate.assert_not_called()
        after = {str(path.relative_to(self.root)) for path in self.root.rglob("*")}
        self.assertEqual(after, before)
        self.assertFalse(out.exists())

    def test_source_tree_is_protected_before_temporary_allocation(self):
        runs, provenance = self.prepare()
        self.assert_refused_without_temporary_files(
            self.fixture.source_root / "merge-output", runs, provenance)

    def test_generated_tree_inside_source_is_protected(self):
        runs, provenance = self.prepare()
        self.assert_refused_without_temporary_files(
            self.fixture.generated_roots[0] / "merge-output", runs, provenance)

    def test_declared_generated_tree_outside_source_is_protected(self):
        generated = self.root / "build-output" / "generated"
        generated.mkdir(parents=True)
        (generated / "external.h").write_text("#define GENERATED 1\n")
        runs, provenance = self.prepare([generated])
        self.assert_refused_without_temporary_files(generated / "merge-output", runs, provenance)

    def test_parent_symlink_into_source_is_protected(self):
        alias = self.root / "source-alias"
        alias.symlink_to(self.fixture.source_root, target_is_directory=True)
        runs, provenance = self.prepare()
        self.assert_refused_without_temporary_files(alias / "merge-output", runs, provenance)

    def test_parent_symlink_into_external_generated_tree_is_protected(self):
        generated = self.root / "external-generated"
        generated.mkdir()
        alias = self.root / "generated-alias"
        alias.symlink_to(generated, target_is_directory=True)
        runs, provenance = self.prepare([generated])
        self.assert_refused_without_temporary_files(alias / "merge-output", runs, provenance)

    def test_symlink_declared_generated_tree_protects_real_location(self):
        generated = self.root / "external-generated"
        generated.mkdir()
        alias = self.root / "declared-generated"
        alias.symlink_to(generated, target_is_directory=True)
        runs, provenance = self.prepare([alias])
        self.assert_refused_without_temporary_files(generated / "merge-output", runs, provenance)

    def test_missing_real_binary_candidate_cannot_become_output_directory(self):
        runs, provenance = self.prepare()
        candidate = self.fixture.compiler.with_name(self.fixture.compiler.name + ".real")
        self.assert_refused_without_temporary_files(candidate, runs, provenance)

    def test_nonfile_real_binary_candidate_tree_is_protected(self):
        candidate = self.fixture.compiler.with_name(self.fixture.compiler.name + ".real")
        candidate.mkdir()
        runs, provenance = self.prepare()
        self.assert_refused_without_temporary_files(candidate / "merge-output", runs, provenance)

    def test_observed_unavailable_launcher_is_protected(self):
        missing = self.root / "unavailable-compiler"
        evidence = write_run_evidence(
            self.fixture.build_path, self.fixture.build_evidence_path, [0, 1],
            self.root / "missing-launcher-evidence.json", str(missing), tools=[],
            generated_roots=self.fixture.generated_roots)
        run = self.root / "missing-launcher-run"
        manifest = extract_ast(
            self.fixture.build, run, compiler=str(missing),
            build_input=dict(ref(self.fixture.build_path), representation="FILE_BYTES"),
            evidence=[evidence])
        self.assertEqual([entry["status"] for entry in manifest["entries"]],
                         ["AST_ERROR", "AST_ERROR"])
        runs = [run]
        provenance = self.fixture.write_provenance(runs)
        self.assert_refused_without_temporary_files(missing, runs, provenance)

    def test_source_prefix_sibling_remains_a_valid_output(self):
        runs, provenance = self.prepare()
        out = self.root / (self.fixture.source_root.name + "-merged")
        report = ast_merge.merge_ast(self.fixture.build_path, runs, provenance, out)
        self.assertTrue(report["all_build_commands_ok"])
        self.assertTrue((out / "manifest.json").is_file())


if __name__ == "__main__":
    unittest.main()

"""Real Clang batch/partition equivalence through the production merge API."""
import copy
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from gki_surface.analysis import Analyzer
from gki_surface.ast_merge import merge_ast
from gki_surface.ast_run import read_ast_build
from gki_surface.build import extract_ast, import_build
from gki_surface.model import write_json
from gki_surface.source import index_tree
from ast_merge_fixtures import (
    reseal_manifest, write_build_evidence, write_provenance, write_run_evidence,
)


FIXTURE = Path(__file__).parent / "fixtures/mini"


def semantic_view(manifest):
    result = copy.deepcopy(manifest)
    for entry in result["entries"]:
        # Separate executions necessarily have different stderr locations.
        # Compare the contents, retaining status, command, IDs and all hashes.
        entry["stderr"] = Path(entry["stderr"]).read_bytes()
    return result


@unittest.skipUnless(os.environ.get("GKI_TEST_CLANG"),
                     "Set GKI_TEST_CLANG to run the partition experiment")
class AstPartitionExperimentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.work = Path(temporary.name).resolve()
        cls.root = cls.work / "source"
        shutil.copytree(FIXTURE, cls.root)
        (cls.root / "shared.h").write_text(
            '#include "interfaces.h"\n'
            'static long handler_one(void *f, unsigned int c, unsigned long a) { return 1; }\n'
            'static long handler_two(void *f, unsigned int c, unsigned long a) { return 2; }\n'
            'static const struct file_operations shared_fops = { .unlocked_ioctl = HANDLER };\n'
        )
        for name in ("first", "second"):
            (cls.root / f"{name}.c").write_text(
                f'#include "shared.h"\nlong {name}(void) {{ return HANDLER(NULL, 0, 0); }}\n')
        compiler = os.environ["GKI_TEST_CLANG"]
        rows = []
        for name, handler in (("interfaces.c", None), ("first.c", "handler_one"),
                              ("first.c", "handler_two"), ("second.c", "handler_two")):
            arguments = [compiler]
            if handler:
                arguments.append(f"-DHANDLER={handler}")
            arguments += ["-c", name, "-o", f"{name}.{handler or 'demo'}.o"]
            rows.append({"directory": str(cls.root), "file": name, "arguments": arguments})
        compdb = cls.work / "compile_commands.json"
        compdb.write_text(json.dumps(rows))
        cls.build = import_build(cls.root, cls.root / "final.config", compdb, [],
                                 "fixture", capture_git=False)
        cls.build_path = cls.work / "build.json"
        write_json(cls.build_path, cls.build)
        cls.build_evidence = write_build_evidence(cls.build_path)
        cls.index = index_tree(cls.root)
        def extract(name, files=None):
            indices = [i for i, command in enumerate(cls.build["commands"])
                       if not files or command["file"] in files]
            evidence = write_run_evidence(cls.build_path, cls.build_evidence, indices,
                                          cls.work / f"{name}-evidence.json")
            build, reference = read_ast_build(cls.build_path)
            out = cls.work / name
            manifest = extract_ast(build, out, files=files, build_input=reference,
                                   evidence=[evidence])
            return out, manifest

        _, cls.batch = extract("batch")
        # Deliberately reverse group order. --file includes both first.c commands.
        cls.part_dirs, cls.parts = zip(*(extract(f"part-{i}", [name])
            for i, name in enumerate(("second.c", "first.c", "interfaces.c"))))
        cls.provenance = write_provenance(cls.build_path, cls.build_evidence,
                                         cls.part_dirs, cls.work / "provenance.json")
        for manifest in [cls.batch, *cls.parts]:
            if any(entry["status"] != "OK" for entry in manifest["entries"]):
                raise AssertionError(manifest["entries"])

    def merge(self, runs=None, build_path=None):
        # Each test gets a new final path: no test relies on replacing output.
        out = self.work / self.id().rsplit(".", 1)[-1]
        merge_ast(build_path or self.build_path, runs or self.part_dirs,
                  self.provenance, out)
        return json.loads((out / "manifest.json").read_bytes())

    def changed_run(self, change):
        """Temporarily tamper this test's disposable execution, then restore it."""
        # Record paths intentionally identify original runs, so alter one run
        # in place under a reversible cleanup instead of relocating its files.
        run = self.part_dirs[0]
        original = {path: path.read_bytes() for path in run.iterdir() if path.is_file()}
        def restore():
            for path, raw in original.items():
                path.write_bytes(raw)
        self.addCleanup(restore)
        manifest = copy.deepcopy(self.parts[0])
        change(manifest)
        reseal_manifest(run, manifest)
        return self.part_dirs

    def shared_interface(self, ast):
        result = Analyzer(self.index, self.build, ast).run()
        return next(item for item in result["interfaces"]
                    if item["object"] == "shared_fops"
                    and item["operation"] == "unlocked_ioctl")

    def test_batch_and_partition_evidence_and_analysis_are_equivalent(self):
        merged = self.merge()

        self.assertEqual(semantic_view(self.batch), semantic_view(merged))
        self.assertEqual(Analyzer(self.index, self.build, self.batch).run(),
                         Analyzer(self.index, self.build, merged).run())
        self.assertEqual([entry["id"] for entry in merged["entries"]],
                         [command["id"] for command in self.build["commands"]])
        self.assertEqual(sum(entry["file"] == "first.c" for entry in merged["entries"]), 2)
        self.assertEqual(set(merged), set(self.batch))
        # The existing demo still receives an AST-confirmed binding after merging.
        result = Analyzer(self.index, self.build, merged).run()
        demo = next(item for item in result["interfaces"]
                    if item["object"] == "demo_fops" and item["operation"] == "unlocked_ioctl")
        self.assertEqual((demo["binding_state"], demo["handler"]),
                         ("CLANG_CONFIRMED", "live_ioctl"))

    def test_conflicting_header_bindings_keep_command_and_tu_provenance(self):
        merged = self.merge()
        facts = [fact for fact in merged["facts"] if fact["name"] == "shared_fops"]

        self.assertEqual(len(facts), 3)
        self.assertEqual(len({fact["command_id"] for fact in facts}), 3)
        bindings = {(fact["translation_unit"], fact["bindings"]["unlocked_ioctl"])
                    for fact in facts}
        self.assertEqual(bindings, {("first.c", "handler_one"),
                                   ("first.c", "handler_two"), ("second.c", "handler_two")})
        functions = [fn for fn in merged["functions"]
                     if fn["path"] == "shared.h" and fn["name"] == "handler_one"]
        self.assertEqual(len(functions), 3)
        self.assertEqual(len({fn["command_id"] for fn in functions}), 3)
        self.assertEqual(self.shared_interface(merged)["binding_state"], "SOURCE_CANDIDATE")
        self.assertEqual(self.shared_interface(self.batch), self.shared_interface(merged))
        # A partial analysis alone loses the conflicting TU's evidence.
        partial = self.shared_interface(self.parts[0])
        self.assertEqual((partial["binding_state"], partial["handler"]),
                         ("CLANG_CONFIRMED", "handler_two"))

    def test_config_mismatch_is_rejected(self):
        runs = self.changed_run(lambda manifest: manifest.update(config_sha256="wrong"))
        with self.assertRaisesRegex(ValueError, "[Cc]onfig"):
            self.merge(runs)

    def test_duplicate_result_and_ambiguous_expected_id_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "[Dd]uplicate"):
            self.merge(list(self.part_dirs) + [self.part_dirs[0]])
        build = copy.deepcopy(self.build)
        build["commands"].append(copy.deepcopy(build["commands"][0]))
        build_path = self.work / "duplicate-build.json"
        write_json(build_path, build)
        # Byte identity itself changes too; either violation must reject it.
        with self.assertRaises(ValueError):
            self.merge(build_path=build_path)

    def test_missing_command_is_detected_from_original_build(self):
        with self.assertRaisesRegex(ValueError, "[Mm]issing"):
            self.merge(self.part_dirs[1:])

    def test_orphan_evidence_is_rejected(self):
        runs = self.changed_run(lambda manifest: manifest["functions"][0].update(command_id="unknown"))
        with self.assertRaisesRegex(ValueError, "[Oo]rphan|command_id|[Cc]ommand reference"):
            self.merge(runs)

    def test_changed_evidence_hash_is_rejected(self):
        runs = self.changed_run(lambda manifest: manifest["facts"][0].update(source_sha256="wrong"))
        with self.assertRaisesRegex(ValueError, "[Ss]ource.*hash|[Ee]vidence.*hash|Input hash mismatch"):
            self.merge(runs)


if __name__ == "__main__":
    unittest.main()

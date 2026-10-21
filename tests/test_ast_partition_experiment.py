"""Small-fixture experiment; this is not a production manifest merge API."""
import copy
import json
import os
import shutil
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

from gki_surface.analysis import Analyzer
from gki_surface.build import ast_command, extract_ast, import_build
from gki_surface.model import SCHEMA, digest
from gki_surface.source import index_tree


FIXTURE = Path(__file__).parent / "fixtures/mini"


def merge_for_experiment(build, parts):
    """Validate against the original build and retain every command's evidence.

    Intentionally in-memory and test-only. Compiler/header provenance and a
    bounded-memory implementation remain requirements for a production tool.
    """
    expected = {command["id"]: command for command in build["commands"]}
    if len(expected) != len(build["commands"]):
        raise ValueError("Duplicate expected command ID")
    entries, facts, functions = {}, defaultdict(list), defaultdict(list)
    for part in parts:
        if part["schema"] != SCHEMA or part["kind"] != "ast":
            raise ValueError("Incompatible AST schema or kind")
        if part["config_sha256"] != build["config"]["sha256"]:
            raise ValueError("Config mismatch")
        if Path(part["source_root"]).resolve() != Path(build["source_root"]).resolve():
            raise ValueError("Source root mismatch")
        local_ids = set()
        for entry in part["entries"]:
            command_id = entry["id"]
            if command_id in entries:
                raise ValueError(f"Duplicate command: {command_id}")
            if command_id not in expected:
                raise ValueError(f"Unexpected command: {command_id}")
            command = expected[command_id]
            for field in ("file", "source_sha256", "module"):
                if entry[field] != command[field]:
                    raise ValueError(f"Command metadata mismatch: {field}")
            if entry["command"] != ast_command(command):
                raise ValueError("Command arguments mismatch")
            entries[command_id] = entry
            local_ids.add(command_id)
        for field, grouped in (("facts", facts), ("functions", functions)):
            for fact in part[field]:
                command_id = fact["command_id"]
                if command_id not in local_ids:
                    raise ValueError("Orphan evidence reference")
                if fact["translation_unit"] != expected[command_id]["file"]:
                    raise ValueError("Translation unit mismatch")
                path = Path(build["source_root"]) / fact["path"]
                if fact["source_sha256"] != digest(path):
                    raise ValueError("Evidence source hash mismatch")
                grouped[command_id].append(fact)
    missing = [command_id for command_id in expected if command_id not in entries]
    if missing:
        raise ValueError(f"Missing expected commands: {missing}")
    return {
        "schema": SCHEMA, "kind": "ast", "source_root": build["source_root"],
        "config_sha256": build["config"]["sha256"],
        "entries": [entries[command_id] for command_id in expected],
        "facts": [fact for command_id in expected for fact in facts[command_id]],
        "functions": [fn for command_id in expected for fn in functions[command_id]],
    }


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
        cls.index = index_tree(cls.root)
        cls.batch = extract_ast(cls.build, cls.work / "batch")
        # Deliberately reverse group order. --file includes both first.c commands.
        cls.parts = [extract_ast(cls.build, cls.work / f"part-{i}", files=[name])
                     for i, name in enumerate(("second.c", "first.c", "interfaces.c"))]
        for manifest in [cls.batch] + cls.parts:
            if any(entry["status"] != "OK" for entry in manifest["entries"]):
                raise AssertionError(manifest["entries"])

    def shared_interface(self, ast):
        result = Analyzer(self.index, self.build, ast).run()
        return next(item for item in result["interfaces"]
                    if item["object"] == "shared_fops"
                    and item["operation"] == "unlocked_ioctl")

    def test_batch_and_partition_evidence_and_analysis_are_equivalent(self):
        merged = merge_for_experiment(self.build, self.parts)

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
        merged = merge_for_experiment(self.build, self.parts)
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
        parts = copy.deepcopy(self.parts)
        parts[0]["config_sha256"] = "wrong"
        with self.assertRaisesRegex(ValueError, "Config mismatch"):
            merge_for_experiment(self.build, parts)

    def test_duplicate_result_and_ambiguous_expected_id_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Duplicate command"):
            merge_for_experiment(self.build, self.parts + [self.parts[0]])
        build = copy.deepcopy(self.build)
        build["commands"].append(copy.deepcopy(build["commands"][0]))
        with self.assertRaisesRegex(ValueError, "Duplicate expected command ID"):
            merge_for_experiment(build, self.parts)

    def test_missing_command_is_detected_from_original_build(self):
        missing_id = self.parts[0]["entries"][0]["id"]
        with self.assertRaisesRegex(ValueError, f"Missing expected commands:.*{missing_id}"):
            merge_for_experiment(self.build, self.parts[1:])

    def test_orphan_evidence_is_rejected(self):
        parts = copy.deepcopy(self.parts)
        parts[0]["functions"][0]["command_id"] = "unknown"
        with self.assertRaisesRegex(ValueError, "Orphan evidence"):
            merge_for_experiment(self.build, parts)

    def test_changed_evidence_hash_is_rejected(self):
        parts = copy.deepcopy(self.parts)
        parts[0]["facts"][0]["source_sha256"] = "wrong"
        with self.assertRaisesRegex(ValueError, "Evidence source hash mismatch"):
            merge_for_experiment(self.build, parts)


if __name__ == "__main__":
    unittest.main()

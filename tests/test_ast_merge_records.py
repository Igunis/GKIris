"""The merge boundary validates the records the producer emits and Analyzer reads.

Hashes are deliberately re-sealed after mutations, so these tests exercise
record contents rather than stopping at byte-integrity checks.
"""
from __future__ import annotations

import json
import hashlib
import tempfile
import unittest
from pathlib import Path

from ast_merge_fixtures import (MergeFixture, reseal_events, reseal_manifest,
                                write_build_evidence, write_json)
from gki_surface.analysis import Analyzer
from gki_surface.ast_merge import merge_ast
from gki_surface.build import import_build
from gki_surface.source import index_tree


class AstMergeRecordTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.fixture = MergeFixture(self.root, command_count=1)
        self.run = self.fixture.make_run("run", [0])

    def fact(self):
        # Exactly the summarize_ast() fact plus extract_ast() provenance.
        command = self.fixture.build["commands"][0]
        return {"path": command["file"], "line": 1, "name": "fixture_fops",
                "struct": "file_operations", "bindings": {"unlocked_ioctl": "handler"},
                "command_id": command["id"], "translation_unit": command["file"],
                "source_sha256": command["source_sha256"]}

    def function(self):
        fact = self.fact()
        return {key: value for key, value in fact.items() if key not in {"struct", "bindings"}} | {
            "name": "handler", "trivial_stub": False,
            "calls": [{"kind": "DIRECT", "function": "callee", "line": 2},
                      {"kind": "TYPED_INDIRECT", "struct": "file_operations",
                       "field": "unlocked_ioctl", "object_expression": None, "line": None}]}

    def set_records(self, facts, functions):
        manifest = json.loads((self.run / "manifest.json").read_bytes())
        manifest.update(facts=facts, functions=functions)
        reseal_manifest(self.run, manifest)

    def merge(self, output):
        return merge_ast(self.fixture.build_path, [self.run],
                         self.fixture.write_provenance(), output)

    def rejected_record(self, kind, record, ordinal):
        self.set_records([record] if kind == "facts" else [],
                         [record] if kind == "functions" else [])
        output = self.root / f"rejected-{kind}-{ordinal}"
        with self.assertRaises(ValueError):
            self.merge(output)
        self.assertFalse(output.exists())

    def test_common_required_fields_and_types_rejected_with_matching_hashes(self):
        for kind, factory in (("facts", self.fact), ("functions", self.function)):
            ordinal = 0
            for key in ("path", "line", "name", "command_id", "translation_unit", "source_sha256"):
                for mutation in ("missing", "wrong_type"):
                    with self.subTest(kind=kind, field=key, mutation=mutation):
                        record = factory()
                        if mutation == "missing":
                            del record[key]
                        else:
                            record[key] = True if key == "line" else []
                        self.rejected_record(kind, record, ordinal)
                        ordinal += 1

    def test_fact_required_fields_and_bindings_rejected_with_matching_hashes(self):
        cases = []
        for key in ("struct", "bindings"):
            row = self.fact()
            del row[key]
            cases.append(row)
        for key, value in (("struct", []), ("bindings", []),
                           ("bindings", {"unlocked_ioctl": {"function": "handler"}}),
                           ("bindings", {"unlocked_ioctl": False})):
            cases.append(self.fact() | {key: value})
        for ordinal, record in enumerate(cases):
            with self.subTest(ordinal=ordinal):
                self.rejected_record("facts", record, ordinal)

    def test_function_and_call_required_fields_and_types_rejected(self):
        cases = []
        for key in ("trivial_stub", "calls"):
            row = self.function()
            del row[key]
            cases.append(row)
        for key, value in (("trivial_stub", 1), ("calls", {}), ("calls", ["bad"]),
                           ("calls", [{"kind": "UNKNOWN", "line": 1}])):
            cases.append(self.function() | {key: value})
        for call_index in (0, 1):
            call = self.function()["calls"][call_index]
            for key in call:
                for mutation in ("missing", "wrong_type"):
                    row = self.function()
                    if mutation == "missing":
                        del row["calls"][call_index][key]
                    else:
                        row["calls"][call_index][key] = True if key == "line" else []
                    cases.append(row)
        for ordinal, record in enumerate(cases):
            with self.subTest(ordinal=ordinal):
                self.rejected_record("functions", record, ordinal)

    def test_nullable_producer_values_and_unknown_extra_fields_preserved(self):
        fact = self.fact() | {"line": None, "bindings": {"unlocked_ioctl": None, "compat_ioctl": "0"},
                              "measurement_payload": "extra field is not stripped"}
        function = self.function() | {"line": None, "trivial_stub": True,
                                      "measurement_payload": "extra"}
        self.set_records([fact], [function])
        output = self.root / "valid"
        self.merge(output)
        merged = json.loads((output / "manifest.json").read_bytes())
        self.assertEqual(merged["facts"], [fact])
        self.assertEqual(merged["functions"], [function])


class AstMergeAnalyzerRecordTests(unittest.TestCase):
    def make_fixture(self, root):
        fixture = MergeFixture(root)
        for number in range(2):
            (fixture.source_root / f"unit-{number}.c").write_text(
                "struct file_operations { long (*unlocked_ioctl)(void *, unsigned int, unsigned long); };\n"
                f"static long handler_{number}(void *p, unsigned int c, unsigned long a) {{ return 0; }}\n"
                f"static const struct file_operations fixture_fops_{number} = {{ .unlocked_ioctl = handler_{number} }};\n")
        fixture.build = import_build(fixture.source_root, fixture.source_root / "config",
                                     fixture.db_path, [], "fixture", capture_git=False)
        write_json(fixture.build_path, fixture.build)
        fixture.build_evidence_path = write_build_evidence(fixture.build_path)
        facts, functions = [], []
        for number, command in enumerate(fixture.build["commands"]):
            common = {"command_id": command["id"], "translation_unit": command["file"],
                      "path": command["file"], "source_sha256": command["source_sha256"]}
            facts.append(common | {"line": 3, "name": f"fixture_fops_{number}",
                                   "struct": "file_operations", "bindings": {"unlocked_ioctl": f"handler_{number}"}})
            functions.append(common | {"line": 2, "name": f"handler_{number}",
                                       "trivial_stub": True, "calls": []})
        return fixture, facts, functions

    def test_normal_merged_records_are_directly_consumed_by_analyzer(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture, facts, functions = self.make_fixture(Path(temporary))
            a = fixture.make_run("a", [0], facts=facts, functions=functions)
            b = fixture.make_run("b", [1], facts=facts, functions=functions)
            out = fixture.root / "merged"
            merge_ast(fixture.build_path, [b, a], fixture.write_provenance(), out)
            merged = json.loads((out / "manifest.json").read_bytes())
            analyzer = Analyzer(index_tree(fixture.source_root), fixture.build, merged)
            self.assertEqual(len(analyzer.ast_bindings), 2)
            interfaces = analyzer.run()["interfaces"]
            self.assertEqual(len(interfaces), 2)
            self.assertTrue(all(row["binding_state"] == "CLANG_CONFIRMED" for row in interfaces))

    def test_postprocess_error_keeps_records_but_analyzer_uses_only_ok_command(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture, facts, functions = self.make_fixture(Path(temporary))
            a = fixture.make_run("a", [0], facts=facts, functions=functions)
            b = fixture.make_run("b", [1], facts=facts, functions=functions)
            # A failed checkpoint/summarizer may have retained some valid facts.
            # Its observed compiler success remains true; final AST status differs.
            manifest = json.loads((b / "manifest.json").read_bytes())
            message = "post-processing failed after collecting partial evidence"
            manifest["entries"][0].update(status="AST_ERROR", error=message)
            reseal_manifest(b, manifest)
            events = [json.loads(line) for line in (b / "run-events.jsonl").read_bytes().splitlines()]
            terminal = next(row for row in events if row.get("phase") == "FINISHED")
            terminal["delta"].update(status="AST_ERROR", error=message, error_type="ValueError")
            summary = json.loads((b / "run-record.json").read_bytes())
            summary["counts"] = {"AST_ERROR": 1}
            write_json(b / "run-record.json", summary)
            reseal_events(b, events)
            out = fixture.root / "merged"
            result = merge_ast(fixture.build_path, [b, a], fixture.write_provenance(), out)
            self.assertFalse(result["all_build_commands_ok"])
            merged = json.loads((out / "manifest.json").read_bytes())
            self.assertEqual(merged["facts"], facts)
            self.assertEqual(merged["functions"], functions)
            analyzer = Analyzer(index_tree(fixture.source_root), fixture.build, merged)
            self.assertEqual(list(analyzer.ast_bindings), [("unit-0.c", "fixture_fops_0", "file_operations")])
            self.assertEqual(list(analyzer.ast_stubs), [("unit-0.c", "handler_0")])
            interfaces = {row["object"]: row for row in analyzer.run()["interfaces"]}
            self.assertEqual(interfaces["fixture_fops_0"]["binding_state"], "CLANG_CONFIRMED")
            self.assertEqual(interfaces["fixture_fops_1"]["binding_state"], "SOURCE_CANDIDATE")

    def test_header_path_with_matching_translation_unit_and_line(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture, facts, _ = self.make_fixture(Path(temporary))
            header = fixture.source_root / "header.h"
            header.write_text("/* A preceding declaration's reported file. */\n")
            index = index_tree(fixture.source_root)
            fact = facts[0] | {"path": "header.h",
                               "source_sha256": hashlib.sha256(header.read_bytes()).hexdigest()}
            command = fixture.build["commands"][0]
            entry = {key: command[key] for key in ("id", "file", "source_sha256", "module")}
            entry["status"] = "OK"
            ast = {"source_root": str(fixture.source_root),
                   "config_sha256": fixture.build["config"]["sha256"],
                   "entries": [entry], "facts": [fact], "functions": []}
            with Analyzer(index, fixture.build, ast) as analyzer:
                interfaces = {row["object"]: row for row in analyzer.run()["interfaces"]}
            self.assertEqual(interfaces["fixture_fops_0"]["binding_state"], "CLANG_CONFIRMED")
            self.assertEqual(interfaces["fixture_fops_1"]["binding_state"], "SOURCE_CANDIDATE")

            ast["facts"] = [fact | {"line": fact["line"] + 1}]
            with Analyzer(index, fixture.build, ast) as analyzer:
                interfaces = {row["object"]: row for row in analyzer.run()["interfaces"]}
            self.assertEqual(interfaces["fixture_fops_0"]["binding_state"], "SOURCE_CANDIDATE")


if __name__ == "__main__":
    unittest.main()

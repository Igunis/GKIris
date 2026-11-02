"""Acceptance/refusal tests for the production merge API; never launches Clang."""
from __future__ import annotations

import copy
import errno
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ast_merge_fixtures import (MergeFixture, ref, reseal_events, reseal_evidence,
                                reseal_manifest, write_build_evidence, write_json,
                                write_run_evidence)
from gki_surface import ast_merge
from gki_surface.ast_recovery import recover_run
from gki_surface.ast_run import AstRunRecord
from gki_surface.build import ast_command, import_build
from gki_surface.model import digest


class AstMergeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.fixture = MergeFixture(self.root)
        self.a = self.fixture.make_run("part-a", [0], facts=[self.fixture.fact(0)])
        self.b = self.fixture.make_run("part-b", [1], facts=[self.fixture.fact(1)])
        self.out = self.root / "merged"

    def merge(self, runs=None, provenance=None):
        runs = [self.a, self.b] if runs is None else runs
        provenance = self.fixture.write_provenance(runs) if provenance is None else provenance
        return ast_merge.merge_ast(self.fixture.build_path, runs, provenance, self.out)

    def snapshot(self):
        return {str(path.relative_to(self.root)): path.read_bytes()
                for path in self.root.rglob("*") if path.is_file()}

    def rejected(self, runs=None, provenance=None):
        runs = [self.a, self.b] if runs is None else runs
        provenance = self.fixture.write_provenance(runs) if provenance is None else provenance
        before = self.snapshot()
        with self.assertRaises((ValueError, OSError)):
            self.merge(runs, provenance)
        self.assertFalse(self.out.exists(), "A refused merge must not publish an output directory")
        after = self.snapshot()
        for name, raw in before.items():
            self.assertEqual(after.get(name), raw, f"Input changed: {name}")

    def manifest(self, run=None):
        return json.loads(((run or self.a) / "manifest.json").read_bytes())

    def evidence(self, run=None):
        run = run or self.a
        return json.loads((self.root / f"{run.name}-evidence.json").read_bytes())

    def rewrite_input(self, change):
        path = self.a / "run-input.json"
        value = json.loads(path.read_bytes())
        change(value)
        write_json(path, value)
        summary_path = self.a / "run-record.json"
        summary = json.loads(summary_path.read_bytes())
        summary["input"]["sha256"] = digest(path)
        write_json(summary_path, summary)
        events = self.events()
        events[0]["input_sha256"] = digest(path)
        reseal_events(self.a, events)

    def events(self, run=None):
        return [json.loads(line) for line in ((run or self.a) / "run-events.jsonl").read_bytes().splitlines()]

    def test_complete_parts_restore_original_order_and_all_evidence(self):
        self.merge([self.b, self.a])
        merged = self.manifest(self.out)
        self.assertEqual([row["id"] for row in merged["entries"]],
                         [row["id"] for row in self.fixture.build["commands"]])
        self.assertEqual(merged["facts"], [self.fixture.fact(0), self.fixture.fact(1)])
        self.assertEqual(set(merged), set(self.manifest()))
        report = json.loads((self.out / "merge-report.json").read_bytes())
        self.assertIsInstance(report, dict)
        self.assertGreater(len(report), 3)
        for row, original in zip(merged["entries"], [self.a, self.b]):
            self.assertEqual(Path(row["stderr"]).parent, original)
            self.assertTrue(Path(row["stderr"]).is_file())

    def test_command_internal_order_and_identically_named_evidence_are_preserved(self):
        facts = [self.fixture.fact(0, line=3), self.fixture.fact(0, line=1),
                 self.fixture.fact(0, line=3)]
        run = self.fixture.make_run("order", [0], facts=facts)
        self.merge([run, self.b])
        self.assertEqual(self.manifest(self.out)["facts"][:3], facts)

    def test_recorded_compile_and_ast_errors_are_preserved_without_invented_fields(self):
        errors = self.fixture.make_run("errors", [0, 1], statuses=["COMPILER_ERROR", "AST_ERROR"])
        self.merge([errors])
        rows = self.manifest(self.out)["entries"]
        self.assertEqual([row["status"] for row in rows], ["COMPILER_ERROR", "AST_ERROR"])
        self.assertEqual(rows[0]["returncode"], 1)
        self.assertNotIn("returncode", rows[1])
        self.assertNotIn("stderr", rows[1])
        self.assertNotIn("command", rows[1])
        self.assertEqual(self.manifest(self.out)["entries"], self.manifest(errors)["entries"])

    def test_nonexecuted_ast_errors_allow_empty_tool_evidence(self):
        errors = self.fixture.make_run("no-tool", [0, 1], statuses=["AST_ERROR", "AST_ERROR"],
                                       evidence_transform=lambda value: value.update(tools=[]))
        result = self.merge([errors])
        self.assertFalse(result["all_build_commands_ok"])
        self.assertEqual(result["counts"]["AST_ERROR"], 2)
        commands = json.loads((self.out / "merge-report.json").read_bytes())["commands"]
        for command in commands:
            self.assertNotIn("process_returncode", command)
            self.assertNotIn("stderr", command)

    def test_postprocess_ast_error_keeps_observed_zero_exit_code_and_stderr(self):
        manifest = self.manifest()
        message = "synthetic post-processing failure after successful compiler"
        manifest["entries"][0].update(status="AST_ERROR", error=message)
        reseal_manifest(self.a, manifest)
        events = self.events()
        finished = next(row for row in events if row.get("phase") == "FINISHED")
        finished["delta"].update(status="AST_ERROR", error=message, error_type="ValueError")
        summary_path = self.a / "run-record.json"
        summary = json.loads(summary_path.read_bytes())
        summary["counts"] = {"AST_ERROR": 1}
        write_json(summary_path, summary)
        reseal_events(self.a, events)
        # The source was processed by Clang but no facts were committed by the
        # failed summarizer. Do not let a failed command claim AST evidence.
        manifest["facts"] = []
        reseal_manifest(self.a, manifest)
        result = self.merge()
        entry = self.manifest(self.out)["entries"][0]
        self.assertEqual((entry["status"], entry["returncode"], entry["error"]),
                         ("AST_ERROR", 0, message))
        self.assertTrue(Path(entry["stderr"]).is_file())
        self.assertFalse(result["all_build_commands_ok"])

    def test_original_database_exclusions_remain_unverified_without_fixed_counts(self):
        fixture = MergeFixture(self.root / "with-exclusion")
        outside = fixture.root / "build-output/generated.c"
        outside.parent.mkdir()
        outside.write_text("int generated_value;\n")
        rows = json.loads(fixture.db_path.read_bytes())
        rows.append({"directory": str(outside.parent), "file": outside.name,
                     "arguments": [str(fixture.compiler), "-c", outside.name]})
        write_json(fixture.db_path, rows)
        fixture.build = import_build(fixture.source_root, fixture.source_root / "config",
                                     fixture.db_path, [], "fixture", capture_git=False)
        write_json(fixture.build_path, fixture.build)
        fixture.build_evidence_path = write_build_evidence(fixture.build_path)
        run = fixture.make_run("all-imported", [0, 1])
        result = ast_merge.merge_ast(fixture.build_path, [run], fixture.write_provenance(), self.out)
        self.assertEqual((result["build_command_count"], result["original_database_count"],
                          result["excluded_count"]), (2, 3, 1))
        self.assertTrue(result["all_build_commands_ok"])
        self.assertFalse(result["original_database_complete"])
        report = json.loads((self.out / "merge-report.json").read_bytes())
        self.assertEqual(report["excluded"][0]["reason"], "OUTSIDE_COMMON_SOURCE")
        self.assertEqual(report["excluded"][0]["ast_status"], "NOT_SCHEDULED")

    def test_failed_command_cannot_claim_successful_ast_evidence(self):
        errors = self.fixture.make_run("bad-facts", [0, 1], statuses=["COMPILER_ERROR", "OK"],
                                       facts=[self.fixture.fact(0)])
        self.rejected([errors])

    def test_missing_absolute_compiler_keeps_unavailable_launcher_without_invented_exit(self):
        fixture = MergeFixture(self.root / "missing-compiler", command_count=1)
        rows = json.loads(fixture.db_path.read_bytes())
        missing = fixture.root / "not-installed/clang"
        rows[0]["arguments"][0] = str(missing)
        write_json(fixture.db_path, rows)
        fixture.build = import_build(fixture.source_root, fixture.source_root / "config", fixture.db_path,
                                     [], "fixture", capture_git=False)
        write_json(fixture.build_path, fixture.build)
        fixture.build_evidence_path = write_build_evidence(fixture.build_path)
        evidence = write_run_evidence(fixture.build_path, fixture.build_evidence_path, [0],
                                       fixture.root / "missing-evidence.json", tools=[])
        run_dir = fixture.root / "missing-run"
        run_dir.mkdir()
        command = fixture.build["commands"][0]
        run = AstRunRecord(fixture.build, run_dir, [(0, command)], 180,
                           dict(ref(fixture.build_path), representation="FILE_BYTES"), [evidence])
        current = run.prepare(0, command, 0)
        argv = ast_command(command)
        run.prepared(current, argv)
        stderr = run_dir / "missing.stderr"
        stderr.write_text("")
        run.starting(current, stderr)
        error = FileNotFoundError(2, "No such file or directory", str(missing))
        entry = {key: command[key] for key in ("id", "file", "source_sha256", "module")}
        entry.update(command=argv, status="AST_ERROR", error=str(error))
        run.completed(current, entry, error)
        manifest = {"schema": "gki-surface/1", "kind": "ast", "source_root": fixture.build["source_root"],
                    "config_sha256": fixture.build["config"]["sha256"],
                    "entries": [entry], "facts": [], "functions": []}
        run.checkpoint(manifest)
        run.finish("FINISHED")
        result = ast_merge.merge_ast(fixture.build_path, [run_dir], fixture.write_provenance([run_dir]), self.out)
        self.assertFalse(result["all_build_commands_ok"])
        self.assertEqual(self.manifest(self.out)["entries"], [entry])
        self.assertNotIn("returncode", self.manifest(self.out)["entries"][0])
        self.assertFalse(missing.exists())

    def test_run_cannot_borrow_generated_header_declaration_from_another_run(self):
        fixture = MergeFixture(self.root / "headers-per-run")
        rows = json.loads(fixture.db_path.read_bytes())
        for row in rows:
            row["arguments"].extend(["-I", str(fixture.generated_roots[0])])
        write_json(fixture.db_path, rows)
        fixture.build = import_build(fixture.source_root, fixture.source_root / "config", fixture.db_path,
                                     [], "fixture", capture_git=False)
        write_json(fixture.build_path, fixture.build)
        fixture.build_evidence_path = write_build_evidence(fixture.build_path)
        a = fixture.make_run("a", [0])
        b = fixture.make_run("b", [1], evidence_transform=lambda row: row.update(
            generated_roots=[], generated_headers=[]))
        with self.assertRaises(ValueError):
            ast_merge.merge_ast(fixture.build_path, [a, b], fixture.write_provenance(), self.out)
        self.assertFalse(self.out.exists())

    def test_successful_manifest_must_preserve_observed_stderr_and_boolean_module(self):
        original = self.manifest()
        for mutation in ("missing_stderr", "module_is_integer"):
            with self.subTest(mutation=mutation):
                changed = copy.deepcopy(original)
                if mutation == "missing_stderr":
                    del changed["entries"][0]["stderr"]
                else:
                    changed["entries"][0]["module"] = 0
                reseal_manifest(self.a, changed)
                self.rejected()
        reseal_manifest(self.a, original)

    def test_successful_command_cannot_erase_stderr_from_both_manifest_and_journal(self):
        manifest = self.manifest()
        del manifest["entries"][0]["stderr"]
        reseal_manifest(self.a, manifest)
        events = self.events()
        for event in events:
            if event.get("event") == "COMMAND":
                event["delta"].pop("stderr", None)
        reseal_events(self.a, events)
        self.assertEqual(recover_run(self.a)["state"], "FINISHED")
        self.rejected()

    def test_successful_process_requires_matching_compiler_status_observation(self):
        events = self.events()
        exited = next(row for row in events if row.get("phase") == "PROCESS_EXITED")
        del exited["delta"]["compiler_status"]
        reseal_events(self.a, events)
        self.assertEqual(recover_run(self.a)["state"], "FINISHED")
        self.rejected()

    def test_tool_real_binary_must_be_linked_to_launcher(self):
        evidence = self.evidence()
        evidence["tools"][0]["real_binary"] = ref(self.fixture.build_path)
        reseal_evidence(self.a, evidence)
        self.rejected()

    def successful_process_ast_error(self):
        manifest = self.manifest()
        message = "synthetic output cleanup failure after facts were collected"
        manifest["entries"][0].update(status="AST_ERROR", error=message)
        reseal_manifest(self.a, manifest)
        events = self.events()
        finished = next(row for row in events if row.get("phase") == "FINISHED")
        finished["delta"].update(status="AST_ERROR", error=message, error_type="OSError")
        summary_path = self.a / "run-record.json"
        summary = json.loads(summary_path.read_bytes())
        summary["counts"] = {"AST_ERROR": 1}
        write_json(summary_path, summary)
        reseal_events(self.a, events)
        return manifest

    def test_postprocessing_error_keeps_already_collected_facts(self):
        manifest = self.successful_process_ast_error()
        result = self.merge()
        merged = self.manifest(self.out)
        self.assertFalse(result["all_build_commands_ok"])
        self.assertEqual(merged["entries"][0]["returncode"], 0)
        self.assertEqual(merged["facts"][0], manifest["facts"][0])

    def test_postprocessing_error_cannot_drop_observed_returncode(self):
        manifest = self.successful_process_ast_error()
        del manifest["entries"][0]["returncode"]
        reseal_manifest(self.a, manifest)
        self.rejected()

    def test_timeout_ast_error_can_lack_manifest_returncode_but_keeps_journal_code(self):
        manifest = self.successful_process_ast_error()
        manifest["facts"] = []
        manifest["entries"][0].pop("returncode")
        manifest["entries"][0].pop("stderr")
        message = "synthetic timeout"
        manifest["entries"][0]["error"] = message
        reseal_manifest(self.a, manifest)
        events = self.events()
        exited = next(row for row in events if row.get("phase") == "PROCESS_EXITED")
        exited["delta"] = {"process_returncode": -9, "timed_out": True}
        finished = next(row for row in events if row.get("phase") == "FINISHED")
        finished["delta"].update(error_type="TimeoutExpired", error=message)
        reseal_events(self.a, events)
        result = self.merge()
        entry = self.manifest(self.out)["entries"][0]
        self.assertFalse(result["all_build_commands_ok"])
        self.assertNotIn("returncode", entry)
        command = json.loads((self.out / "merge-report.json").read_bytes())["commands"][0]
        self.assertEqual(command["process_returncode"], -9)

    def test_missing_part_is_refused_against_whole_original_build(self):
        self.rejected([self.a])

    def test_duplicate_run_is_refused(self):
        self.rejected([self.a, self.b, self.a])

    def test_overlapping_distinct_runs_are_refused(self):
        repeated = self.fixture.make_run("repeat-a", [0])
        self.rejected([self.a, repeated, self.b])

    def test_original_build_id_collision_is_refused(self):
        value = copy.deepcopy(self.fixture.build)
        value["commands"][1]["id"] = value["commands"][0]["id"]
        write_json(self.fixture.build_path, value)
        self.rejected()

    def test_unknown_provenance_format_profile_and_version_are_refused(self):
        path = self.fixture.write_provenance()
        original = json.loads(path.read_bytes())
        for key, value in (("format", "unknown"), ("version", 2), ("version", True),
                           ("profile", "trust-my-hashes")):
            with self.subTest(key=key, value=value):
                changed = copy.deepcopy(original)
                changed[key] = value
                write_json(path, changed)
                self.rejected(provenance=path)

    def test_missing_required_provenance_field_is_refused(self):
        path = self.fixture.write_provenance()
        original = json.loads(path.read_bytes())
        for key in ("build", "build_evidence", "runs"):
            with self.subTest(key=key):
                changed = copy.deepcopy(original)
                del changed[key]
                write_json(path, changed)
                self.rejected(provenance=path)

    def test_unobserved_replacement_run_evidence_is_refused(self):
        path = self.fixture.write_provenance()
        value = json.loads(path.read_bytes())
        replacement = write_json(self.root / "replacement.json", self.evidence())
        value["runs"][0]["evidence"] = ref(replacement)
        write_json(path, value)
        self.rejected(provenance=path)

    def test_wrong_run_identity_is_refused(self):
        path = self.fixture.write_provenance()
        value = json.loads(path.read_bytes())
        value["runs"][0]["run_id"] = "another-run"
        write_json(path, value)
        self.rejected(provenance=path)

    def test_matching_hash_does_not_approve_wrong_run_evidence_content(self):
        original = self.evidence()
        variants = [("source_root", str(self.root)), ("format", "wrong"), ("version", 2)]
        for key, value in variants:
            with self.subTest(field=key):
                changed = copy.deepcopy(original)
                changed[key] = value
                reseal_evidence(self.a, changed)
                self.rejected()
        reseal_evidence(self.a, original)

    def test_run_evidence_command_mapping_is_checked(self):
        original = self.evidence()
        for field, value in (("build_command_index", 1), ("id", "orphan"),
                             ("file", "unit-1.c"), ("directory", str(self.root)),
                             ("source_sha256", "0" * 64), ("compiler_override", "/other/clang")):
            with self.subTest(field=field):
                changed = copy.deepcopy(original)
                changed["commands"][0][field] = value
                reseal_evidence(self.a, changed)
                self.rejected()
        reseal_evidence(self.a, original)

    def test_tool_version_and_launcher_evidence_are_content_checked(self):
        original = self.evidence()
        variants = []
        for field, value in (("exit_code", 1), ("stdout", "")):
            changed = copy.deepcopy(original)
            changed["tools"][0]["version"][field] = value
            variants.append(changed)
        changed = copy.deepcopy(original)
        changed["tools"] = []
        variants.append(changed)
        changed = copy.deepcopy(original)
        changed["tools"][0]["launcher"] = ref(self.fixture.build_path)
        variants.append(changed)
        for number, value in enumerate(variants):
            with self.subTest(number=number):
                reseal_evidence(self.a, value)
                self.rejected()
        reseal_evidence(self.a, original)

    def test_generated_header_inventory_and_content_are_checked(self):
        original = self.evidence()
        for mutation in ("omit_header", "omit_root", "wrong_hash"):
            with self.subTest(mutation=mutation):
                value = copy.deepcopy(original)
                if mutation == "omit_header":
                    value["generated_headers"] = []
                elif mutation == "omit_root":
                    value["generated_roots"] = []
                else:
                    value["generated_headers"][0]["sha256"] = "0" * 64
                reseal_evidence(self.a, value)
                self.rejected()
        reseal_evidence(self.a, original)

    def test_changed_generated_header_is_refused(self):
        path = self.fixture.generated_roots[0] / "fixture.h"
        path.write_text("#define FIXTURE 2\n")
        self.rejected()

    def test_build_evidence_content_is_checked_with_matching_hashes(self):
        evidence_path = self.fixture.build_evidence_path
        value = json.loads(evidence_path.read_bytes())
        value["invocation"]["exit_code"] = 1
        write_json(evidence_path, value)
        for run in (self.a, self.b):
            evidence = self.evidence(run)
            evidence["build_evidence"] = ref(evidence_path)
            reseal_evidence(run, evidence)
        self.rejected()

    def test_build_config_values_must_match_referenced_config_content(self):
        fixture = MergeFixture(self.root / "wrong-config-values")
        fixture.build["config"]["values"]["CONFIG_DEMO"] = "n"
        write_json(fixture.build_path, fixture.build)
        fixture.build_evidence_path = write_build_evidence(fixture.build_path)
        run = fixture.make_run("all", [0, 1])
        with self.assertRaises(ValueError):
            ast_merge.merge_ast(fixture.build_path, [run], fixture.write_provenance(), self.out)
        self.assertFalse(self.out.exists())

    def test_input_command_identity_arguments_and_directories_are_checked(self):
        original = json.loads((self.a / "run-input.json").read_bytes())
        changes = [("id", "unknown-command"), ("file", "unit-1.c"),
                   ("arguments", [str(self.fixture.compiler), "-c", "different.c"]),
                   ("requested_directory", str(self.root)), ("directory", str(self.root)),
                   ("build_command_index", 12)]
        for field, value in changes:
            with self.subTest(field=field):
                self.rewrite_input(lambda data: data["commands"][0].update({field: value}))
                self.rejected()
                self.rewrite_input(lambda data: data.update(copy.deepcopy(original)))

    def test_in_memory_build_reference_is_not_a_file_bytes_reference(self):
        self.rewrite_input(lambda data: data["header"]["build_input"].update(
            representation="IN_MEMORY_CANONICAL_JSON"))
        self.rejected()

    def test_manifest_metadata_and_entry_content_checked_even_when_hashes_match(self):
        original = self.manifest()
        for field, value in (("schema", "wrong"), ("kind", "analysis"),
                             ("source_root", str(self.root)), ("config_sha256", "0" * 64)):
            with self.subTest(field=field):
                changed = copy.deepcopy(original)
                changed[field] = value
                reseal_manifest(self.a, changed)
                self.rejected()
        reseal_manifest(self.a, original)
        for field, value in (("id", "orphan"), ("file", "unit-1.c"),
                             ("source_sha256", "0" * 64), ("module", True),
                             ("status", "COMPILER_ERROR"), ("returncode", 9),
                             ("command", ["clang", "other.c"]),
                             ("stderr", str(self.b / "elsewhere.stderr"))):
            with self.subTest(entry_field=field):
                changed = copy.deepcopy(original)
                changed["entries"][0][field] = value
                reseal_manifest(self.a, changed)
                self.rejected()
        reseal_manifest(self.a, original)

    def test_orphan_tu_and_source_hash_in_both_evidence_arrays_are_refused(self):
        original = self.manifest()
        for array in ("facts", "functions"):
            for field, value in (("command_id", "orphan"), ("translation_unit", "unit-1.c"),
                                 ("source_sha256", "0" * 64), ("path", "../outside.c")):
                with self.subTest(array=array, field=field):
                    changed = copy.deepcopy(original)
                    changed[array] = [self.fixture.fact(0, **{field: value})]
                    reseal_manifest(self.a, changed)
                    self.rejected()
        reseal_manifest(self.a, original)

    def test_missing_stderr_and_changed_stderr_are_refused(self):
        path = Path(self.manifest()["entries"][0]["stderr"])
        path.write_text("changed after execution\n")
        self.rejected()
        path.unlink()
        self.rejected()

    def test_relative_stderr_uses_recorded_cli_directory_and_preserves_original_file(self):
        manifest = self.manifest()
        original = Path(manifest["entries"][0]["stderr"])
        original_reference = ref(original)
        cli_directory = json.loads((self.a / "run-input.json").read_bytes())["header"]["cli_directory"]
        manifest["entries"][0]["stderr"] = os.path.relpath(original, cli_directory)
        self.assertFalse(Path(manifest["entries"][0]["stderr"]).is_absolute())
        reseal_manifest(self.a, manifest)
        self.merge()
        merged = self.manifest(self.out)
        self.assertTrue(Path(merged["entries"][0]["stderr"]).is_absolute())
        self.assertEqual(ref(Path(merged["entries"][0]["stderr"])), original_reference)
        self.assertEqual(ref(original), original_reference)

    def test_nonobject_fact_or_function_is_refused(self):
        original = self.manifest()
        for field in ("facts", "functions"):
            with self.subTest(field=field):
                manifest = copy.deepcopy(original)
                manifest[field] = [None]
                reseal_manifest(self.a, manifest)
                self.rejected()
        reseal_manifest(self.a, original)

    def test_incomplete_run_is_refused_despite_completed_commands(self):
        events = self.events()[:-1]
        summary = json.loads((self.a / "run-record.json").read_bytes())
        summary["state"] = "RUNNING"
        write_json(self.a / "run-record.json", summary)
        reseal_events(self.a, events)
        self.assertEqual(recover_run(self.a)["state"], "INCOMPLETE")
        self.rejected()

    def test_interrupted_run_is_refused(self):
        events = self.events()
        events[-1]["state"] = "INTERRUPTED"
        summary = json.loads((self.a / "run-record.json").read_bytes())
        summary["state"] = "INTERRUPTED"
        write_json(self.a / "run-record.json", summary)
        reseal_events(self.a, events)
        self.assertEqual(recover_run(self.a)["state"], "INTERRUPTED")
        self.rejected()

    def test_journal_tail_is_refused(self):
        provenance = self.fixture.write_provenance()
        with (self.a / "run-events.jsonl").open("ab") as stream:
            stream.write(b'{"seq":')
        self.rejected(provenance=provenance)

    def test_wrong_terminal_counts_are_refused(self):
        summary_path = self.a / "run-record.json"
        summary = json.loads(summary_path.read_bytes())
        summary["counts"] = {"OK": 8}
        write_json(summary_path, summary)
        self.rejected()

    def test_existing_output_is_preserved(self):
        self.out.mkdir()
        sentinel = self.out / "sentinel"
        sentinel.write_text("existing result\n")
        self.fixture.write_provenance()
        before = self.snapshot()
        with self.assertRaises((ValueError, OSError)):
            self.merge()
        self.assertEqual(self.snapshot(), before)

    def test_write_failure_does_not_publish_or_change_inputs(self):
        with patch.object(ast_merge.Merger, "write_output", side_effect=OSError("injected output write")):
            self.rejected()

    def test_report_write_failure_discards_the_already_written_manifest(self):
        original_open = Path.open
        def fail_report(path, mode="r", *args, **kwargs):
            if path.name == "merge-report.json" and "w" in mode:
                raise OSError("injected report write failure")
            return original_open(path, mode, *args, **kwargs)
        with patch.object(Path, "open", fail_report):
            self.rejected()

    def test_publish_failure_does_not_publish_or_change_inputs(self):
        with patch.object(ast_merge, "publish_directory", side_effect=OSError("injected publish")):
            self.rejected()

    def test_concurrent_output_claim_is_preserved(self):
        real_publish = ast_merge.publish_directory
        def claim(stage, out):
            out.mkdir()
            (out / "owner").write_text("another writer\n")
            return real_publish(stage, out)
        with patch.object(ast_merge, "publish_directory", side_effect=claim):
            with self.assertRaises((ValueError, OSError)):
                self.merge()
        self.assertEqual((self.out / "owner").read_text(), "another writer\n")
        self.assertFalse((self.out / "manifest.json").exists())
        self.assertFalse((self.out / "merge-report.json").exists())

    def test_input_changed_before_publication_is_detected(self):
        original_verify = ast_merge.CheckedInputs.verify
        original_write_output = ast_merge.Merger.write_output
        def write_and_mutate(merger, *args, **kwargs):
            result = original_write_output(merger, *args, **kwargs)
            self.fixture.build_path.write_bytes(self.fixture.build_path.read_bytes() + b" ")
            return result
        with patch.object(ast_merge.Merger, "write_output", write_and_mutate), \
                patch.object(ast_merge.CheckedInputs, "verify", original_verify):
            with self.assertRaises((ValueError, OSError)):
                self.merge()
        self.assertFalse(self.out.exists())

    def cli(self, runs):
        from gki_surface.cli import main
        args = ["ast-merge", "--build", str(self.fixture.build_path),
                "--provenance", str(self.fixture.write_provenance(runs)),
                "--output-dir", str(self.out)]
        for run in runs:
            args += ["--run", str(run)]
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            result = main(args)
        return result, stdout.getvalue(), stderr.getvalue()

    def test_cli_returns_zero_for_valid_all_ok_merge(self):
        code, stdout, stderr = self.cli([self.a, self.b])
        self.assertEqual((code, stderr), (0, ""))
        self.assertTrue(json.loads(stdout)["all_build_commands_ok"])
        self.assertTrue((self.out / "manifest.json").is_file())

    def test_cli_returns_one_for_valid_merge_with_command_errors(self):
        errors = self.fixture.make_run("cli-errors", [0, 1], statuses=["AST_ERROR", "COMPILER_ERROR"])
        code, stdout, stderr = self.cli([errors])
        self.assertEqual((code, stderr), (1, ""))
        self.assertFalse(json.loads(stdout)["all_build_commands_ok"])
        self.assertEqual(json.loads(stdout)["validation_status"], "VALID")
        self.assertTrue((self.out / "manifest.json").is_file())

    def test_cli_returns_two_for_refusal_and_does_not_publish(self):
        code, stdout, stderr = self.cli([self.a])
        self.assertEqual((code, stdout), (2, ""))
        self.assertIn("Missing expected commands", stderr)
        self.assertFalse(self.out.exists())


class PublishDirectoryTests(unittest.TestCase):
    def test_unsupported_no_replace_operation_has_no_overwrite_fallback(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            stage, out = root / "stage", root / "out"
            stage.mkdir()
            (stage / "manifest.json").write_text("complete")
            for failure in ("missing_symbol", errno.ENOSYS, errno.EINVAL):
                with self.subTest(failure=failure):
                    libc = (SimpleNamespace() if failure == "missing_symbol" else
                            SimpleNamespace(renameat2=Mock(return_value=-1)))
                    code = errno.ENOTSUP if failure == "missing_symbol" else failure
                    with patch.object(ast_merge.ctypes, "CDLL", return_value=libc), \
                            patch.object(ast_merge.ctypes, "get_errno", return_value=code), \
                            patch.object(ast_merge.os, "rename") as rename, \
                            patch.object(ast_merge.os, "replace") as replace:
                        with self.assertRaises(OSError) as raised:
                            ast_merge.publish_directory(stage, out)
                        self.assertEqual(raised.exception.errno, code)
                        rename.assert_not_called()
                        replace.assert_not_called()
                    self.assertTrue(stage.exists())
                    self.assertFalse(out.exists())

    def test_success_is_a_whole_directory_move(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            stage, out = root / "stage", root / "out"
            stage.mkdir()
            (stage / "manifest.json").write_text("manifest")
            (stage / "merge-report.json").write_text("report")
            ast_merge.publish_directory(stage, out)
            self.assertFalse(stage.exists())
            self.assertEqual(sorted(path.name for path in out.iterdir()),
                             ["manifest.json", "merge-report.json"])

    def test_existing_empty_directory_is_not_replaced(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            stage, out = root / "stage", root / "out"
            stage.mkdir()
            out.mkdir()
            (stage / "new").write_text("new")
            with self.assertRaises(OSError):
                ast_merge.publish_directory(stage, out)
            self.assertTrue(stage.is_dir())
            self.assertEqual(list(out.iterdir()), [])

    def test_existing_symlink_is_not_replaced(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            stage, out, target = root / "stage", root / "out", root / "target"
            stage.mkdir()
            target.mkdir()
            out.symlink_to(target, target_is_directory=True)
            with self.assertRaises(OSError):
                ast_merge.publish_directory(stage, out)
            self.assertTrue(out.is_symlink())
            self.assertTrue(stage.is_dir())


if __name__ == "__main__":
    unittest.main()

import errno
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, call, patch

from gki_surface.build import extract_ast, import_build, load_commands
from gki_surface.model import digest, write_json
from gki_surface.ast_recovery import recover_run


def read_record(out):
    """Test-only materialized view; production recovery streams via callbacks."""
    commands, observations = [], []
    recovered = recover_run(out, on_command=commands.append, on_observation=observations.append)
    run = {**recovered.get("header", {}), **recovered["summary"], **recovered,
           "commands": commands, "input_references": [], "evidence": {}}
    for event in observations:
        info = event["observation"]
        run["evidence"][info["reference"]] = info
        run["input_references"].append({**info, "role": event["role"]})
    for command in commands:
        for field in ("source", "launcher", "stderr"):
            if field in command and "reference" in command[field]:
                info = command[field]
                run["evidence"][info["reference"]] = info
    return run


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


class AstRecordingFailureTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.out = self.root / "ast"
        config = self.root / "final.config"
        config.write_text("CONFIG_DEMO=y\n")
        rows = []
        for name in ("first.c", "second.c"):
            (self.root / name).write_text("int example;\n")
            rows.append({"directory": str(self.root), "file": name,
                         "arguments": ["clang", "-c", name, "-o", name + ".o"]})
        compdb = self.root / "compile_commands.json"
        compdb.write_text(json.dumps(rows))
        self.build = import_build(self.root, config, compdb, [], "fixture", capture_git=False)
        self.process = Mock(pid=12345)
        self.process.wait.return_value = 0

    @contextmanager
    def fail_record_replace_at(self, phase):
        # Retain P1 scenarios, but fail the actual event write boundary in v2.
        from gki_surface.ast_run import AstRunRecord
        original_emit = AstRunRecord.emit
        failed = False

        def emit(run, event, **fields):
            nonlocal failed
            if event == "COMMAND" and fields.get("phase") == phase and not failed:
                failed = True
                with patch("gki_surface.ast_run.write_bytes", side_effect=OSError(errno.EIO, "injected record replacement failure")):
                    return original_emit(run, event, **fields)
            return original_emit(run, event, **fields)

        with patch.object(AstRunRecord, "emit", emit):
            yield

    def test_record_failure_while_running_reaps_child_and_stops(self):
        with self.fail_record_replace_at("RUNNING"), \
                patch("gki_surface.build.subprocess.Popen", return_value=self.process) as launch, \
                patch("gki_surface.semantic.summarize_ast") as summarize:
            with self.assertRaisesRegex(OSError, "injected record replacement failure"):
                extract_ast(self.build, self.out, compiler="/chosen toolchain/clang")

        self.assertEqual(launch.call_count, 1)
        self.assertEqual(self.process.mock_calls, [call.kill(), call.wait()])
        summarize.assert_not_called()
        command, = launch.call_args.args
        self.assertEqual(command, ["/chosen toolchain/clang", "first.c", "-fsyntax-only",
                                   "-Xclang", "-ast-dump=json", "-Wno-error"])
        self.assertEqual(launch.call_args.kwargs["cwd"], str(self.root))
        self.assertTrue(launch.call_args.kwargs["start_new_session"])
        run = read_record(self.out)
        self.assertEqual(run["state"], "RECORDING_FAILED")
        self.assertEqual(run["commands"][1]["phase"], "PENDING")
        self.assertFalse((self.out / "manifest.json").exists())
        self.assertEqual(run["recording_failure"]["stage"], "EXECUTION")
        self.assertEqual(run["commands"][0]["arguments"],
                         ["clang", "-c", "first.c", "-o", "first.c.o"])
        self.assertEqual(run["commands"][0]["ast_command"], command)

    def test_record_failure_after_exit_preserves_observed_result_and_stops(self):
        for code, expected in ((0, "OK"), (2, "COMPILER_ERROR")):
            with self.subTest(code=code):
                self.out = self.root / f"exit-{code}"
                self.process.reset_mock()
                self.process.wait.return_value = code
                with self.fail_record_replace_at("PROCESS_EXITED"), \
                        patch("gki_surface.build.subprocess.Popen", return_value=self.process) as launch, \
                        patch("gki_surface.semantic.summarize_ast") as summarize:
                    with self.assertRaisesRegex(OSError, "injected record replacement failure"):
                        extract_ast(self.build, self.out)

                self.assertEqual(launch.call_count, 1)
                self.assertEqual(self.process.mock_calls, [call.wait(timeout=180)])
                summarize.assert_not_called()
                run = read_record(self.out)
                self.assertEqual(run["state"], "RECORDING_FAILED")
                self.assertEqual(run["recording_failure"]["stage"], "POST_EXECUTION")
                self.assertEqual(run["commands"][0]["process_returncode"], code)
                self.assertEqual(run["commands"][0]["compiler_status"], expected)
                self.assertNotIn("status", run["commands"][0])
                self.assertEqual(run["commands"][1]["phase"], "PENDING")
                self.assertFalse((self.out / "manifest.json").exists())

    def test_record_failure_during_preparation_never_launches(self):
        for phase in ("PREPARING", "PREPARED", "STARTING"):
            with self.subTest(phase=phase):
                self.out = self.root / phase
                with self.fail_record_replace_at(phase), \
                        patch("gki_surface.build.subprocess.Popen") as launch:
                    with self.assertRaises(OSError):
                        extract_ast(self.build, self.out)
                launch.assert_not_called()
                run = read_record(self.out)
                self.assertEqual(run["state"], "RECORDING_FAILED")
                self.assertEqual(run["recording_failure"]["stage"], "PREPARATION")
                self.assertEqual(run["commands"][1]["phase"], "PENDING")

    def test_completed_result_survives_record_failure(self):
        with self.fail_record_replace_at("FINISHED"), \
                patch("gki_surface.build.subprocess.Popen", return_value=self.process) as launch, \
                patch("gki_surface.semantic.summarize_ast", return_value=([], [])):
            with self.assertRaises(OSError):
                extract_ast(self.build, self.out)
        self.assertEqual(launch.call_count, 1)
        run = read_record(self.out)
        self.assertEqual(run["state"], "RECORDING_FAILED")
        self.assertEqual(run["commands"][0]["status"], "OK")
        self.assertEqual(run["commands"][1]["phase"], "PENDING")

    def test_checkpoint_and_finalization_failures_stop_with_correct_link(self):
        for point in ("staging", "pending_record", "manifest_replace", "confirmation_record", "finalization"):
            with self.subTest(point=point):
                self.out = self.root / point
                original_replace = Path.replace
                from gki_surface.ast_run import AstRunRecord
                original_emit = AstRunRecord.emit
                failed = False

                def replace(path, destination):
                    nonlocal failed
                    match = point == "manifest_replace" and Path(destination).name == "manifest.json"
                    if path.name.startswith(".run-record.json.") and path.name.endswith(".tmp"):
                        data = json.loads(path.read_text())
                        match |= point == "finalization" and data["state"] == "FINISHED"
                    if match and not failed:
                        failed = True
                        raise OSError(errno.EIO, "injected checkpoint failure")
                    return original_replace(path, destination)

                def emit(run, event, **fields):
                    nonlocal failed
                    match = ((point == "pending_record" and event == "MANIFEST_PENDING") or
                             (point == "confirmation_record" and event == "MANIFEST_COMMITTED"))
                    if match and not failed:
                        failed = True
                        with patch("gki_surface.ast_run.write_bytes", side_effect=OSError(errno.EIO, "injected checkpoint failure")):
                            return original_emit(run, event, **fields)
                    return original_emit(run, event, **fields)

                from gki_surface.ast_run import tempfile as record_tempfile
                real_mkstemp = record_tempfile.mkstemp

                def mkstemp(*args, **kwargs):
                    if point == "staging":
                        raise OSError(errno.ENOSPC, "injected staging failure")
                    return real_mkstemp(*args, **kwargs)

                with patch.object(Path, "replace", replace), \
                        patch.object(AstRunRecord, "emit", emit), \
                        patch.object(record_tempfile, "mkstemp", mkstemp), \
                        patch("gki_surface.build.subprocess.Popen", return_value=self.process) as launch, \
                        patch("gki_surface.semantic.summarize_ast", return_value=([], [])):
                    with self.assertRaises(OSError):
                        extract_ast(self.build, self.out)
                self.assertEqual(launch.call_count, 2 if point == "finalization" else 1)
                run = read_record(self.out)
                self.assertEqual(run["state"], "RECORDING_FAILED")
                expected_stage = "FINALIZATION" if point == "finalization" else "MANIFEST_CHECKPOINT"
                self.assertEqual(run["recording_failure"]["stage"], expected_stage)
                self.assertEqual(run["commands"][0]["status"], "OK")
                if point in ("confirmation_record", "finalization"):
                    manifest = self.out / "manifest.json"
                    self.assertEqual((run.get("pending_manifest") or run["manifest"])["sha256"], digest(manifest))
                    self.assertTrue(all(entry["status"] == "OK" for entry in json.loads(manifest.read_text())["entries"]))
                else:
                    self.assertEqual(run["commands"][1]["phase"], "PENDING")
                    self.assertFalse((self.out / "manifest.json").exists())
                if point in ("pending_record", "manifest_replace"):
                    self.assertEqual(len(list(self.out.glob(".manifest-*.tmp"))), 1)

    def test_persistent_record_failure_reports_cli_error_and_preserves_checkpoint(self):
        from gki_surface.cli import main
        build_path = self.root / "build.json"
        write_json(build_path, self.build)
        original_replace = Path.replace
        previous = {}

        from gki_surface.ast_run import AstRunRecord
        original_emit = AstRunRecord.emit

        def emit(run, event, **fields):
            if event == "COMMAND" and fields.get("selection_index") == 1 and fields.get("phase") == "RUNNING":
                previous["manifest"] = (self.out / "manifest.json").read_bytes()
                previous["record"] = (self.out / "run-record.json").read_bytes()
                with patch("gki_surface.ast_run.write_bytes", side_effect=OSError(errno.ENOSPC, "persistent record device failure")):
                    return original_emit(run, event, **fields)
            return original_emit(run, event, **fields)

        def replace(path, destination):
            if path.name.startswith(".run-record.json.") and path.name.endswith(".tmp") and previous:
                raise OSError(errno.ENOSPC, "persistent record device failure")
            return original_replace(path, destination)

        diagnostic = io.StringIO()
        with patch.object(Path, "replace", replace), \
                patch.object(AstRunRecord, "emit", emit), \
                patch("gki_surface.build.subprocess.Popen", return_value=self.process) as launch, \
                patch("gki_surface.semantic.summarize_ast", return_value=([], [])), \
                redirect_stderr(diagnostic), redirect_stdout(io.StringIO()):
            code = main(["ast", "--build", str(build_path), "--output-dir", str(self.out)])

        self.assertEqual(code, 2)
        self.assertEqual(launch.call_count, 2)
        self.assertEqual(self.process.mock_calls, [call.wait(timeout=180), call.kill(), call.wait()])
        self.assertIn("failure record could not be saved", diagnostic.getvalue())
        self.assertIn("persistent record device failure", diagnostic.getvalue())
        self.assertEqual((self.out / "manifest.json").read_bytes(), previous["manifest"])
        self.assertEqual((self.out / "run-record.json").read_bytes(), previous["record"])
        self.assertNotEqual(json.loads(previous["record"])["state"], "FINISHED")

    def test_record_failure_reaps_a_small_real_child(self):
        real_popen = subprocess.Popen
        children = []

        def launch(command, **kwargs):
            # A bounded stand-in process, not Clang or a kernel AST execution.
            child = real_popen([sys.executable, "-c", "import time; time.sleep(3)"], **kwargs)
            children.append(child)
            return child

        try:
            with self.fail_record_replace_at("RUNNING"), \
                    patch("gki_surface.build.subprocess.Popen", side_effect=launch), \
                    self.assertRaises(OSError):
                extract_ast(self.build, self.out, timeout=5)
            self.assertEqual(len(children), 1)
            self.assertIsNotNone(children[0].returncode)
            self.assertLess(children[0].returncode, 0)
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=5)

    def test_interrupt_while_waiting_reaps_child_before_propagating(self):
        self.process.wait.side_effect = [KeyboardInterrupt(), -9]
        with patch("gki_surface.build.subprocess.Popen", return_value=self.process) as launch:
            with self.assertRaises(KeyboardInterrupt):
                extract_ast(self.build, self.out)
        self.assertEqual(launch.call_count, 1)
        self.assertEqual(self.process.mock_calls, [call.wait(timeout=180), call.kill(), call.wait()])
        run = read_record(self.out)
        self.assertEqual(run["state"], "INTERRUPTED")

    def test_interrupt_immediately_after_popen_return_reaps_child(self):
        interrupted = False

        def interrupt_after_return(frame, event, arg):
            nonlocal interrupted
            # The first line after the caller has received the child handle.
            # Do not raise inside Popen: that is a different ownership boundary.
            if (event == "line" and frame.f_code is extract_ast.__code__
                    and frame.f_locals.get("process") is self.process and not interrupted):
                interrupted = True
                raise KeyboardInterrupt()
            return interrupt_after_return

        previous_trace = sys.gettrace()
        with patch("gki_surface.build.subprocess.Popen", return_value=self.process) as launch:
            try:
                sys.settrace(interrupt_after_return)
                with self.assertRaises(KeyboardInterrupt):
                    extract_ast(self.build, self.out)
            finally:
                sys.settrace(previous_trace)
        self.assertTrue(interrupted)
        self.assertEqual(launch.call_count, 1)
        self.assertEqual(self.process.mock_calls, [call.kill(), call.wait()])
        run = read_record(self.out)
        self.assertEqual(run["state"], "INTERRUPTED")
        self.assertEqual(run["commands"][0]["phase"], "STARTING")
        self.assertEqual(run["commands"][1]["phase"], "PENDING")

    def test_popen_failure_has_no_child_to_reap_and_next_command_runs(self):
        with patch("gki_surface.build.subprocess.Popen",
                   side_effect=[FileNotFoundError("missing compiler"), self.process]) as launch, \
                patch("gki_surface.semantic.summarize_ast", return_value=([], [])):
            result = extract_ast(self.build, self.out)
        self.assertEqual(launch.call_count, 2)
        # The second, successful child is waited for once and never killed.
        self.assertEqual(self.process.mock_calls, [call.wait(timeout=180)])
        self.assertEqual([entry["status"] for entry in result["entries"]], ["AST_ERROR", "OK"])
        run = read_record(self.out)
        self.assertEqual(run["state"], "FINISHED")
        self.assertEqual([item["status"] for item in run["commands"]], ["AST_ERROR", "OK"])
        self.assertNotIn("process_returncode", run["commands"][0])

    def test_record_failure_after_timeout_keeps_timeout_and_reaped_code(self):
        self.process.wait.side_effect = [subprocess.TimeoutExpired(["clang"], 5), -9]
        with self.fail_record_replace_at("PROCESS_EXITED"), \
                patch("gki_surface.build.subprocess.Popen", return_value=self.process) as launch:
            with self.assertRaises(OSError):
                extract_ast(self.build, self.out, timeout=5)
        self.assertEqual(launch.call_count, 1)
        self.assertEqual(self.process.mock_calls, [call.wait(timeout=5), call.kill(), call.wait()])
        run = read_record(self.out)
        self.assertTrue(run["commands"][0]["timed_out"])
        self.assertEqual(run["commands"][0]["process_returncode"], -9)
        self.assertNotIn("compiler_status", run["commands"][0])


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
        run = self.assert_run_record(build, result)
        self.assertEqual(run["commands"][0]["status"], first_status)
        self.assertEqual(run["commands"][1]["status"], "OK")
        return first

    def assert_run_record(self, build, result):
        run = read_record(self.out)
        self.assertEqual(run["format"], "gki-surface/ast-run-record")
        self.assertEqual(run["version"], 2)
        self.assertEqual(run["state"], "FINISHED")
        self.assertEqual(run["manifest"]["sha256"], digest(self.out / "manifest.json"))
        self.assertEqual(run["manifest"]["entry_count"], len(result["entries"]))
        self.assertNotIn("pending_manifest", run)
        self.assertEqual(set(result), {"schema", "kind", "config_sha256", "source_root",
                                       "entries", "facts", "functions"})
        for item, command in zip(run["commands"], build["commands"]):
            self.assertEqual(item["id"], command["id"])
            self.assertEqual(item["arguments"], command["arguments"])
            self.assertEqual(item["directory"], command["directory"])
            self.assertEqual(item["phase"], "FINISHED")
        return run

    def test_normal_run_records_commands_and_evidence(self):
        build = self.build_input()
        evidence = self.root / "existing-evidence.json"
        evidence.write_text('{"verified": true}\n')
        with patch.dict(os.environ, {"PRIVATE_TEST_TOKEN": "do-not-record-this-value"}):
            result = extract_ast(build, self.out, evidence=[evidence])

        run = self.assert_run_record(build, result)
        self.assertEqual(run["cli_directory"], str(Path.cwd()))
        self.assertEqual(run["build_input"]["representation"], "IN_MEMORY_CANONICAL_JSON")
        self.assertEqual([item["status"] for item in run["commands"]], ["OK", "OK"])
        for item, entry in zip(run["commands"], result["entries"]):
            self.assertEqual(item["ast_command"], entry["command"])
            self.assertEqual(item["process_returncode"], 0)
            observed = run["evidence"][item["stderr"]["reference"]]
            self.assertEqual(observed["sha256"], digest(Path(entry["stderr"])))
        launchers = [item["launcher"]["reference"] for item in run["commands"]]
        self.assertEqual(launchers[0], launchers[1])
        supplied = next(item for item in run["input_references"]
                        if item["role"] == "provided_evidence")
        self.assertEqual(run["evidence"][supplied["reference"]]["sha256"], digest(evidence))
        self.assertNotIn("do-not-record-this-value", (self.out / "run-record.json").read_text())

    def test_compiler_error_continues_to_next_command(self):
        (self.root / "first.c").write_text("int first(void) { return ;\n")
        build = self.build_input()

        result = extract_ast(build, self.out)

        first = self.assert_saved_results(build, result, "COMPILER_ERROR")
        self.assertNotEqual(first["returncode"], 0)
        diagnostic = Path(first["stderr"]).read_text()
        self.assertIn("error:", diagnostic)
        self.assertIn("first.c", diagnostic)
        run = read_record(self.out)
        self.assertEqual(run["commands"][0]["process_returncode"], first["returncode"])

    def test_missing_compiler_continues_to_next_command(self):
        missing = str(self.root / "missing" / "clang")
        build = self.build_input(first_compiler=missing)

        result = extract_ast(build, self.out)

        first = self.assert_saved_results(build, result, "AST_ERROR")
        self.assertIn(missing, first["error"])
        self.assertNotIn("returncode", first)
        item = read_record(self.out)["commands"][0]
        self.assertEqual(item["error_type"], "FileNotFoundError")
        self.assertNotIn("process_returncode", item)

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
        item = read_record(self.out)["commands"][0]
        self.assertTrue(item["timed_out"])
        self.assertEqual(item["process_returncode"], -9)
        self.assertEqual(item["error_type"], "TimeoutExpired")

    def test_preparation_failure_has_no_invented_command_or_outputs(self):
        build = self.build_input(first_compiler="sh")

        result = extract_ast(build, self.out)

        self.assert_saved_results(build, result, "AST_ERROR")
        item = read_record(self.out)["commands"][0]
        self.assertEqual(item["error_type"], "ValueError")
        self.assertNotIn("ast_command", item)
        self.assertNotIn("process_returncode", item)
        self.assertNotIn("stderr", item)

    def test_cli_hashes_the_bytes_read_before_execution(self):
        from gki_surface.cli import main
        build = self.build_input()
        path = self.root / "build.json"
        write_json(path, build)
        original_build_hash = digest(path)
        original_config_hash = digest(self.config)
        evidence = self.root / "evidence.json"
        evidence.write_text('{"before": true}\n')
        original_evidence_hash = digest(evidence)
        real_popen = subprocess.Popen

        def launch(command, **kwargs):
            # These files change after they have been observed, before launch.
            path.write_text('{"after": true}\n')
            self.config.write_text("CONFIG_CHANGED=y\n")
            evidence.write_text('{"after": true}\n')
            return real_popen(command, **kwargs)

        with patch("gki_surface.build.subprocess.Popen", side_effect=launch):
            code = main(["ast", "--build", str(path), "--output-dir", str(self.out),
                         "--evidence", str(evidence)])

        self.assertEqual(code, 0)
        run = read_record(self.out)
        self.assertEqual(run["build_input"]["representation"], "FILE_BYTES")
        self.assertEqual(run["build_input"]["sha256"], original_build_hash)
        self.assertNotEqual(original_build_hash, digest(path))
        for role, expected in [("config", original_config_hash),
                               ("provided_evidence", original_evidence_hash)]:
            reference = next(item for item in run["input_references"] if item["role"] == role)
            self.assertEqual(run["evidence"][reference["reference"]]["sha256"], expected)

    def test_selected_command_keeps_original_build_index(self):
        build = self.build_input()
        extract_ast(build, self.out, files=["second.c"])
        item, = read_record(self.out)["commands"]
        self.assertEqual(item["build_command_index"], 1)
        self.assertEqual(item["arguments"], build["commands"][1]["arguments"])

    def test_invalid_or_missing_build_input_leaves_preparation_record(self):
        from gki_surface.cli import main
        invalid = self.root / "invalid.json"
        invalid.write_text("not valid JSON\n")
        for path in (invalid, self.root / "missing.json"):
            with self.subTest(path=path):
                out = self.root / path.stem
                self.assertEqual(main(["ast", "--build", str(path),
                                       "--output-dir", str(out)]), 2)
                run = read_record(out)
                self.assertEqual(run["state"], "PREPARATION_FAILED")
                self.assertEqual(run["commands"], [])
                self.assertFalse((out / "manifest.json").exists())
                if path.exists():
                    self.assertEqual(run["build_input"]["sha256"], digest(path))
                else:
                    self.assertNotIn("sha256", run["build_input"])

    def test_interrupt_before_checkpoint_is_not_reported_as_saved(self):
        def interrupt(*args):
            raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            extract_ast(self.build_input(), self.out, progress=interrupt)

        run = read_record(self.out)
        self.assertEqual(run["state"], "INTERRUPTED")
        self.assertEqual(run["commands"][0]["status"], "OK")
        self.assertEqual(run["commands"][1]["phase"], "PENDING")
        self.assertEqual(run["manifest"]["state"], "NOT_WRITTEN_BY_THIS_RUN")
        self.assertFalse((self.out / "manifest.json").exists())

    def test_interruption_before_second_manifest_replace_keeps_previous_checkpoint(self):
        original_replace = Path.replace

        def replace(path, target):
            if Path(target) == self.out / "manifest.json":
                run = read_record(self.out)
                if run["pending_manifest"]["entry_count"] == 2:
                    raise SystemExit("simulated abrupt stop before replacement")
            return original_replace(path, target)

        with patch.object(Path, "replace", replace), self.assertRaises(SystemExit):
            extract_ast(self.build_input(), self.out)

        run = read_record(self.out)
        self.assertEqual(run["manifest"]["entry_count"], 1)
        self.assertEqual(run["pending_manifest"]["entry_count"], 2)
        self.assertEqual(digest(self.out / "manifest.json"), run["manifest"]["sha256"])
        self.assertNotEqual(digest(self.out / "manifest.json"), run["pending_manifest"]["sha256"])

    def test_interruption_after_manifest_replace_is_identifiable_by_pending_hash(self):
        from gki_surface.ast_run import AstRunRecord
        original_emit = AstRunRecord.emit

        def emit(run, event, **fields):
            if event == "MANIFEST_COMMITTED":
                raise SystemExit("simulated abrupt stop before record confirmation")
            return original_emit(run, event, **fields)

        with patch.object(AstRunRecord, "emit", emit), self.assertRaises(SystemExit):
            extract_ast(self.build_input(), self.out)

        run = read_record(self.out)
        self.assertEqual(run["manifest"]["state"], "NOT_WRITTEN_BY_THIS_RUN")
        self.assertEqual(digest(self.out / "manifest.json"), run["pending_manifest"]["sha256"])

    def test_reused_output_is_not_mistaken_for_this_runs_manifest(self):
        build = self.build_input()
        extract_ast(build, self.out)
        old = read_record(self.out)
        old_hash = digest(self.out / "manifest.json")

        with self.assertRaisesRegex(ValueError, "No matching compilation"):
            extract_ast(build, self.out, files=["absent.c"])

        new = read_record(self.out)
        self.assertNotEqual(new["run_id"], old["run_id"])
        self.assertEqual(new["state"], "PREPARATION_FAILED")
        self.assertEqual(new["manifest"]["state"], "NOT_WRITTEN_BY_THIS_RUN")
        self.assertNotIn("sha256", new["manifest"])
        self.assertEqual(digest(self.out / "manifest.json"), old_hash)


if __name__ == "__main__":
    unittest.main()

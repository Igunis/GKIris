"""Version 2 execution-record contract. No Clang or kernel build is required."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from gki_surface.build import extract_ast, import_build
from gki_surface.model import SCHEMA


class RunV2Tests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.out = self.root / "out"
        config = self.root / "config"
        config.write_text("CONFIG_DEMO=y\n")
        rows = []
        for name in ("a.c", "b.c"):
            (self.root / name).write_text("int value;\n")
            rows.append({"directory": str(self.root), "file": name,
                         "arguments": ["clang", "-c", name]})
        db = self.root / "db.json"
        db.write_text(json.dumps(rows))
        self.build = import_build(self.root, config, db, [], "fixture", capture_git=False)

    def execute(self, progress=None):
        with patch("gki_surface.build.subprocess.Popen",
                   side_effect=lambda *a, **k: Mock(pid=123, **{"wait.return_value": 0})), \
                patch("gki_surface.semantic.summarize_ast", return_value=([], [])):
            return extract_ast(self.build, self.out, progress=progress)

    def recover(self):
        from gki_surface.ast_recovery import recover_run
        return recover_run(self.out)

    def events(self):
        return [json.loads(line) for line in (self.out / "run-events.jsonl").read_bytes().splitlines()]

    def replace_events(self, events):
        (self.out / "run-events.jsonl").write_bytes(
            b"".join(json.dumps(event).encode() + b"\n" for event in events))

    def make_incomplete(self):
        def stop(*args):
            raise SystemExit("bounded experiment stop")
        with self.assertRaises(SystemExit):
            self.execute(progress=stop)

    def test_required_files_and_terminal_hashes(self):
        manifest = self.execute()
        summary = json.loads((self.out / "run-record.json").read_bytes())
        inputs = json.loads((self.out / "run-input.json").read_bytes())
        events = self.events()
        self.assertEqual(summary["version"], 2)
        self.assertNotIn("commands", summary)
        self.assertNotIn("evidence", summary)
        self.assertEqual(inputs["header"]["run_id"], summary["run_id"])
        self.assertEqual([row["build_command_index"] for row in inputs["commands"]], [0, 1])
        self.assertEqual(inputs["commands"][0]["arguments"], ["clang", "-c", "a.c"])
        for seq, event in enumerate(events, 1):
            self.assertEqual(event["seq"], seq)
            self.assertEqual(event["run_id"], summary["run_id"])
        journal = (self.out / "run-events.jsonl").read_bytes()
        self.assertEqual(summary["journal"]["bytes"], len(journal))
        self.assertEqual(summary["journal"]["sha256"], hashlib.sha256(journal).hexdigest())
        self.assertEqual(summary["input"]["sha256"], hashlib.sha256((self.out / "run-input.json").read_bytes()).hexdigest())
        recovered = self.recover()
        self.assertEqual(recovered["state"], "FINISHED")
        self.assertEqual(recovered["counts"], {"OK": 2})
        self.assertEqual(recovered["manifest"]["sha256"], hashlib.sha256((self.out / "manifest.json").read_bytes()).hexdigest())
        self.assertEqual(manifest["schema"], SCHEMA)

    def test_stale_start_summary_is_a_valid_incomplete_run(self):
        self.make_incomplete()
        recovered = self.recover()
        self.assertEqual(recovered["state"], "INCOMPLETE")
        self.assertEqual(recovered["completed_count"], 1)
        self.assertGreater(recovered["last_seq"], recovered["summary"]["journal"]["seq"])

    def test_truncated_tail_is_reported_but_middle_corruption_is_rejected(self):
        self.make_incomplete()
        journal = self.out / "run-events.jsonl"
        prefix = journal.read_bytes()
        journal.write_bytes(prefix + b'{"seq":')
        recovered = self.recover()
        self.assertEqual(recovered["tail_bytes"], 7)
        self.assertEqual(recovered["valid_bytes"], len(prefix))
        journal.write_bytes(prefix.split(b"\n", 1)[0] + b"\nnot-json\n" + prefix.split(b"\n", 1)[1])
        with self.assertRaisesRegex(ValueError, "event|JSON"):
            self.recover()

    def test_sequence_run_id_and_command_references_are_checked(self):
        self.make_incomplete()
        original = self.events()
        for field, value in (("seq", 99), ("run_id", "other"), ("command_id", "other"),
                             ("build_command_index", 99)):
            with self.subTest(field=field):
                events = json.loads(json.dumps(original))
                command = next(event for event in events if "command_id" in event)
                command[field] = value
                self.replace_events(events)
                with self.assertRaises(ValueError):
                    self.recover()
        self.replace_events(original)

    def test_terminal_summary_rejects_changed_journal(self):
        self.execute()
        with (self.out / "run-events.jsonl").open("ab") as stream:
            stream.write(b" ")
        with self.assertRaises(ValueError):
            self.recover()

    def test_output_reuse_never_combines_different_runs(self):
        self.execute()
        old_journal = (self.out / "run-events.jsonl").read_bytes()
        self.execute()
        with (self.out / "run-events.jsonl").open("ab") as stream:
            stream.write(old_journal)
        with self.assertRaises(ValueError):
            self.recover()

    def test_write_flush_and_partial_write_failures_reap_and_stop(self):
        original_open = Path.open
        for fault in ("write", "flush", "partial"):
            with self.subTest(fault=fault):
                self.out = self.root / fault
                fired = False

                class FaultStream:
                    def __init__(inner, stream):
                        inner.stream = stream
                        inner.match = False
                        inner.first = True
                        inner.partial = False

                    def __enter__(inner):
                        return inner

                    def __exit__(inner, *args):
                        inner.stream.close()

                    def write(inner, raw):
                        nonlocal fired
                        if inner.first:
                            inner.first = False
                            row = json.loads(bytes(raw))
                            inner.match = row.get("phase") == "RUNNING" and not fired
                        if inner.match and fault in {"write", "partial"}:
                            if fault == "partial" and not inner.partial:
                                inner.partial = True
                                return inner.stream.write(raw[:11])
                            fired = True
                            raise OSError("injected journal write error")
                        return inner.stream.write(raw)

                    def flush(inner):
                        nonlocal fired
                        if inner.match and fault == "flush":
                            fired = True
                            raise OSError("injected journal flush error")
                        inner.stream.flush()

                def open_file(path, mode="r", *args, **kwargs):
                    stream = original_open(path, mode, *args, **kwargs)
                    return FaultStream(stream) if path.name == "run-events.jsonl" and mode == "ab" else stream

                child = Mock(pid=987, **{"wait.return_value": -9})
                with patch.object(Path, "open", open_file), \
                        patch("gki_surface.build.subprocess.Popen", return_value=child) as launch:
                    with self.assertRaisesRegex(OSError, "injected journal"):
                        extract_ast(self.build, self.out)
                self.assertTrue(fired)
                self.assertEqual(launch.call_count, 1)
                child.kill.assert_called_once_with()
                child.wait.assert_called_once_with()
                summary = json.loads((self.out / "run-record.json").read_bytes())
                actual = (self.out / "run-events.jsonl").read_bytes()
                approved = summary["journal"]["bytes"]
                self.assertEqual(summary["journal"]["sha256"], hashlib.sha256(actual[:approved]).hexdigest())
                self.assertEqual(len(actual) - approved, 11 if fault == "partial" else
                                 (len(actual.splitlines(keepends=True)[-1]) if fault == "flush" else 0))
                self.assertEqual(self.recover()["state"], "RECORDING_FAILED")

    def test_successful_short_writes_have_exact_hashes(self):
        from gki_surface.ast_run import write_bytes
        import io
        class ShortStream(io.BytesIO):
            def write(self, raw):
                return super().write(raw[:3])
        stream = ShortStream()
        hasher = hashlib.sha256()
        raw = "한글과 bytes".encode("utf-8")
        self.assertEqual(write_bytes(stream, raw, hasher), len(raw))
        self.assertEqual(stream.getvalue(), raw)
        self.assertEqual(hasher.hexdigest(), hashlib.sha256(raw).hexdigest())

    def test_initial_and_final_summary_failures_are_recording_failures(self):
        original_replace = Path.replace
        for state in ("INITIALIZING", "RUNNING", "FINISHED"):
            with self.subTest(state=state):
                self.out = self.root / state
                failed = False
                def replace(path, destination):
                    nonlocal failed
                    if path.name.startswith(".run-record.json.") and path.name.endswith(".tmp") and not failed:
                        if json.loads(path.read_bytes())["state"] == state:
                            failed = True
                            raise OSError("injected summary failure")
                    return original_replace(path, destination)
                with patch.object(Path, "replace", replace), self.assertRaises(OSError):
                    self.execute()
                self.assertTrue(failed)
                self.assertEqual(self.recover()["state"], "RECORDING_FAILED")

    def test_manifest_pending_commit_and_current_file_are_checked(self):
        self.execute()
        original = self.events()
        # Use the real start summary to test semantic replay independently of the final hash.
        summary_path = self.out / "run-record.json"
        summary = json.loads(summary_path.read_bytes())
        summary.update(state="RUNNING", journal={"seq": 0, "bytes": 0, "sha256": hashlib.sha256(b"").hexdigest()})
        summary_path.write_text(json.dumps(summary))
        for change in ("commit_hash", "coverage", "pending_missing"):
            with self.subTest(change=change):
                events = json.loads(json.dumps(original))
                commit = next(row for row in events if row["event"] == "MANIFEST_COMMITTED")
                if change == "commit_hash":
                    commit["manifest"]["sha256"] = "0" * 64
                elif change == "coverage":
                    commit["manifest"]["entry_count"] = 2
                else:
                    events.remove(next(row for row in events if row["event"] == "MANIFEST_PENDING"))
                    for seq, row in enumerate(events, 1):
                        row["seq"] = seq
                self.replace_events(events)
                with self.assertRaises(ValueError):
                    self.recover()
        self.replace_events(original)
        (self.out / "manifest.json").write_text("tampered")
        with self.assertRaisesRegex(ValueError, "manifest hash"):
            self.recover()

    def test_wrong_prefix_hash_is_contradictory_not_just_incomplete(self):
        self.make_incomplete()
        path = self.out / "run-record.json"
        summary = json.loads(path.read_bytes())
        summary["journal"]["sha256"] = "0" * 64
        path.write_text(json.dumps(summary))
        with self.assertRaisesRegex(ValueError, "prefix"):
            self.recover()

    def test_reused_directory_before_replace_keeps_old_manifest_unlinked(self):
        self.execute()
        previous = (self.out / "manifest.json").read_bytes()
        original_replace = Path.replace
        def replace(path, destination):
            if Path(destination) == self.out / "manifest.json":
                raise SystemExit("stop before first replacement")
            return original_replace(path, destination)
        with patch.object(Path, "replace", replace), self.assertRaises(SystemExit):
            self.execute()
        self.assertEqual((self.out / "manifest.json").read_bytes(), previous)
        recovered = self.recover()
        self.assertEqual(recovered["state"], "INCOMPLETE")
        self.assertEqual(recovered["manifest_state"], "UNLINKED_EXISTING_MANIFEST")

    def test_unacknowledged_complete_event_is_verified_not_silently_trusted(self):
        from gki_surface.ast_run import AstRunRecord
        original_emit = AstRunRecord.emit
        def emit(run, event, **fields):
            if event == "COMMAND" and fields.get("phase") == "PROCESS_EXITED":
                # Reproduce a flush/close error after all bytes were written.
                with patch("gki_surface.ast_run.write_bytes", side_effect=write_then_fail):
                    return original_emit(run, event, **fields)
            return original_emit(run, event, **fields)
        def write_then_fail(stream, raw, hasher):
            stream.write(raw)
            raise OSError("full unacknowledged event")
        with patch.object(AstRunRecord, "emit", emit), self.assertRaises(OSError):
            self.execute()
        self.assertEqual(self.recover()["state"], "RECORDING_FAILED")
        events = self.events()
        events[-1]["delta"]["process_returncode"] = 42
        self.replace_events(events)
        with self.assertRaises(ValueError):
            self.recover()

    def test_interrupt_during_partial_append_does_not_append_after_torn_line(self):
        from gki_surface.ast_run import AstRunRecord
        original_emit = AstRunRecord.emit
        def interrupted_write(stream, raw, hasher):
            stream.write(raw[:9])
            raise KeyboardInterrupt()
        def emit(run, event, **fields):
            if event == "COMMAND" and fields.get("phase") == "RUNNING":
                with patch("gki_surface.ast_run.write_bytes", interrupted_write):
                    return original_emit(run, event, **fields)
            return original_emit(run, event, **fields)
        child = Mock(pid=12, **{"wait.return_value": -9})
        with patch.object(AstRunRecord, "emit", emit), \
                patch("gki_surface.build.subprocess.Popen", return_value=child) as launch:
            with self.assertRaises(OSError):
                extract_ast(self.build, self.out)
        self.assertEqual(launch.call_count, 1)
        child.kill.assert_called_once_with()
        child.wait.assert_called_once_with()
        recovered = self.recover()
        self.assertEqual(recovered["state"], "RECORDING_FAILED")
        self.assertEqual(recovered["tail_bytes"], 9)
        self.assertEqual(recovered["summary"]["recording_failure"]["error_type"], "KeyboardInterrupt")

    def test_input_required_fields_are_checked_even_with_matching_file_hash(self):
        self.make_incomplete()
        input_path = self.out / "run-input.json"
        value = json.loads(input_path.read_bytes())
        del value["commands"][0]["arguments"]
        input_path.write_text(json.dumps(value))
        path = self.out / "run-record.json"
        summary = json.loads(path.read_bytes())
        summary["input"]["sha256"] = hashlib.sha256(input_path.read_bytes()).hexdigest()
        path.write_text(json.dumps(summary))
        events = self.events()
        events[0]["input_sha256"] = summary["input"]["sha256"]
        self.replace_events(events)
        with self.assertRaisesRegex(ValueError, "required command"):
            self.recover()

    def test_interrupt_after_finished_event_before_counts_update(self):
        from gki_surface.ast_run import AstRunRecord
        original = AstRunRecord.emit
        def emit(run, event, **fields):
            original(run, event, **fields)
            if event == "COMMAND" and fields.get("phase") == "FINISHED":
                raise KeyboardInterrupt()
        with patch.object(AstRunRecord, "emit", emit), self.assertRaises(KeyboardInterrupt):
            self.execute()
        recovered = self.recover()
        self.assertEqual(recovered["state"], "INTERRUPTED")
        self.assertEqual(recovered["counts"], {"OK": 1})
        self.assertEqual(recovered["manifest"]["entry_count"], 0)
        self.assertEqual(sum(row.get("phase") == "RUNNING" for row in self.events()), 1)

    def test_interrupt_after_manifest_replace_before_committed_event(self):
        from gki_surface.ast_run import AstRunRecord
        original = AstRunRecord.emit
        def emit(run, event, **fields):
            if event == "MANIFEST_COMMITTED":
                raise KeyboardInterrupt()
            return original(run, event, **fields)
        with patch.object(AstRunRecord, "emit", emit), self.assertRaises(KeyboardInterrupt):
            self.execute()
        recovered = self.recover()
        self.assertEqual(recovered["state"], "INTERRUPTED")
        self.assertEqual(recovered["counts"], {"OK": 1})
        self.assertEqual(recovered["manifest_state"], "PENDING_MATCH")
        self.assertEqual(recovered["manifest"]["entry_count"], 0)
        self.assertEqual(recovered["pending_manifest"]["entry_count"], 1)

    def test_failure_summary_references_must_match_one_expected_command(self):
        from gki_surface.ast_run import AstRunRecord
        original_emit = AstRunRecord.emit
        def emit(run, event, **fields):
            if event == "COMMAND" and fields.get("phase") == "RUNNING":
                with patch("gki_surface.ast_run.write_bytes", side_effect=OSError("storage fault")):
                    return original_emit(run, event, **fields)
            return original_emit(run, event, **fields)
        with patch.object(AstRunRecord, "emit", emit), self.assertRaises(OSError):
            self.execute()
        path = self.out / "run-record.json"
        valid = json.loads(path.read_bytes())
        self.assertEqual(self.recover()["state"], "RECORDING_FAILED")
        cases = [("selection_index", 99), ("selection_index", -1), ("selection_index", 1), ("selection_index", False),
                 ("build_command_index", 99), ("build_command_index", 1)]
        for reference in ("active_command", "unacknowledged_event"):
            key = "id" if reference == "active_command" else "command_id"
            for field, value in cases + [(key, "missing"), (key, self.build["commands"][1]["id"])]:
                with self.subTest(reference=reference, field=field, value=value):
                    damaged = json.loads(json.dumps(valid))
                    damaged[reference][field] = value
                    path.write_text(json.dumps(damaged))
                    with self.assertRaises(ValueError):
                        self.recover()
        path.write_text(json.dumps(valid))
        self.assertEqual(self.recover()["state"], "RECORDING_FAILED")

    def test_interrupt_at_cursor_publication_preserves_complete_event(self):
        from gki_surface.ast_run import AstRunRecord
        original_setattr = AstRunRecord.__setattr__
        for point in ("before", "after"):
            with self.subTest(point=point):
                self.out = self.root / point
                stopped = False
                def assign(run, name, value):
                    nonlocal stopped
                    at_boundary = (name == "_cursor" and not stopped and run.current is not None
                                   and run.current["phase"] == "RUNNING")
                    if at_boundary:
                        stopped = True
                        if point == "after":
                            original_setattr(run, name, value)
                        raise KeyboardInterrupt()
                    original_setattr(run, name, value)
                child = Mock(pid=12, **{"wait.return_value": -9})
                with patch.object(AstRunRecord, "__setattr__", assign), \
                        patch("gki_surface.build.subprocess.Popen", return_value=child) as launch:
                    with self.assertRaises(KeyboardInterrupt):
                        extract_ast(self.build, self.out)
                self.assertTrue(stopped)
                self.assertEqual(launch.call_count, 1)
                child.kill.assert_called_once_with()
                child.wait.assert_called_once_with()
                recovered = self.recover()
                self.assertEqual(recovered["state"], "INTERRUPTED")
                self.assertEqual(recovered["tail_bytes"], 0)
                events = self.events()
                self.assertEqual([row["seq"] for row in events], list(range(1, len(events) + 1)))
                actual = (self.out / "run-events.jsonl").read_bytes()
                self.assertEqual(recovered["summary"]["journal"], {
                    "seq": len(events), "bytes": len(actual), "sha256": hashlib.sha256(actual).hexdigest()})

    def test_valid_failure_on_next_command_is_recoverable(self):
        from gki_surface.ast_run import AstRunRecord
        original_emit = AstRunRecord.emit
        for phase in ("PREPARING", "RUNNING", "FINISHED"):
            with self.subTest(phase=phase):
                self.out = self.root / phase
                def emit(run, event, **fields):
                    if event == "COMMAND" and fields.get("selection_index") == 1 and fields.get("phase") == phase:
                        with patch("gki_surface.ast_run.write_bytes", side_effect=OSError("second command storage fault")):
                            return original_emit(run, event, **fields)
                    return original_emit(run, event, **fields)
                with patch.object(AstRunRecord, "emit", emit), self.assertRaises(OSError):
                    self.execute()
                commands = []
                from gki_surface.ast_recovery import recover_run
                result = recover_run(self.out, on_command=commands.append)
                self.assertEqual(result["state"], "RECORDING_FAILED")
                self.assertEqual(result["counts"], {"OK": 1})
                self.assertEqual(commands[1]["phase"], phase)

    def test_tampered_terminal_counts_and_manifest_are_still_rejected(self):
        self.execute()
        path = self.out / "run-record.json"
        original = json.loads(path.read_bytes())
        for field in ("counts", "manifest"):
            with self.subTest(field=field):
                damaged = json.loads(json.dumps(original))
                if field == "counts":
                    damaged[field] = {}
                else:
                    damaged[field]["entry_count"] = 0
                path.write_text(json.dumps(damaged))
                with self.assertRaisesRegex(ValueError, "Terminal"):
                    self.recover()


if __name__ == "__main__":
    unittest.main()

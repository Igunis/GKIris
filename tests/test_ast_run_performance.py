"""Clang-free recorder scaling measurement, excluding existing AST accumulation."""
import gc
import hashlib
import json
import tempfile
import tracemalloc
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import gki_surface.ast_run as records


def measure_recording(count):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "unit.c").write_text("int unit;\n")
        stderr = root / "stderr.txt"
        stderr.write_bytes(b"")
        commands = [{"id": f"command-{number:06}", "file": "unit.c", "directory": str(root),
                     "arguments": ["clang", "-DNOTE=" + "x" * 1024, f"-DUNIT={number:06}", "-c", "unit.c"],
                     "source_sha256": hashlib.sha256(b"int unit;\n").hexdigest()}
                    for number in range(count)]
        build = {"schema": "gki-surface/1", "kind": "build", "source_root": str(root),
                 "config": {"sha256": "synthetic"}, "commands": commands}
        selected = list(enumerate(commands))
        totals = Counter()
        original_write = records.write_bytes
        original_summary = records.write_json
        original_encode = records.ENCODER.iterencode
        original_digest = records.digest

        def write(stream, raw, hasher):
            written = original_write(stream, raw, hasher)
            totals["bytes_written"] += written
            return written

        def summary(path, data):
            original_summary(path, data)
            totals["bytes_written"] += path.stat().st_size
            totals["summary_writes"] += 1

        def encode(value, *args, **kwargs):
            if value is build:
                totals["build_serializations"] += 1
            if isinstance(value, dict) and "arguments" in value and "selection_index" in value:
                totals["input_command_serializations"] += 1
            return original_encode(value, *args, **kwargs)

        def digest(path):
            if path.name in {"run-input.json", "run-events.jsonl"}:
                totals["whole_record_rehashes"] += 1
            return original_digest(path)

        gc.collect()
        # Source/build/selection allocations above are excluded, not hidden elsewhere.
        with patch.object(records, "write_bytes", write), patch.object(records, "write_json", summary), \
                patch.object(records.ENCODER, "iterencode", encode), patch.object(records, "digest", digest):
            tracemalloc.start()
            try:
                run = records.AstRunRecord(build, root, selected, 180)
                for number, entry in selected:
                    item = run.prepare(number, entry, number)
                    run.prepared(item, [str(root / "missing" / "clang"), "unit.c", "-fsyntax-only"])
                    run.starting(item, stderr)
                    run.running(item, None)
                    run.exited(item, 0)
                    run.completed(item, {"status": "OK"})
                    # Fixed-size synthetic checkpoint events isolate recording cost;
                    # no AST manifest, compiler, or tool binary is created/hashed.
                    link = {"path": str(root / "manifest.json"), "sha256": "0" * 64, "entry_count": number + 1}
                    run.emit("MANIFEST_PENDING", manifest=link)
                    run.emit("MANIFEST_COMMITTED", manifest=link)
                    run.data["manifest"] = dict(link, state="COMMITTED")
                run.finish("FINISHED")
                totals["peak_extra_bytes"] = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
        return {"commands": count, **totals}


class RecorderScalingTests(unittest.TestCase):
    def test_linear_writes_without_repeated_input_serialization(self):
        measurements = [measure_recording(count) for count in (64, 128, 256)]
        for row in measurements:
            self.assertEqual(row["summary_writes"], 3)
            self.assertEqual(row["build_serializations"], 1)
            self.assertEqual(row["input_command_serializations"], row["commands"])
            self.assertEqual(row.get("whole_record_rehashes", 0), 0)
        for first, second in zip(measurements, measurements[1:]):
            self.assertLess(second["bytes_written"], first["bytes_written"] * 2.3)
        self.assertLess(measurements[-1]["peak_extra_bytes"], measurements[0]["peak_extra_bytes"] + 128 * 1024)


if __name__ == "__main__":
    print(json.dumps([measure_recording(n) for n in (64, 128, 256)], indent=2))

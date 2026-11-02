"""Clang-free merge measurements; synthetic preparation is outside the timer.

Input creation streams facts/functions and never builds their combined list.
Reported bytes are logical merge payload/output writes, not filesystem writes,
SQLite journal traffic, RSS, or peak disk usage. tracemalloc measures Python
allocations during merge only, not native SQLite cache or fixture preparation.
"""
from __future__ import annotations

import gc
import json
import tempfile
import time
import tracemalloc
import unittest
from pathlib import Path
from unittest.mock import patch

from gki_surface.ast_merge import merge_ast
from gki_surface.model import digest
from ast_merge_fixtures import MergeFixture, reseal_events, write_json


def write_synthetic_manifest(fixture, run, records_per_command):
    """Replace the tiny manifest using one generated evidence record at a time."""
    path = run / "manifest.json"
    tiny = json.loads(path.read_bytes())
    encode = json.JSONEncoder(sort_keys=True, separators=(",", ":")).encode
    with path.open("w", encoding="utf-8") as stream:
        stream.write("{")
        for number, (key, value) in enumerate(tiny.items()):
            if number:
                stream.write(",")
            stream.write(encode(key) + ":")
            if key not in {"facts", "functions"}:
                stream.write(encode(value))
                continue
            stream.write("[")
            first = True
            for command_number, command in enumerate(fixture.build["commands"]):
                for ordinal in range(records_per_command):
                    item = {"command_id": command["id"], "translation_unit": command["file"],
                            "path": command["file"], "source_sha256": command["source_sha256"],
                            "line": ordinal + 1, "name": f"record_{command_number}_{ordinal:06}",
                            "measurement_payload": "x" * 1024}
                    if key == "facts":
                        item.update(struct="file_operations", bindings={"unlocked_ioctl": "handler"})
                    else:
                        item.update(trivial_stub=False, calls=[])
                    if not first:
                        stream.write(",")
                    stream.write(encode(item))
                    first = False
            stream.write("]")
        stream.write("}\n")
    # Re-link a final checkpoint honestly. This is fixture preparation only;
    # its command events are small and deliberately excluded from measurement.
    link = {"path": str(path), "sha256": digest(path), "entry_count": len(tiny["entries"])}
    events = [json.loads(line) for line in (run / "run-events.jsonl").read_bytes().splitlines()]
    for event in reversed(events):
        if event["event"] in {"MANIFEST_PENDING", "MANIFEST_COMMITTED"}:
            event["manifest"] = link
            if event["event"] == "MANIFEST_PENDING":
                break
    summary_path = run / "run-record.json"
    summary = json.loads(summary_path.read_bytes())
    summary["manifest"] = dict(link, state="COMMITTED")
    write_json(summary_path, summary)
    reseal_events(run, events)


def measure_merge(command_count, records_per_command):
    with tempfile.TemporaryDirectory() as temporary:
        fixture = MergeFixture(Path(temporary), command_count=command_count)
        run = fixture.make_run("part", range(command_count))
        write_synthetic_manifest(fixture, run, records_per_command)
        fixture.write_provenance()
        manifest_input_bytes = (run / "manifest.json").stat().st_size
        out = fixture.root / "merged"
        gc.collect()
        # Source/build/evidence/journal/manifest construction above is excluded.
        # No compiler, kernel build, or Clang process is permitted in merge.
        with patch("subprocess.Popen", side_effect=AssertionError("merge must not launch Clang")):
            tracemalloc.start()
            started = time.perf_counter()
            try:
                report = merge_ast(fixture.build_path, [run], fixture.provenance_path, out)
                elapsed = time.perf_counter() - started
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
        output_bytes = sum(path.stat().st_size for path in out.iterdir() if path.is_file())
        metrics = report["metrics"]
        return {"commands": command_count, "records_per_command_per_array": records_per_command,
                "facts": command_count * records_per_command,
                "functions": command_count * records_per_command,
                "input_manifest_bytes": manifest_input_bytes, "output_bytes": output_bytes,
                "bytes_written": metrics["bytes_written"],
                "peak_python_bytes": peak, "elapsed_seconds": elapsed,
                "reported_elapsed_seconds": metrics["elapsed_seconds"],
                "reported_records": metrics["records"]}


class MergeScalingTests(unittest.TestCase):
    def test_evidence_grows_without_accumulating_all_facts_or_functions(self):
        measurements = [measure_merge(4, count) for count in (32, 256, 2048)]
        for row in measurements:
            self.assertEqual(row["reported_records"],
                             {"entries": row["commands"], "facts": row["facts"],
                              "functions": row["functions"]})
            self.assertGreater(row["elapsed_seconds"], 0)
            self.assertGreater(row["reported_elapsed_seconds"], 0)
            # Output size plus one stored payload pass is expected; avoid
            # counting physical SQLite page/journal writes as logical payload.
            self.assertGreaterEqual(row["bytes_written"], row["output_bytes"] - 4096)
            self.assertLess(row["bytes_written"], row["input_manifest_bytes"] * 4 + 1024 * 1024)
        for small, large in zip(measurements, measurements[1:]):
            self.assertLess(large["bytes_written"], small["bytes_written"] * 9)
        # The largest input exceeds 20 MiB. Holding either full array or callback
        # records in Python would exceed this generous parser/buffer allowance.
        self.assertLess(measurements[-1]["peak_python_bytes"],
                        measurements[0]["peak_python_bytes"] + 3 * 1024 * 1024)

    def test_command_metadata_growth_is_measured_separately(self):
        measurements = [measure_merge(count, 1) for count in (16, 64)]
        for row in measurements:
            self.assertEqual(row["reported_records"]["entries"], row["commands"])
            self.assertGreater(row["peak_python_bytes"], 0)
        # Metadata may grow with command count; this test checks cumulative
        # payload writing stays proportional, rather than demanding O(1) RAM.
        self.assertLess(measurements[1]["bytes_written"], measurements[0]["bytes_written"] * 5)


if __name__ == "__main__":
    print(json.dumps([measure_merge(4, n) for n in (32, 256, 2048)] +
                     [measure_merge(n, 1) for n in (16, 64)], indent=2))

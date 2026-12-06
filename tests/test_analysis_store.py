import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from gki_surface.analysis_store import store_analysis
from gki_surface.model import SCHEMA


def analysis(handler="demo_ioctl", endpoint=True):
    endpoint_row = {"id": "endpoint-1", "namespace": "devfs", "kind": "device_node",
                    "path": "/dev/demo", "name": "demo", "resolution": "EXACT"}
    command = {"id": "command-1", "name": "DEMO_GET", "expression": "DEMO_GET",
               "handler": handler, "encoding": {"direction": "READ", "data_type": "int"},
               "case_source": {"path": "demo.c", "line": 4}}
    candidate = {"id": "candidate-1", "family": "file", "operation": "unlocked_ioctl",
                 "handler": handler, "source": {"path": "demo.c"},
                 "registration_paths": [{"api": "misc_register", "path": "demo.c", "line": 20,
                                          "guard": "1", "state": "PATH_FOUND"}]}
    return {"schema": SCHEMA, "kind": "analysis", "source_root": "/source",
            "source_digest": "source", "config_sha256": "config", "rule_version": "rules",
            "extractor_digest": "extractor", "interfaces": [candidate],
            "public_endpoints": [endpoint_row] if endpoint else [],
            "ioctl_commands": [command], "summary": {"interfaces": 1}}


class AnalysisStoreTests(unittest.TestCase):
    def test_incremental_upsert_and_jsonl(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            database, jsonl = root / "analysis.sqlite3", root / "analysis.jsonl"
            first = store_analysis(database, analysis(), jsonl=jsonl)
            self.assertEqual(first["summary"]["inserted"], 4)
            second = store_analysis(database, analysis(), jsonl=jsonl)
            self.assertEqual(second["summary"]["unchanged"], 4)
            changed = store_analysis(database, analysis("changed", endpoint=False), jsonl=jsonl)
            self.assertGreaterEqual(changed["summary"]["updated"], 2)
            self.assertEqual(changed["summary"]["removed"], 1)
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual(db.execute("SELECT handler FROM candidates").fetchone()[0], "changed")
                self.assertEqual(db.execute("SELECT count(*) FROM endpoints").fetchone()[0], 0)
            lines = [json.loads(line) for line in jsonl.read_text().splitlines()]
            self.assertEqual(lines[0]["kind"], "metadata")
            self.assertEqual({row["kind"] for row in lines[1:]}, {"candidate", "ioctl_command"})


if __name__ == "__main__":
    unittest.main()

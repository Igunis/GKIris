import json
import tempfile
import unittest
from pathlib import Path

from gki_surface.cli import main
from gki_surface.model import SCHEMA, read_json


class SchemaTest(unittest.TestCase):
    def test_legacy_document_is_upgraded_in_memory(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.json"
            path.write_text(json.dumps({"schema": "gki-surface/1", "kind": "build"}))
            self.assertEqual(read_json(path, "build")["schema"], SCHEMA)
            self.assertEqual(json.loads(path.read_text())["schema"], "gki-surface/1")

    def test_unknown_schema_and_non_object_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.json"
            for value in ({"schema": "gki-surface/999", "kind": "build"}, []):
                path.write_text(json.dumps(value))
                with self.assertRaises(ValueError):
                    read_json(path)

    def test_legacy_probe_report_without_inputs_is_not_relabelled(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            path.write_text(json.dumps({"schema": "gki-surface/1", "kind": "probe_report"}))
            with self.assertRaisesRegex(ValueError, "cannot be upgraded safely"):
                read_json(path)
            inputs = {name: {"path": name + ".json", "sha256": "0" * 64}
                      for name in ("catalog", "snapshot", "run")}
            path.write_text(json.dumps({"schema": "gki-surface/1", "kind": "probe_report",
                                        "inputs": inputs}))
            self.assertEqual(read_json(path, "probe_report")["schema"], SCHEMA)

    def test_schema_upgrade_writes_a_separate_current_document(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, output = root / "legacy.json", root / "current.json"
            source.write_text(json.dumps({"schema": "gki-surface/1", "kind": "inventory"}))
            self.assertEqual(main(["schema-upgrade", "--input", str(source),
                                   "--output", str(output)]), 0)
            self.assertEqual(json.loads(output.read_text())["schema"], SCHEMA)
            self.assertEqual(json.loads(source.read_text())["schema"], "gki-surface/1")
            self.assertEqual(main(["schema-upgrade", "--input", str(source),
                                   "--output", str(source)]), 2)


if __name__ == "__main__":
    unittest.main()

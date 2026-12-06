"""CLI outputs must never overwrite their inputs."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from gki_surface.cli import main
from gki_surface.model import SCHEMA, write_json


class CliOutputSafetyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source"
        self.source.mkdir()

    def run_cli(self, arguments):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return main(arguments)

    def test_build_import_cannot_replace_config(self):
        config = self.root / ".config"
        original = b"CONFIG_TEST=y\n"
        config.write_bytes(original)
        code = self.run_cli(["build-import", "--source", str(self.source),
                             "--config", str(config), "--output", str(config)])
        self.assertEqual(code, 2)
        self.assertEqual(config.read_bytes(), original)

    def test_index_output_must_be_outside_source(self):
        output = self.source / "index.json"
        code = self.run_cli(["index", "--source", str(self.source),
                             "--workers", "1", "--output", str(output)])
        self.assertEqual(code, 2)
        self.assertFalse(output.exists())

    def test_config_analysis_output_must_be_outside_component_source(self):
        output = self.source / "analysis-output"
        code = self.run_cli(["config-analyze", "--source", str(self.root),
                             "--component", "vendor", str(self.source),
                             "--output-dir", str(output)])
        self.assertEqual(code, 2)
        self.assertFalse(output.exists())

    def test_report_cannot_replace_analysis(self):
        analysis = self.root / "analysis.json"
        value = {"schema": SCHEMA, "kind": "analysis", "summary": {},
                 "interfaces": [], "syscalls": []}
        write_json(analysis, value)
        original = analysis.read_bytes()
        code = self.run_cli(["report", "--analysis", str(analysis),
                             "--output", str(analysis)])
        self.assertEqual(code, 2)
        self.assertEqual(analysis.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()

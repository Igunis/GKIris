import hashlib
import json
import unittest
from pathlib import Path

from gki_surface.analysis import Analyzer
from gki_surface.build import import_build
from gki_surface.source import index_tree


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/mini"
GOLD = json.loads((Path(__file__).with_name("public_surface_gold.json")).read_text())


class PublicSurfaceEvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for relative, expected in GOLD["source_files"].items():
            actual = hashlib.sha256((FIXTURE / relative).read_bytes()).hexdigest()
            if actual != expected:
                raise AssertionError(f"reviewed fixture changed: {relative}")
        index = index_tree(FIXTURE)
        build = import_build(FIXTURE, FIXTURE / "final.config", None, [],
                             "evaluation", capture_git=False)
        cls.analysis = Analyzer(index, build).run()

    def test_manually_reviewed_exact_public_paths(self):
        actual = {row["path"] for row in self.analysis["public_endpoints"]
                  if row["resolution"] == "EXACT"}
        self.assertTrue(set(GOLD["exact_paths"]) <= actual)
        self.assertTrue(all("path" in row for row in self.analysis["public_endpoints"]
                            if row["resolution"] == "EXACT"))

    def test_manually_reviewed_ioctl_encodings(self):
        actual = {row["name"]: row["encoding"] for row in self.analysis["ioctl_commands"]}
        self.assertEqual(actual, GOLD["ioctl_commands"])
        self.assertTrue(all(row["selector_state"] == "HANDLER_PARAMETER"
                            for row in self.analysis["ioctl_commands"]))


if __name__ == "__main__":
    unittest.main()

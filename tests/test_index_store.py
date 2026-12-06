import tempfile
import unittest
from pathlib import Path

from gki_surface.analysis import Analyzer
from gki_surface.build import import_build
from gki_surface.index_store import load_analysis_index
from gki_surface.model import write_json
from gki_surface.source import index_tree


FIXTURE = Path(__file__).parent / "fixtures/mini"


class DiskIndexTests(unittest.TestCase):
    def test_disk_backed_analysis_matches_in_memory_analysis(self):
        index = index_tree(FIXTURE)
        build = import_build(FIXTURE, FIXTURE / "final.config", None, [],
                             "disk-index-test", capture_git=False)
        expected = Analyzer(index, build).run()
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            path = root / "index.json"
            write_json(path, index)
            loaded = load_analysis_index(path, root / "facts.sqlite3")
            with Analyzer(loaded, build) as analyzer:
                actual = analyzer.run()
        self.assertEqual(actual, expected)

    def test_fact_store_is_reused_for_unchanged_index(self):
        index = index_tree(FIXTURE)
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            path, store = root / "index.json", root / "facts.sqlite3"
            write_json(path, index)
            first = load_analysis_index(path, store)
            first_store = first["_fact_store"]
            first_store.close()
            before = store.stat().st_mtime_ns
            second = load_analysis_index(path, store)
            second["_fact_store"].close()
            self.assertEqual(store.stat().st_mtime_ns, before)


if __name__ == "__main__":
    unittest.main()

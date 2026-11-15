import copy
import json
import os
import tempfile
import tracemalloc
import unittest
from pathlib import Path

from gki_surface.analysis import Analyzer
from gki_surface.ast_store import FunctionStore, JsonAstReader
from gki_surface.build import extract_ast, import_build
from gki_surface.model import SCHEMA, write_json
from gki_surface.source import index_tree


CODE = '''
struct file_operations { long (*unlocked_ioctl)(void *, int, long); };
struct miscdevice { const struct file_operations *fops; };
static long driver_ioctl(void *p, int c, long a) { return c; }
static const struct file_operations ops = { .unlocked_ioctl = driver_ioctl };
static struct miscdevice dev = { .fops = &ops };
static int misc_register(struct miscdevice *d) { return 0; }
static int setup(void) { return misc_register(&dev); }
#define module_init(fn)
module_init(setup);
'''


class AstStoreTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "driver.c").write_text(CODE)
        (self.root / "Makefile").write_text("obj-y += driver.o\n")
        (self.root / "config").write_text("")
        db = self.root / "compile_commands.json"
        db.write_text(json.dumps([{"directory": str(self.root), "file": "driver.c",
                                   "arguments": ["clang", "-c", "driver.c"]}]))
        self.index = index_tree(self.root)
        self.build = import_build(self.root, self.root / "config", db, [], "fixture", capture_git=False)
        cmd = self.build["commands"][0]
        entry = {k: cmd[k] for k in ("id", "file", "source_sha256", "module")}
        entry["status"] = "OK"
        ref = {"command_id": cmd["id"], "translation_unit": "driver.c", "path": "driver.c", "source_sha256": cmd["source_sha256"]}
        self.ast = {"schema": SCHEMA, "kind": "ast", "source_root": str(self.root),
                    "config_sha256": self.build["config"]["sha256"], "entries": [entry],
                    "facts": [{**ref, "name": "ops", "struct": "file_operations", "bindings": {"unlocked_ioctl": "driver_ioctl"}}],
                    "functions": [{**ref, "name": "driver_ioctl", "trivial_stub": False, "calls": []},
                                  {**ref, "name": "misc_register", "trivial_stub": True, "calls": []}]}
        self.path = self.root / "manifest.json"
        write_json(self.path, self.ast)

    def test_disk_analysis_matches_memory_including_registration_stub(self):
        expected = Analyzer(self.index, self.build, self.ast).run()
        with Analyzer(self.index, self.build, self.path, ast_cache_dir=self.root) as analyzer:
            self.assertEqual(analyzer.run(), expected)
            self.assertIn(("driver.c", "misc_register"), analyzer.ast_stubs)
            self.assertEqual(analyzer.ast_stubs[("driver.c", "misc_register")], self.ast["functions"][1:])
        self.assertEqual(list(self.root.glob('.analysis-ast-*')), [])

    def test_stale_function_evidence_is_not_added_to_store(self):
        stale = copy.deepcopy(self.ast)
        stale['functions'][0]['source_sha256'] = 'bad'
        stale['facts'][0]['source_sha256'] = 'bad'
        write_json(self.path, stale)
        with Analyzer(self.index, self.build, self.path, ast_cache_dir=self.root) as analyzer:
            self.assertNotIn(('driver.c', 'driver_ioctl'), analyzer.ast_stubs)
            self.assertEqual(analyzer.run(), Analyzer(self.index, self.build, stale).run())

    def test_command_mismatch_is_rejected(self):
        self.ast['entries'][0]['id'] = 'unknown'
        write_json(self.path, self.ast)
        with self.assertRaisesRegex(ValueError, 'command metadata'):
            Analyzer(self.index, self.build, self.path, ast_cache_dir=self.root)
        self.assertEqual(list(self.root.glob('.analysis-ast-*')), [])

    def test_malformed_shapes_and_duplicate_metadata_are_rejected(self):
        for field in ('entries', 'facts', 'functions'):
            bad = {**self.ast, field: {}}
            write_json(self.path, bad)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'Expected array'):
                JsonAstReader(self.path)
        self.path.write_text('{"schema":"gki-surface/1","schema":"different"}')
        with self.assertRaisesRegex(ValueError, 'Duplicate JSON field'):
            JsonAstReader(self.path)
        self.path.write_text('{broken')
        with self.assertRaisesRegex(ValueError, 'Malformed AST JSON'):
            JsonAstReader(self.path)

    def test_input_change_between_passes_is_rejected(self):
        reader = JsonAstReader(self.path)
        self.path.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'changed while reading'):
            list(reader.get('functions'))

    def test_registration_lookup_keeps_translation_units_separate(self):
        store = FunctionStore(self.root)
        self.addCleanup(store.close)
        for tu, stub in [('a.c', True), ('b.c', False)]:
            store.append({'path': 'shared.h', 'name': 'register', 'translation_unit': tu, 'trivial_stub': stub})
        store.finish()
        self.assertTrue(store.for_registration('register', 'a.c')[0]['trivial_stub'])
        self.assertFalse(store.for_registration('register', 'b.c')[0]['trivial_stub'])
        self.assertEqual(store.for_registration('register', 'missing.c'), [])

    def test_large_payloads_do_not_accumulate_in_python_memory(self):
        store = FunctionStore(self.root)
        self.addCleanup(store.close)
        tracemalloc.start()
        try:
            for n in range(5000):
                store.append({'path': 'header.h', 'name': f'fn_{n}', 'translation_unit': 'unit.c', 'body': 'x' * 8192})
            store.finish()
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 4 * 1024 * 1024)
        self.assertEqual(len(store), 5000)
        self.assertEqual(len(store[('header.h', 'fn_4999')][0]['body']), 8192)

    @unittest.skipUnless(os.environ.get('GKI_TEST_CLANG'), 'GKI_TEST_CLANG not set')
    def test_actual_clang_result_is_equivalent(self):
        output = self.root / 'clang-ast'
        manifest = extract_ast(self.build, output, compiler=os.environ['GKI_TEST_CLANG'], compress_ast=True)
        self.assertEqual(manifest['entries'][0]['status'], 'OK')
        expected = Analyzer(self.index, self.build, manifest).run()
        with Analyzer(self.index, self.build, output / 'manifest.json', ast_cache_dir=self.root) as analyzer:
            self.assertEqual(analyzer.run(), expected)


if __name__ == '__main__':
    unittest.main()

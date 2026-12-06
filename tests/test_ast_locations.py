"""Clang location paths belong to the recorded working directory."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from gki_surface.ast_recovery import recover_run
from gki_surface.build import extract_ast, import_build


@unittest.skipUnless(os.environ.get('GKI_TEST_CLANG'), 'Set GKI_TEST_CLANG')
class AstLocationTests(unittest.TestCase):
    def execute(self, shadow=False):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        work = Path(temporary.name).resolve()
        source, output = work / 'source', work / 'build'
        source.mkdir()
        output.mkdir()
        (output / 'generated.h').write_text('static inline int generated(void) { return 1; }\n')
        if shadow:
            (source / 'generated.h').write_text('/* different source file, not the included header */\n')
        unit = source / 'unit.c'
        unit.write_text('#include <generated.h>\nint entry(void) { return generated(); }\n')
        config = work / 'config'
        config.write_text('CONFIG_DEMO=y\n')
        database = work / 'commands.json'
        database.write_text(json.dumps([{'directory': str(output), 'file': str(unit),
            'arguments': [os.environ['GKI_TEST_CLANG'], '-I.', '-c', str(unit)]}]))
        build = import_build(source, config, database, [], 'fixture', capture_git=False)
        out = work / 'ast'
        manifest = extract_ast(build, out, compress_ast=True)
        self.assertEqual(manifest['entries'][0]['returncode'], 0)
        self.assertEqual(manifest['entries'][0]['status'], 'OK')
        self.assertEqual([(f['path'], f['name']) for f in manifest['functions']], [('unit.c', 'entry')])
        self.assertEqual(recover_run(out)['state'], 'FINISHED')

    def test_relative_generated_header_uses_compile_directory(self):
        self.execute()

    def test_generated_header_does_not_borrow_source_namesake_hash(self):
        self.execute(shadow=True)

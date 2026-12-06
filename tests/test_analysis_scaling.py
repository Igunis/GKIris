import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gki_surface.analysis import Analyzer
from gki_surface.build import import_build
from gki_surface.cli import main
from gki_surface.config import Config
from gki_surface.kbuild import Kbuild
from gki_surface.model import read_json
from gki_surface.source import index_tree


class ResolutionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / 'config').write_text('')
        index = index_tree(root)
        index['includes'] = [{'path': 'unit.c', 'target': 'header.h', 'guard': '1'},
                             {'path': 'header.h', 'target': 'nested.h', 'guard': '1'},
                             {'path': 'unit.c', 'target': 'inactive.h', 'guard': '0'}]
        self.analyzer = Analyzer(index, import_build(root, root / 'config', None, [], 'test', capture_git=False))
        self.addCleanup(self.analyzer.close)

    def test_scope_precedence_owner_and_array_order_are_preserved(self):
        def row(path, name='ops', **more):
            return {'path': path, 'name': name, 'base_name': 'ops', **more}
        nested = row('nested.h', static=True)
        header = row('header.h', static=True)
        external = row('elsewhere.c')
        local = row('unit.c', owner='fn', static=True)
        other_owner = row('unit.c', owner='different', static=True)
        hidden = row('inactive.h', static=True)
        collection = {'ops': [nested, external, local, header, other_owner, hidden]}
        # Cache construction must not change the original candidate order.
        self.assertEqual(self.analyzer.resolve('ops', 'unit.c', collection, 'fn'), [local])
        self.assertEqual(self.analyzer.resolve('ops', 'unit.c', collection), [nested, header])
        self.assertEqual(self.analyzer.resolve('ops', 'other.c', collection), [external])
        array = {'ops': [row('global.c', 'ops[3]'), row('global.c', 'ops[8]')]}
        self.assertEqual(self.analyzer.resolve('ops', 'unit.c', array), array['ops'])
        ambiguous = {'ops': [external, row('another.c')]}
        self.assertEqual(self.analyzer.resolve('ops', 'unit.c', ambiguous), [])
        self.assertEqual(self.analyzer.resolve('absent', 'unit.c', collection), [])

    def test_inactive_header_stub_does_not_shadow_external_definition(self):
        disabled = {'path': 'header.h', 'name': 'ops', 'guard': 'defined(CONFIG_MISSING)',
                    'static': True}
        external = {'path': 'elsewhere.c', 'name': 'ops', 'guard': '1', 'static': False}
        self.assertEqual(self.analyzer.resolve('ops', 'unit.c', {'ops': [disabled, external]}),
                         [external])

    def test_index_cli_reports_partial_failure_with_durable_file_error(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'source'
            source.mkdir()
            (source / 'file.c').write_text('struct file_operations ops = { .read = handler };')
            output = root / 'index.json'
            with patch('gki_surface.source.parse_file', side_effect=PermissionError('worker unavailable')), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as errors:
                status = main(['index', '--source', str(source), '--workers', '1', '--output', str(output)])
            self.assertEqual(status, 2)
            result = read_json(output, 'index')
            self.assertEqual(result['files'][0]['status'], 'PARSE_ERROR')
            self.assertIn('PermissionError', result['files'][0]['error'])
            self.assertIn('Incomplete index', errors.getvalue())


class RegistrationBudgetTests(unittest.TestCase):
    def test_unresolved_operation_table_keeps_registration_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'config').write_text('')
            (root / 'Makefile').write_text('obj-y += driver.o\n')
            (root / 'driver.c').write_text('''
struct file_operations { void *owner; };
static const struct file_operations opaque = { .owner = THIS_MODULE };
static int setup(void) { return register_chrdev(1, "opaque", &opaque); }
module_init(setup);
''')
            with Analyzer(index_tree(root), import_build(root, root / 'config', None, [], 'test', capture_git=False)) as analyzer:
                result = analyzer.run()
        item = next(i for i in result['interfaces'] if i['object'] == 'opaque')
        self.assertEqual(item['operation'], '<unresolved>')
        self.assertEqual(item['registration_state'], 'CONDITIONAL')
        self.assertEqual(item['registration_paths'][0]['api'], 'register_chrdev')

    def analyze(self, call_budget=4096, total_budget=100000):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'config').write_text('')
            (root / 'Makefile').write_text('obj-y += driver.o\n')
            (root / 'driver.c').write_text('''
struct file_operations { long (*read)(void); };
struct miscdevice { const struct file_operations *first; const struct file_operations *second; };
long handler(void) { return 1; }
static const struct file_operations blocked = { .read = handler };
static const struct file_operations live = { .read = handler };
static const struct file_operations independent = { .read = handler };
static struct miscdevice dev = {
#ifdef CONFIG_OFF
 .first = &blocked,
#endif
 .second = &live
};
static int setup(void) { misc_register(&dev); register_chrdev(1, "independent", &independent); return 0; }
module_init(setup);
''')
            with Analyzer(index_tree(root), import_build(root, root / 'config', None, [], 'test', capture_git=False),
                          registration_call_budget=call_budget, registration_total_budget=total_budget) as analyzer:
                return analyzer.run()

    def test_per_call_limit_marks_affected_objects_unknown_and_keeps_other_calls(self):
        complete = self.analyze()
        expected = {i['object']: i for i in complete['interfaces']}
        self.assertEqual(expected['blocked']['registration_state'], 'KNOWN_PATHS_BLOCKED')
        self.assertEqual(expected['live']['registration_state'], 'CONDITIONAL')
        result = self.analyze(call_budget=2)
        items = {i['object']: i for i in result['interfaces']}
        self.assertEqual(items['blocked']['registration_state'], 'UNKNOWN')
        self.assertEqual(items['live']['registration_state'], 'UNKNOWN')
        self.assertEqual(items['independent']['registration_state'], 'CONDITIONAL')
        self.assertFalse(items['independent']['registration_search']['resource_limit_reached'])
        for name in ('blocked', 'live'):
            self.assertIn('REGISTRATION_SEARCH_RESOURCE_LIMIT', items[name]['reasons'])
            self.assertTrue(items[name]['registration_search']['diagnostic_ids'])
        search = result['registration_search']
        self.assertEqual((search['calls_processed'], search['calls_total']), (2, 2))
        self.assertEqual(search['diagnostics'][0]['reasons'], ['REGISTRATION_CALL_STATE_LIMIT'])

    def test_global_limit_records_unprocessed_calls_and_never_claims_denial(self):
        result = self.analyze(total_budget=1)
        search = result['registration_search']
        self.assertEqual(search['states'], 1)
        self.assertEqual((search['calls_processed'], search['calls_total']), (1, 2))
        self.assertTrue(search['global_limit_reached'])
        self.assertTrue(all(i['registration_state'] == 'UNKNOWN' for i in result['interfaces']))
        self.assertTrue(all(i['registration_search']['resource_limit_reached'] for i in result['interfaces']))

    def test_sufficient_budget_preserves_results_and_invalid_limits_are_rejected(self):
        result = self.analyze()
        self.assertFalse(result['registration_search']['global_limit_reached'])
        self.assertEqual(result['registration_search']['diagnostics'], [])
        self.assertFalse(any(i['registration_search']['resource_limit_reached'] for i in result['interfaces']))
        for value in (0, -1, True, 1.5):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'positive integers'):
                self.analyze(call_budget=value)


class KbuildScalingTests(unittest.TestCase):
    def test_repeated_composite_paths_reuse_results_and_keep_configuration_separate(self):
        from gki_surface.kbuild import all_of
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            lines = ['obj-$(CONFIG_DRIVER) += level0.o']
            for n in range(10):
                lines.extend(f'level{n}-{suffix} += level{n + 1}.o' for suffix in ('y', 'm', 'objs'))
            (root / 'Makefile').write_text('\n'.join(lines))
            kb = Kbuild(root)
            # Many syntactic routes share the same composite query. Checking
            # work count avoids a machine-dependent timing assertion.
            with patch('gki_surface.kbuild.all_of', wraps=all_of) as calls:
                builtin = kb.explain('level10.c', Config({'CONFIG_DRIVER': 'y'}))
            self.assertLess(calls.call_count, 5000)
            disabled = kb.explain('level10.c', Config({'CONFIG_DRIVER': 'n'}))
            self.assertEqual(builtin['state'], 'SELECTED')
            self.assertEqual(disabled['state'], 'EXCLUDED')
            self.assertEqual(builtin['evidence'], disabled['evidence'])
            self.assertEqual(len({(r['line'], r['suffix']) for r in builtin['evidence']}), len(builtin['evidence']))

    def test_composite_cycle_stays_unknown(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'Makefile').write_text('a-y += b.o\nb-y += a.o\n')
            result = Kbuild(root).explain('a.c', Config({}))
            self.assertEqual(result['state'], 'UNKNOWN')
            self.assertIn('KBUILD_CYCLE', result['guard'])


if __name__ == '__main__':
    unittest.main()

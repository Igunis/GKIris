import os
from pathlib import Path
import unittest

from gki_surface.config import Config
from gki_surface.model import identity
from gki_surface.source import parse_file


GUARDED = b'''#ifdef CONFIG_DEMO
static long metrics_show(void *a, void *b, char *buf) { return 1; }
static struct kobj_attribute report = __ATTR_RO(metrics);
#endif
'''


class SourceCoverageTests(unittest.TestCase):
    def test_attr_ro_guarded_identity(self):
        parsed = parse_file('driver.c', GUARDED)
        self.assertEqual(len(parsed['objects']), 1)
        obj = parsed['objects'][0]
        self.assertEqual([f['value'] for f in obj['fields']], ['metrics_show'])
        self.assertEqual(obj['id'], identity('driver.c', 'report', 3))
        self.assertEqual((obj['name'], obj['base_name'], obj['path'], obj['line']), ('report', 'report', 'driver.c', 3))
        self.assertEqual((obj['origin'], obj['macro']), ('tree_sitter', '__ATTR_RO'))
        self.assertEqual(obj['references'], ['__ATTR_RO', 'metrics', 'metrics_show'])
        self.assertEqual(obj['fields'], [dict(field='show', value='metrics_show', line=3, guard=obj['guard'])])
        self.assertEqual([f['name'] for f in parsed['functions']], ['metrics_show'])
        self.assertEqual(len(parsed['calls']), 1)
        self.assertFalse(any(d.get('macro') == '__ATTR_RO' for d in parsed['diagnostics']))
        for value, expected in [('y', True), ('n', False)]:
            self.assertIs(Config({'CONFIG_DEMO': value}).evaluate(obj['guard']), expected)
            self.assertIs(Config({'CONFIG_DEMO': value}).evaluate(obj['fields'][0]['guard']), expected)

    def test_multiline_argument_and_absent_body(self):
        parsed = parse_file('other.c', b'static const struct kobj_attribute state =\n  __ATTR_RO(\n  status\n);\n')
        obj = parsed['objects'][0]
        self.assertEqual(obj['fields'], [dict(field='show', value='status_show', line=2, guard='1')])
        self.assertEqual(obj['id'], identity('other.c', 'state', 2))
        self.assertEqual(parsed['functions'], [])

    def test_direct_fields_and_null_unchanged(self):
        parsed = parse_file('direct.c', b'static struct kobj_attribute attr = { .show = custom_show, .store = NULL };')
        obj = parsed['objects'][0]
        self.assertEqual([(f['field'], f['value']) for f in obj['fields']], [('show', 'custom_show'), ('store', 'NULL')])
        self.assertEqual(obj['origin'], 'tree_sitter')
        self.assertNotIn('macro', obj)

    def test_unhandled_calls_on_same_line_remain_diagnosed(self):
        code = ('/* 한 */ static struct kobj_attribute good = __ATTR_RO(alpha); '
                'static struct kobj_attribute bad = __ATTR_RO(beta + 1); '
                'static struct kobj_attribute other = __ATTR_RW(gamma);').encode()
        parsed = parse_file('mixed.c', code)
        objs = {o['name']: o for o in parsed['objects']}
        self.assertEqual([f['value'] for f in objs['good']['fields']], ['alpha_show'])
        self.assertEqual(objs['bad']['fields'], [])
        self.assertEqual(objs['other']['fields'], [])
        macros = [d['macro'] for d in parsed['diagnostics'] if d['reason']=='UNMODELED_INTERFACE_MACRO']
        self.assertCountEqual(macros, ['__ATTR_RO', '__ATTR_RW'])

    def test_definitions_comments_strings_and_unsupported_forms(self):
        code = b'''#define TEMPLATE(x) \\
 static struct kobj_attribute definition = __ATTR_RO(x)
/* static struct kobj_attribute commented = __ATTR_RO(fake); */
static const char *s = "struct kobj_attribute quoted = __ATTR_RO(fake);";
static struct freq_attr wrong_type = __ATTR_RO(freq);
static struct kobj_attribute *pointer = __ATTR_RO(ptr);
static struct kobj_attribute array[1] = __ATTR_RO(arr);
static struct kobj_attribute expression = __ATTR_RO(name + 1);
static struct kobj_attribute nested = __ATTR_RO(WRAP(name));
static struct kobj_attribute empty = __ATTR_RO();
static struct kobj_attribute multiple = __ATTR_RO(one, two);
static struct kobj_attribute numeric = __ATTR_RO(123);
static struct kobj_attribute wrapper = WRAP_ATTR(name);
'''
        parsed = parse_file('negative.c', code)
        self.assertFalse(any(o['name'] in {'definition','commented','quoted'} for o in parsed['objects']))
        self.assertFalse(any(o.get('macro')=='__ATTR_RO' for o in parsed['objects']))
        self.assertFalse(any(f['field']=='show' for o in parsed['objects'] for f in o['fields']))
        self.assertEqual(parsed['functions'], [])

    @unittest.skipUnless(os.environ.get('GKI_COMMON_ROOT'), 'GKI_COMMON_ROOT not set')
    def test_real_v9fs_attr_ro(self):
        root = Path(os.environ['GKI_COMMON_ROOT'])
        parsed = parse_file('fs/9p/v9fs.c', (root/'fs/9p/v9fs.c').read_bytes())
        matches = [o for o in parsed['objects'] if o['id']=='80b39001b5d97179aefa6d22']
        self.assertEqual(len(matches), 1)
        obj = matches[0]
        self.assertEqual(obj['name'], 'v9fs_attr_cache')
        self.assertEqual(obj['guard'], '((defined(CONFIG_9P_FSCACHE)))')
        self.assertEqual(obj['fields'], [dict(field='show', value='caches_show', line=579, guard=obj['guard'])])
        self.assertIn('caches_show', obj['references'])
        self.assertEqual(len([f for f in parsed['functions'] if f['name']=='caches_show']), 1)
        self.assertFalse(any(d.get('macro')=='__ATTR_RO' and d['line']==579 for d in parsed['diagnostics']))


if __name__ == '__main__':
    unittest.main()

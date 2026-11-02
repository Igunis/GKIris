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


class DebugfsAttributeTests(unittest.TestCase):
    @staticmethod
    def operations(name):
        return dict(open=name+'_open', release='simple_attr_release', read='debugfs_attr_read',
                    write='debugfs_attr_write', llseek='no_llseek')

    def assert_object(self, obj, name, path, line):
        self.assertEqual((obj['id'], obj['name'], obj['base_name']), (identity(path, name, line), name, name))
        self.assertEqual((obj['struct'], obj['path'], obj['line']), ('file_operations', path, line))
        self.assertEqual((obj['origin'], obj['macro'], obj['static']), ('modeled_macro', 'DEFINE_DEBUGFS_ATTRIBUTE', True))
        expected = dict(owner='THIS_MODULE', **self.operations(name))
        self.assertEqual({f['field']: f['value'] for f in obj['fields']}, expected)
        self.assertEqual(len(obj['fields']), 6)  # owner metadata + five operations
        self.assertTrue(all(f['line']==line and f['guard']==obj['guard'] for f in obj['fields']))
        self.assertEqual(obj['references'], sorted(expected.values()))

    def test_guarded_object_and_null_set(self):
        parsed = parse_file('debug.c', b'#ifdef CONFIG_DEMO\nDEFINE_DEBUGFS_ATTRIBUTE(meter, measure, NULL, "%llu\\n");\n#endif\n')
        self.assertEqual(len(parsed['objects']), 1)
        obj = parsed['objects'][0]
        self.assert_object(obj, 'meter', 'debug.c', 2)
        self.assertIsNone(obj['owner'])
        self.assertIs(Config({'CONFIG_DEMO':'y'}).evaluate(obj['guard']), True)
        self.assertIs(Config({'CONFIG_DEMO':'n'}).evaluate(obj['guard']), False)
        self.assertEqual(parsed['functions'], [])
        self.assertEqual(len(parsed['calls']), 1)
        self.assertEqual(parsed['calls'][0]['args'], ['meter','measure','NULL','"%llu\\n"'])
        self.assertFalse(any(d.get('macro')=='DEFINE_DEBUGFS_ATTRIBUTE' for d in parsed['diagnostics']))

    def test_multiline_strings_null_get_and_else(self):
        code = b'''#ifdef CONFIG_DEMO
DEFINE_DEBUGFS_ATTRIBUTE(
    writer, NULL, update, "%llu, units (x), \\\"quoted\\\"\\n");
#else
DEFINE_DEBUGFS_ATTRIBUTE(empty, 0, NULL, "%ll" "u\\n");
#endif
'''
        parsed = parse_file('strings.c', code)
        self.assertEqual(len(parsed['objects']), 2)
        for obj, name, line in zip(parsed['objects'], ['writer','empty'], [2,5]):
            self.assert_object(obj, name, 'strings.c', line)
        self.assertIs(Config({'CONFIG_DEMO':'y'}).evaluate(parsed['objects'][1]['guard']), False)
        self.assertIs(Config({'CONFIG_DEMO':'n'}).evaluate(parsed['objects'][1]['guard']), True)
        self.assertEqual([len(c['args']) for c in parsed['calls']], [4,4])
        self.assertEqual(parsed['functions'], [])

    def test_mixed_calls_diagnosed_by_location(self):
        code = ('/* 한 */ DEFINE_DEBUGFS_ATTRIBUTE(ok, reader, writer, "%u"); '
                'DEFINE_DEBUGFS_ATTRIBUTE(bad, WRAP(a, b), NULL, "%u"); '
                'DEFINE_DEBUGFS_ATTRIBUTE(fmt, reader, NULL, FORMAT(a, b)); '
                'DEFINE_DEBUGFS_ATTRIBUTE_SIGNED(signed_ops, reader, NULL, "%d");').encode()
        parsed = parse_file('mixed.c', code)
        self.assertEqual([o['name'] for o in parsed['objects']], ['ok'])
        macros = [d['macro'] for d in parsed['diagnostics'] if d['reason']=='UNMODELED_INTERFACE_MACRO']
        self.assertCountEqual(macros, ['DEFINE_DEBUGFS_ATTRIBUTE']*2 + ['DEFINE_DEBUGFS_ATTRIBUTE_SIGNED'])
        self.assertEqual(len(parsed['calls']), 6)  # four macros plus WRAP and FORMAT

    def test_definitions_comments_strings_and_unsupported_arguments(self):
        code = b'''#define MAKE(x) \\
 DEFINE_DEBUGFS_ATTRIBUTE(x, read_value, NULL, "%u")
/* DEFINE_DEBUGFS_ATTRIBUTE(commented, read_value, NULL, "%u"); */
static const char *s = "DEFINE_DEBUGFS_ATTRIBUTE(quoted, get, NULL, fmt);";
WRAP(DEFINE_DEBUGFS_ATTRIBUTE(nested, read_value, NULL, "%u"));
DEFINE_DEBUGFS_ATTRIBUTE(bad + name, read_value, NULL, "%u");
DEFINE_DEBUGFS_ATTRIBUTE(pointer, &read_value, NULL, "%u");
DEFINE_DEBUGFS_ATTRIBUTE(cast, (void *)0, NULL, "%u");
DEFINE_DEBUGFS_ATTRIBUTE(number, 1, NULL, "%u");
DEFINE_DEBUGFS_ATTRIBUTE(fmt, read_value, NULL, FORMAT);
DEFINE_DEBUGFS_ATTRIBUTE(short_args, read_value, NULL);
DEFINE_DEBUGFS_ATTRIBUTE(extra, read_value, NULL, "%u", false);
DEFINE_DEBUGFS_ATTRIBUTE_XSIGNED(xsigned, read_value, NULL, "%d", true);
'''
        parsed = parse_file('negative.c', code)
        self.assertEqual(parsed['objects'], [])
        self.assertEqual(parsed['functions'], [])
        self.assertTrue(any(d.get('macro')=='DEFINE_DEBUGFS_ATTRIBUTE' for d in parsed['diagnostics']))

    def test_macro_only_index_filter(self):
        from tempfile import TemporaryDirectory
        from gki_surface.source import index_tree
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'only.c').write_text('DEFINE_DEBUGFS_ATTRIBUTE(alone, NULL, NULL, "%u");\n')
            index = index_tree(root)
            self.assertEqual(len(index['objects']), 1)
            self.assertEqual(index['files'][0]['status'], 'PARSED')
            self.assert_object(index['objects'][0], 'alone', 'only.c', 1)

    def test_index_to_analyzer_preserves_five_conditional_candidates(self):
        from tempfile import TemporaryDirectory
        from gki_surface.source import index_tree
        from gki_surface.analysis import Analyzer
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'only.c').write_text('#ifdef CONFIG_DEMO\nDEFINE_DEBUGFS_ATTRIBUTE(meter, measure, NULL, "%u");\n#endif\n')
            (root/'Makefile').write_text('obj-y += only.o\n')
            index = index_tree(root)
            previous_ids = None
            for values, binding, registration in [({'CONFIG_DEMO':'y'},'SOURCE_CANDIDATE','UNKNOWN'),
                    ({'CONFIG_DEMO':'n'},'EXCLUDED_BY_CONFIG','INTERFACE_EXCLUDED'),
                    ({},'SOURCE_CANDIDATE','UNKNOWN')]:
                build = dict(source_root=str(root), config=dict(values=values,kind='fragment',sha256='test'),
                             commands=[],build_status='BUILD_NOT_VERIFIED')
                result = Analyzer(index, build).run()
                items = result['interfaces']
                self.assertEqual(len(items), 5)
                self.assertEqual({i['operation']:i['handler'] for i in items}, self.operations('meter'))
                ids = {i['id'] for i in items}
                self.assertEqual(len(ids), 5)
                if previous_ids is not None:
                    self.assertEqual(ids, previous_ids)
                previous_ids = ids
                for item in items:
                    self.assertEqual((item['binding_state'],item['registration_state']), (binding,registration))
                    self.assertEqual(item['build']['state'], 'SELECTED')
                    self.assertEqual('GUARD_UNRESOLVED' in item['reasons'], not bool(values))
                    self.assertIn('HANDLER_TARGET_UNRESOLVED', item['reasons'])
                    self.assertEqual(item['delegation'], [])
                self.assertEqual(result['build_status'], 'BUILD_NOT_VERIFIED')

    @unittest.skipUnless(os.environ.get('GKI_COMMON_ROOT'), 'GKI_COMMON_ROOT not set')
    def test_real_cma_five_macro_objects(self):
        root = Path(os.environ['GKI_COMMON_ROOT'])
        parsed = parse_file('mm/cma_debug.c', (root/'mm/cma_debug.c').read_bytes())
        objects = [o for o in parsed['objects'] if o.get('macro')=='DEFINE_DEBUGFS_ATTRIBUTE']
        expected = [('cma_debugfs_fops',32,'cma_debugfs_get','NULL'), ('cma_used_fops',47,'cma_used_get','NULL'),
                    ('cma_maxchunk_fops',69,'cma_maxchunk_get','NULL'), ('cma_free_fops',129,'NULL','cma_free_write'),
                    ('cma_alloc_fops',161,'NULL','cma_alloc_write')]
        self.assertEqual(len(objects), 5)
        for obj, (name, line, getter, setter) in zip(objects, expected):
            self.assert_object(obj, name, 'mm/cma_debug.c', line)
            self.assertEqual(obj['guard'], '1')
            call = next(c for c in parsed['calls'] if c['callee']=='DEFINE_DEBUGFS_ATTRIBUTE' and c['line']==line)
            self.assertEqual(call['args'][:3], [name,getter,setter])
            self.assertFalse(any(f['name']==name+'_open' for f in parsed['functions']))
        self.assertFalse(any(d.get('macro')=='DEFINE_DEBUGFS_ATTRIBUTE' for d in parsed['diagnostics']))
        self.assertFalse(any(c['callee']=='simple_attr_open' for c in parsed['calls']))


CPUREGS_DEFINITION = br'''#define CPUREGS_ATTR_RO(_name, _field) \
static ssize_t _name##_show(struct kobject *kobj, \
struct kobj_attribute *attr, char *buf) \
{ \
    struct cpuinfo_arm64 *info = kobj_to_cpuinfo(kobj); \
    if (info->reg_midr) \
        return sprintf(buf, "0x%016llx\n", info->reg_##_field); \
    else \
        return 0; \
} \
static struct kobj_attribute cpuregs_attr_##_name = __ATTR_RO(_name)
'''


class CpuregAttributeTests(unittest.TestCase):
    def test_definition_backed_names_and_runtime_condition(self):
        code = CPUREGS_DEFINITION + b'CPUREGS_ATTR_RO(status_el1, status);\nCPUREGS_ATTR_RO(other, alternate);\n'
        parsed = parse_file('cpu.c', code)
        self.assertEqual(len(parsed['objects']), 2)
        for obj, name, line in zip(parsed['objects'], ['status_el1','other'], [12,13]):
            self.assertEqual(obj['id'], identity('cpu.c','cpuregs_attr_'+name,line))
            self.assertEqual((obj['name'],obj['base_name'],obj['struct']), ('cpuregs_attr_'+name,'cpuregs_attr_'+name,'kobj_attribute'))
            self.assertEqual(obj['guard'], '1')  # info->reg_midr is a runtime body condition
            self.assertEqual(obj['fields'], [dict(field='show',value=name+'_show',line=line,guard='1')])
            self.assertEqual(obj['references'], [name+'_show'])
            self.assertEqual((obj['origin'],obj['macro']), ('modeled_macro','CPUREGS_ATTR_RO'))
            self.assertTrue(obj['static'])
            self.assertIsNone(obj['owner'])
        self.assertEqual(parsed['functions'], [])
        self.assertFalse(any(d.get('macro')=='CPUREGS_ATTR_RO' for d in parsed['diagnostics']))

    def test_guarded_and_else_calls(self):
        parsed = parse_file('cpu.c', CPUREGS_DEFINITION+b'#ifdef CONFIG_DEMO\nCPUREGS_ATTR_RO(on, x);\n#else\nCPUREGS_ATTR_RO(off, y);\n#endif\n')
        self.assertEqual(len(parsed['objects']), 2)
        for obj, enabled in zip(parsed['objects'], [True,False]):
            self.assertIs(Config({'CONFIG_DEMO':'y'}).evaluate(obj['guard']),enabled)
            self.assertIs(Config({'CONFIG_DEMO':'n'}).evaluate(obj['fields'][0]['guard']),not enabled)
            self.assertEqual(obj['fields'][0]['guard'],obj['guard'])

    def test_missing_changed_redefined_or_conditional_definition(self):
        call = b'CPUREGS_ATTR_RO(status, reg);\n'
        sources = [call, call+CPUREGS_DEFINITION,
            CPUREGS_DEFINITION.replace(b'cpuregs_attr_##_name',b'other_##_name')+call,
            CPUREGS_DEFINITION.replace(b'_name##_show',b'_field##_show')+call,
            CPUREGS_DEFINITION.replace(b'__ATTR_RO(_name)',b'__ATTR_RO(_field)')+call,
            CPUREGS_DEFINITION+b'#define CPUREGS_ATTR_RO(a,b) different(a)\n'+call,
            CPUREGS_DEFINITION+b'#undef CPUREGS_ATTR_RO\n'+call,
            b'#ifdef CONFIG_DEFINE\n'+CPUREGS_DEFINITION+b'#endif\n'+call,
            CPUREGS_DEFINITION+b'#define __ATTR_RO(x) something_else\n'+call]
        for code in sources:
            with self.subTest(code=code):
                parsed = parse_file('unknown.c',code)
                self.assertFalse(any(o.get('macro')=='CPUREGS_ATTR_RO' for o in parsed['objects']))
                self.assertTrue(any(d.get('macro')=='CPUREGS_ATTR_RO' for d in parsed['diagnostics']))

    def test_unsupported_arguments_and_non_calls(self):
        code = CPUREGS_DEFINITION + b'''/* CPUREGS_ATTR_RO(commented, x); */
static char *s = "CPUREGS_ATTR_RO(quoted, x);";
#define OTHER CPUREGS_ATTR_RO(defined, x)
CPUREGS_ATTR_RO(bad + name, x);
CPUREGS_ATTR_RO(nested, WRAP(x));
WRAP(CPUREGS_ATTR_RO(wrapped, x));
CPUREGS_ATTR_RO(extra, x, y);
CPUREGS_ATTR_RO(valid, x);
'''
        parsed = parse_file('mixed.c',code)
        self.assertEqual([o['name'] for o in parsed['objects']],['cpuregs_attr_valid'])
        lines=[d['line'] for d in parsed['diagnostics'] if d.get('macro')=='CPUREGS_ATTR_RO']
        self.assertNotIn(19,lines)
        self.assertTrue(all(line in lines for line in [15,16,17,18]))

    def test_macro_only_file_is_inventoried_as_unresolved(self):
        from tempfile import TemporaryDirectory
        from gki_surface.source import index_tree
        with TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'only.c').write_text('CPUREGS_ATTR_RO(unknown, reg);\n')
            index=index_tree(root)
            self.assertEqual(index['files'][0]['status'],'PARSED_WITH_ERRORS')
            self.assertEqual(index['objects'],[])
            self.assertTrue(any(d.get('macro')=='CPUREGS_ATTR_RO' for d in index['diagnostics']))

    def test_index_analyzer_conditions_and_unresolved_handler(self):
        from tempfile import TemporaryDirectory
        from gki_surface.source import index_tree
        from gki_surface.analysis import Analyzer
        with TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'cpu.c').write_bytes(CPUREGS_DEFINITION+b'#ifdef CONFIG_DEMO\nCPUREGS_ATTR_RO(status, x);\n#endif\n')
            (root/'Makefile').write_text('obj-y += cpu.o\n')
            index=index_tree(root)
            ids=[]
            for values,binding,registration in [({'CONFIG_DEMO':'y'},'SOURCE_CANDIDATE','UNKNOWN'),
                    ({'CONFIG_DEMO':'n'},'EXCLUDED_BY_CONFIG','INTERFACE_EXCLUDED'),({},'SOURCE_CANDIDATE','UNKNOWN')]:
                build=dict(source_root=str(root),config=dict(values=values,kind='fragment',sha256='test'),commands=[],build_status='BUILD_NOT_VERIFIED')
                result=Analyzer(index,build).run()
                self.assertEqual(len(result['interfaces']),1)
                item=result['interfaces'][0]
                ids.append(item['id'])
                self.assertEqual((item['operation'],item['handler']),('show','status_show'))
                self.assertEqual((item['binding_state'],item['registration_state']),(binding,registration))
                self.assertIn('HANDLER_TARGET_UNRESOLVED',item['reasons'])
                self.assertEqual('GUARD_UNRESOLVED' in item['reasons'],not bool(values))
                self.assertEqual(item['registration_paths'],[])
            self.assertEqual(len(set(ids)),1)

    @unittest.skipUnless(os.environ.get('GKI_COMMON_ROOT'),'GKI_COMMON_ROOT not set')
    def test_real_cpuinfo_three_objects(self):
        root=Path(os.environ['GKI_COMMON_ROOT'])
        parsed=parse_file('arch/arm64/kernel/cpuinfo.c',(root/'arch/arm64/kernel/cpuinfo.c').read_bytes())
        objects=[o for o in parsed['objects'] if o.get('macro')=='CPUREGS_ATTR_RO']
        self.assertEqual(len(objects),3)
        for obj,name,line in zip(objects,['midr_el1','revidr_el1','smidr_el1'],[277,278,279]):
            self.assertEqual(obj['name'],'cpuregs_attr_'+name)
            self.assertEqual(obj['id'],identity('arch/arm64/kernel/cpuinfo.c',obj['name'],line))
            self.assertEqual(obj['fields'],[dict(field='show',value=name+'_show',line=line,guard='1')])
            self.assertEqual(obj['guard'],'1')
            self.assertFalse(any(f['name']==name+'_show' for f in parsed['functions']))
        self.assertFalse(any(d.get('macro')=='CPUREGS_ATTR_RO' for d in parsed['diagnostics']))


if __name__ == '__main__':
    unittest.main()

"""Comment boundaries and conservative signed CPP arithmetic (overall review)."""
import os
from pathlib import Path
import tempfile
import unittest

from gki_surface.analysis import Analyzer
from gki_surface.build import import_build
from gki_surface.config import Config
from gki_surface.kbuild import Kbuild
from gki_surface.source import index_tree, parse_file
from gki_surface.syscalls import syscall_inventory


SIGNED = {
    '(-3 % 2) == -1': True, '(3 % -2) == 1': True,
    '(-3 / 2) == -1': True, '(-3 / -2) == 1': True,
    '(-3 % -2) == -1': True, '(3 / -2) == -1': True,
    '(9007199254740993 / 1) == 9007199254740993': True,
    '(9223372036854775807 / 1) == 9223372036854775807': True,
    '(5 % 2) == 1': True, '((5 & 3) | 8) == 9': True,
    '((1 << 62) >> 62) == 1': True, '~0 == -1': True,
    '(-9223372036854775807 - 1) < 0': True,
}
UNSUPPORTED = ['~0U > 0', '(0U - 1U) > 0', '(-1 < 1U)',
    '9223372036854775808 > 0', '(9223372036854775807 + 1) > 0',
    '(-9223372036854775807 - 1) / -1', '1 / 0', '1 % 0',
    '1 << 63', '-1 << 1', '-1 >> 1', '1 << -1', '1 << 64']


class OverallRegressions(unittest.TestCase):
    def parse(self, text):
        return parse_file('driver.c', text.encode())

    def root(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Path(temp.name)

    def analyze(self, root, text):
        (root/'driver.c').write_text(text)
        (root/'Makefile').write_text('obj-y += driver.o\n')
        (root/'final.config').write_text('CONFIG_MODULES=y\n')
        index = index_tree(root)
        build = import_build(root, root/'final.config', None, [], 'arm64', capture_git=False)
        return Analyzer(index, build).run()['interfaces']

    def test_comments_and_strings_are_not_macro_calls(self):
        for macro in ('DEVICE_ATTR_RO(fake);', 'module_init(fake);', 'module_platform_driver(fake);',
                      'module_misc_device(fake);', 'builtin_misc_device(fake);',
                      'module_driver(fake, misc_register, misc_deregister);', 'UNSUPPORTED_ATTR(fake);'):
            for wrapper in ('/* %s */', 'const char *text = "%s";', '// %s\n'):
                with self.subTest(macro=macro, wrapper=wrapper):
                    data = self.parse(wrapper % macro)
                    self.assertFalse(data['roots'])
                    self.assertFalse(data['functions'])
                    self.assertFalse([o for o in data['objects'] if o.get('origin')=='modeled_macro'])
                    self.assertFalse([c for c in data['calls'] if c.get('origin')=='modeled_macro'])
                    self.assertFalse([d for d in data['diagnostics'] if d['reason']=='UNMODELED_INTERFACE_MACRO'])

    def test_scsi_comment_does_not_absorb_adjacent_declaration(self):
        data = self.parse('/* DEVICE_ATTR(state) clashes with dev_attr_state for sdev */\n'
            'static struct device_attribute dev_attr_hstate =\n'
            '__ATTR(state, S_IRUGO | S_IWUSR, show_shost_state, store_shost_state);\n')
        self.assertEqual([o['name'] for o in data['objects']], ['dev_attr_hstate'])

    def test_normal_macros_keep_fields_calls_and_byte_offsets(self):
        source = '/* 한글 */ DEVICE_ATTR_RO(real); /* tail */ module_misc_device(real);\n'
        data = self.parse(source)
        self.assertEqual([o['name'] for o in data['objects']], ['dev_attr_real'])
        calls = [c for c in data['calls'] if c['callee'] in ('module_misc_device','misc_register')]
        self.assertEqual(sorted(c['callee'] for c in calls), ['misc_register','module_misc_device'])
        self.assertEqual({c['offset'] for c in calls}, {source.encode().index(b'module_misc_device')})
        self.assertEqual(data['objects'][0]['fields'][0]['value'], 'real_show')

    def test_spliced_comment_and_string_delimiters(self):
        text = ('// comment \\\nDEVICE_ATTR_RO(fake);\n'
                '/\\\n* module_misc_device(fake); */\n'
                'const char *s = "/* module_init(fake); //";\n'
                'DEVICE_ATTR_RO(real); /* comment */\n')
        for newline in ('\n','\r\n'):
            with self.subTest(newline=newline):
                data = self.parse(text.replace('\n',newline))
                self.assertEqual([o['name'] for o in data['objects'] if o.get('macro')], ['dev_attr_real'])
                self.assertFalse(data['roots'])
                self.assertEqual(data['objects'][-1]['line'],6)

    def test_real_argument_strings_and_preprocessor_boundaries(self):
        data=self.parse('#define WRAP() DEVICE_ATTR_RO(in_define);\n'
            '#if CONFIG_TEST\nDEVICE_ATTR(real, 0444, show, store);\n#endif\n'
            'static struct miscdevice dev = { .name = "value; /* literal */" };\n')
        self.assertFalse(any(o['name']=='dev_attr_in_define' for o in data['objects']))
        obj=next(o for o in data['objects'] if o['name']=='dev_attr_real')
        self.assertEqual(obj['line'],3)
        self.assertEqual([f['value'] for f in obj['fields']],['show','store'])
        self.assertEqual(next(o for o in data['objects'] if o['name']=='dev')['fields'][0]['value'],'"value; /* literal */"')

    def test_comment_syscall_is_not_a_function_or_root(self):
        data=self.parse('/* SYSCALL_DEFINE0(fake) { return 0; } */\n'
            '#define WRAP() SYSCALL_DEFINE0(in_define) { return 0; }\n'
            'SYSCALL_DEFINE0(real) { return 0; }\n')
        self.assertFalse(any(f['name'] in ('sys_fake','sys_in_define') for f in data['functions']))
        self.assertTrue(any(f['name']=='sys_real' for f in data['functions']))

    def test_comment_root_does_not_strengthen_registration(self):
        rows=self.analyze(self.root(),'static long handler(void) { return 1; }\n'
            'static const struct file_operations ops = { .unlocked_ioctl = handler };\n'
            'static struct miscdevice dev = { .name = "demo", .fops = &ops };\n'
            'static int init(void) { return misc_register(&dev); }\n/* module_init(init); */\n')
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['registration_state'],'UNKNOWN')

    def test_literal_starting_parse_errors_remain_visible(self):
        from tree_sitter import Language, Parser
        import tree_sitter_c
        from gki_surface.source import nodes
        data=b'#define IDS \\\n {"ONE",}, /* label */ \\\n {"TWO",}, /* label */ \\\n {"THREE",}\n'
        tree=Parser(Language(tree_sitter_c.language())).parse(data)
        expected=[(n.start_point.row+1,data[n.start_byte:n.end_byte].decode()[:160])
                  for n in nodes(tree.root_node) if n.type=='ERROR']
        self.assertTrue(expected, 'The fixture must exercise unresolved TS syntax')
        actual=parse_file('driver.c',data)['diagnostics']
        self.assertCountEqual([(d['line'],d['excerpt']) for d in actual if d['reason']=='C_SYNTAX_UNRESOLVED'],expected)

    def test_keyword_prefix_identifiers_are_whole_tokens(self):
        for name in ('IS_ENABLED_FUTURE','IS_REACHABLE_EXTRA','IS_BUILTIN_MORE','IS_MODULE_TEST','defined_flag'):
            for complete in (True,False):
                for value in (0,1,None):
                    with self.subTest(name=name,complete=complete,value=value):
                        config=Config({},complete,{} if value is None else {name:value})
                        self.assertIs(config.evaluate(name),None if value is None else bool(value))

    def test_normal_keyword_and_config_controls(self):
        cfg=Config({'CONFIG_Y':'y','CONFIG_M':'m','CONFIG_N':'n'},True,{'ZERO':0})
        for expression,module,expected in [('defined(ZERO)',False,True),('IS_ENABLED(CONFIG_M)',False,True),
            ('IS_REACHABLE(CONFIG_M)',False,False),('IS_REACHABLE(CONFIG_M)',True,True),
            ('IS_MODULE(CONFIG_M)',False,True),('IS_BUILTIN(CONFIG_Y)',False,True),('CONFIG_MISSING',False,False)]:
            self.assertIs(cfg.evaluate(expression,module),expected)
        self.assertIsNone(Config({},False).evaluate('CONFIG_MISSING'))

    def test_signed_arithmetic_exact_without_float(self):
        for expression,expected in SIGNED.items():
            with self.subTest(expression=expression):self.assertIs(Config({}).evaluate(expression),expected)

    def test_unsupported_integer_meaning_remains_unknown(self):
        for expression in UNSUPPORTED:
            with self.subTest(expression=expression):self.assertIsNone(Config({}).evaluate(expression))

    def test_unknown_integer_logic_is_conservative(self):
        for expression,expected in [('0 && (~0U > 0)',False),('1 || (-1 < 1U)',True),
            ('1 && (-1 < 1U)',None),('0 || (~0U > 0)',None),('(UNKNOWN & 0) == 0',None),
            ('CONFIG_BIG > 0',None),('MACRO_BIG > 0',None)]:
            with self.subTest(expression=expression):
                self.assertIs(Config({'CONFIG_BIG':str(1<<64)},True,{'MACRO_BIG':1<<64}).evaluate(expression),expected)

    def test_numeric_and_identifier_guards_reach_candidates(self):
        root=self.root()
        expressions=['(-3 % 2) == -1','(9007199254740993 / 1) == 9007199254740993',
                     '~0U > 0','(-1 < 1U)','IS_ENABLED_FUTURE']
        source='long handler(void) { return 1; }\n'
        for n,expression in enumerate(expressions):
            source+=f'#if {expression}\nstatic struct file_operations ops{n} = {{ .unlocked_ioctl = handler }};\n#endif\n'
        rows=self.analyze(root,source)
        self.assertEqual(len(rows),len(expressions))
        self.assertEqual(len({r['id'] for r in rows}),len(rows))
        for r in rows:
            self.assertEqual(r['build']['state'],'SELECTED')
            self.assertEqual(r['binding_state'],'SOURCE_CANDIDATE')
            if r['object'] in ('ops2','ops3','ops4'):self.assertIn('GUARD_UNRESOLVED',r['reasons'])
            else:self.assertNotIn('GUARD_UNRESOLVED',r['reasons'])

    def test_syscall_guard_consumers_keep_unknown_and_signed_truth(self):
        root=self.root();native=root/'include/uapi/asm-generic/unistd.h';native.parent.mkdir(parents=True)
        native.write_text('#if (-3 % 2) == -1\n__SYSCALL(1, sys_one)\n#endif\n'
                          '#if (-1 < 1U)\n__SYSCALL(2, sys_two)\n#endif\n'
                          '#if IS_ENABLED_FUTURE\n__SYSCALL(3, sys_three)\n#endif\n')
        rows=[r for r in syscall_inventory(root,Config({}),{}) if r['abi']=='native']
        self.assertEqual(len(rows),3)
        self.assertTrue(all(r['state']=='IMPLEMENTATION_UNVERIFIED' for r in rows))
        self.assertNotIn('unresolved',rows[0]['reason'])
        self.assertTrue(all('unresolved' in r['reason'] for r in rows[1:]))

    def test_kbuild_missing_config_and_module_controls(self):
        root=self.root();(root/'Makefile').write_text('obj-$(CONFIG_DEMO) += driver.o\n')
        for value,expected,module in [('y','SELECTED',False),('m','SELECTED',True),('n','EXCLUDED',False),(None,'UNKNOWN',None)]:
            with self.subTest(value=value):
                row=Kbuild(root).explain('driver.c',Config({} if value is None else {'CONFIG_DEMO':value},False))
                self.assertEqual(row['state'],expected)
                if value!='n':self.assertIs(row['module'],module)

    @unittest.skipUnless(os.environ.get('GKI_COMMON_ROOT'),'GKI_COMMON_ROOT not provided')
    def test_real_scsi_keeps_actual_declaration_without_phantom(self):
        path='drivers/scsi/scsi_sysfs.c';root=Path(os.environ['GKI_COMMON_ROOT'])
        data=parse_file(path,(root/path).read_bytes())
        self.assertTrue(any(o['name']=='dev_attr_hstate' for o in data['objects']))
        self.assertFalse(any('clashes with dev_attr_state' in o['name'] for o in data['objects']))

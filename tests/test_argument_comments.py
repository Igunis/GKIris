"""Argument comments must not become names, delimiters, or silent omissions."""
import tempfile
import unittest
from pathlib import Path
from gki_surface.source import parse_file,index_tree
from gki_surface.build import import_build
from gki_surface.analysis import Analyzer

VARIANTS=['real','/* label */ real','real /* comment, detail */',
          'real /* note; detail */','\n real /* label */\n']

class ArgumentComments(unittest.TestCase):
    def test_numeric_name_token_follows_token_pasting_contract(self):
        parsed=parse_file('qla.c',b'DEVICE_ATTR(84xx_fw_version,0444,real_show,NULL);\nCONFIGFS_ATTR(pre_,84xx);\nDEVICE_ATTR_RO(84xx);\n')
        self.assertEqual([o['name'] for o in parsed['objects']],['dev_attr_84xx_fw_version','pre_attr_84xx'])
        self.assertEqual([f['value'] for f in parsed['objects'][0]['fields']],['real_show','NULL'])
        self.assertEqual([f['value'] for f in parsed['objects'][1]['fields']],['pre_84xx_show','pre_84xx_store'])
        self.assertEqual([(d['macro'],d['line']) for d in parsed['diagnostics'] if d['reason']=='UNMODELED_INTERFACE_MACRO'],[('DEVICE_ATTR_RO',3)])

    def check_variant(self,arg):
        expected=parse_file('driver.c',b'DEVICE_ATTR_RO(real);\n')['objects'][0]
        actual=parse_file('driver.c',('DEVICE_ATTR_RO('+arg+');\n').encode())
        self.assertEqual(actual['objects'],[expected])
        self.assertFalse([d for d in actual['diagnostics'] if d['reason']=='UNMODELED_INTERFACE_MACRO'])
    def test_control(self):self.check_variant(VARIANTS[0])
    def test_leading_comment(self):self.check_variant(VARIANTS[1])
    def test_comma_comment(self):self.check_variant(VARIANTS[2])
    def test_semicolon_comment(self):self.check_variant(VARIANTS[3])
    def test_multiline_comment(self):self.check_variant(VARIANTS[4])

    def test_consumer_registration_and_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'Makefile').write_text('obj-y += driver.o\n');(root/'.config').write_text('CONFIG_MODULES=y\n')
            ids=[]
            for arg in VARIANTS:
                with self.subTest(arg=arg):
                    (root/'driver.c').write_text('static long real_show(void) { return 1; }\nDEVICE_ATTR_RO('+arg+');\nstatic int init(void) { return device_create_file(&dev, &dev_attr_real); }\nmodule_init(init);\n')
                    idx=index_tree(root);build=import_build(root,root/'.config',None,[],'arm64',capture_git=False)
                    rows=Analyzer(idx,build).run()['interfaces']
                    self.assertEqual(len(rows),1)
                    self.assertEqual(rows[0]['handler'],'real_show')
                    self.assertEqual(rows[0]['binding_state'],'SOURCE_CANDIDATE')
                    self.assertEqual(rows[0]['registration_state'],'CONDITIONAL')
                    ids.append(rows[0]['id'])
            self.assertEqual(len(set(ids)),1)

    def test_supported_families_and_empty_configfs_prefix(self):
        for normal,variant in [
            ('DEVICE_ATTR_WO(real);','DEVICE_ATTR_WO(/*x*/real);'),
            ('DEVICE_ATTR_RW(real);','DEVICE_ATTR_RW(real/*,;)*/);'),
            ('DEVICE_ATTR(real,0444,show,NULL);','DEVICE_ATTR(/*x*/real,0444,/*,;)*/show,NULL/*x*/);'),
            ('DRIVER_ATTR(real,0444,show,NULL);','DRIVER_ATTR(real,0444,show/*x*/,NULL);'),
            ('BUS_ATTR(real,0444,show,NULL);','BUS_ATTR(real,0444,/*x*/show,NULL);'),
            ('CLASS_ATTR(real,0444,show,NULL);','CLASS_ATTR(real/*x*/,0444,show,NULL);'),
            ('CONFIGFS_ATTR(,real);','CONFIGFS_ATTR(/*empty*/,real/*x*/);'),
            ('CONFIGFS_ATTR(pre_,real);','CONFIGFS_ATTR(pre_/*x*/,/*x*/real);'),
            ('DEFINE_SHOW_ATTRIBUTE(real);','DEFINE_SHOW_ATTRIBUTE(/*x*/real);'),
            ('DEFINE_PROC_SHOW_ATTRIBUTE(real);','DEFINE_PROC_SHOW_ATTRIBUTE(real/*,;()*/);')]:
            with self.subTest(normal=normal):
                self.assertEqual(parse_file('d.c',normal.encode())['objects'],parse_file('d.c',variant.encode())['objects'])

    def test_nested_and_literal_delimiters_keep_values(self):
        data=b'DEVICE_ATTR(real, 0444, pick(a, b), "/*not comment*/,;)");\nDEVICE_ATTR(other, 0444, NULL, wrap(\',\'));\n'
        rows=parse_file('d.c',data)['objects']
        self.assertEqual([o['name'] for o in rows],['dev_attr_real','dev_attr_other'])
        self.assertEqual([f['value'] for f in rows[0]['fields']],['pick(a, b)','"/*not comment*/,;)"'])
        self.assertEqual([f['value'] for f in rows[1]['fields']],['NULL',"wrap(',')"])

    def test_utf8_crlf_splices_and_physical_locations(self):
        for nl in ('\n','\r\n'):
            text='/* 한글 */'+nl+'DEVICE_ATTR_RO(re\\'+nl+'al /* ,;) */);'+nl
            rows=parse_file('d.c',text.encode())['objects']
            self.assertEqual([(o['name'],o['line']) for o in rows],[('dev_attr_real',2)])
            self.assertEqual(rows[0]['fields'][0]['value'],'real_show')
        a=parse_file('d.c',b'DEVICE_ATTR_RO(real);')['objects'][0]
        b=parse_file('d.c',b'\nDEVICE_ATTR_RO(real);')['objects'][0]
        self.assertNotEqual(a['id'],b['id'])

    def test_success_does_not_hide_other_unmodeled_calls(self):
        for macro in ('DEVICE_ATTR_RO','DEFINE_SHOW_ATTRIBUTE','CONFIGFS_ATTR'):
            good='real' if macro!='CONFIGFS_ATTR' else ',real'
            bad='WRAP(real)' if macro!='CONFIGFS_ATTR' else ',WRAP(real)'
            data=(macro+'('+good+'); '+macro+'('+bad+');\n'+macro+'(real extra);\n').encode()
            parsed=parse_file('d.c',data)
            expected=2 if macro=='DEFINE_SHOW_ATTRIBUTE' else 1
            self.assertEqual(len(parsed['objects']),expected)
            self.assertEqual([(d['macro'],d['line']) for d in parsed['diagnostics'] if d['reason']=='UNMODELED_INTERFACE_MACRO'],[(macro,1),(macro,2)])
        self.assertEqual(parse_file('d.c',b'DEVICE_ATTR_RO(re/**/al);')['objects'],[])

    def test_malformed_and_unsupported_keep_distinct_diagnostics(self):
        parsed=parse_file('d.c',b'DEVICE_ATTR_RO(real);\nDEVICE_ATTR_RO(real, extra);\nDEVICE_ATTR_RO(\n')
        self.assertEqual([o['name'] for o in parsed['objects']],['dev_attr_real'])
        self.assertEqual([d['line'] for d in parsed['diagnostics'] if d['reason']=='UNMODELED_INTERFACE_MACRO'],[2,3])
        self.assertTrue(any(d['reason']=='C_SYNTAX_UNRESOLVED' for d in parsed['diagnostics']))

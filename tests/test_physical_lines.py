"""C physical rows are LF/CRLF, not Python's Unicode line boundaries."""
import os
import hashlib
import tempfile
import unittest
from pathlib import Path
from gki_surface.config import Config, preprocessor_guards
from gki_surface.source import parse_file, index_tree
from gki_surface.syscalls import _logical_lines
from gki_surface.analysis import Analyzer
from gki_surface.build import import_build

SEPARATORS = (' ', '\f', '\v', '\x1c', '\x1d', '\x1e', '\x85', '\u2028', '\u2029')

def branches(separator=' ', newline='\n', final=True):
    return newline.join(['/* 한글 '+separator+' */', '#if 0',
        'static struct file_operations off_ops = { .read = off_read };', '#else',
        'static struct file_operations on_ops = { .read = on_read };', '#endif']) + (newline if final else '')

class PhysicalLines(unittest.TestCase):
    def test_macro_control_and_formfeed_same_id(self):
        control=parse_file('driver.c',b' \n#define X 1\nDEVICE_ATTR_RO(real);\n')['objects']
        self.assertEqual([(r['name'],r['line'],r['fields'][0]['value']) for r in control],[('dev_attr_real',3,'real_show')])
        self.assertEqual(parse_file('driver.c',b'\f\n#define X 1\nDEVICE_ATTR_RO(real);\n')['objects'],control)

    def test_two_branches_unicode_whitespace_rows_and_ids(self):
        control=parse_file('driver.c',branches().encode())['objects']
        for separator in SEPARATORS:
            for newline in ('\n','\r\n'):
                for final in (True,False):
                    with self.subTest(separator=repr(separator),newline=repr(newline),final=final):
                        data=branches(separator,newline,final).encode()
                        rows=parse_file('driver.c',data)['objects']
                        self.assertEqual([(o['name'],o['line']) for o in rows],[('off_ops',3),('on_ops',5)])
                        self.assertEqual([Config({}).evaluate(o['guard']) for o in rows],[False,True])
                        self.assertEqual([Config({}).evaluate(o['fields'][0]['guard']) for o in rows],[False,True])
                        self.assertEqual([o['id'] for o in rows],[o['id'] for o in control])

    def test_single_inactive_branch(self):
        for separator in SEPARATORS:
            with self.subTest(separator=repr(separator)):
                data=('/* '+separator+' */\n#if 0\nDEVICE_ATTR_RO(off);\n#endif\n').encode()
                rows=parse_file('d.c',data)['objects']
                self.assertEqual(len(rows),1)
                self.assertIs(Config({}).evaluate(rows[0]['guard']),False)

    def test_splices_comments_nested_elif_include_guard(self):
        text='#ifndef HEADER_H\n#define HEADER_H\n/* \f\n #if 0 */\n#if 0 || \\\n 1\n#if 0\nDEVICE_ATTR_RO(off);\n#elif 1 /* \u2028 */\nDEVICE_ATTR_RO(on);\n#else\nDEVICE_ATTR_RO(other);\n#endif\n#endif\n#endif\n'
        for newline in ('\n','\r\n'):
            with self.subTest(newline=repr(newline)):
                data=text.replace('\n',newline).encode()
                guards=preprocessor_guards(data.decode())
                self.assertEqual(len(guards),data.count(b'\n'))
                rows=parse_file('d.c',data)['objects']
                self.assertEqual([(o['name'],o['line']) for o in rows],[('dev_attr_off',8),('dev_attr_on',10),('dev_attr_other',12)])
                self.assertEqual([Config({}).evaluate(o['guard']) for o in rows],[False,True,False])

    def test_empty_and_final_newline_contract(self):
        for text,count in [('',0),('\n',1),('int a;',1),('int a;\n',1),('/* \f */',1),('\\\n',1)]:
            with self.subTest(text=repr(text)):
                self.assertEqual(len(preprocessor_guards(text)),count)
                self.assertEqual(parse_file('d.c',text.encode())['objects'],[])

    def test_same_row_and_moved_row_identity(self):
        a=parse_file('d.c',b'/* \f */\nDEVICE_ATTR_RO(real);')['objects'][0]
        b=parse_file('d.c',b'/*    */\nDEVICE_ATTR_RO(real);')['objects'][0]
        c=parse_file('d.c',b'\n/* \f */\nDEVICE_ATTR_RO(real);')['objects'][0]
        self.assertEqual(a,b)
        self.assertNotEqual(a['id'],c['id'])
        self.assertEqual((a['line'],c['line']),(2,3))

    def test_fallback_macro_and_parser_diagnostic_rows(self):
        data=b'/* \f */\n#define X 1\nDEVICE_ATTR_RO(real); DEVICE_ATTR_RO(WRAP(bad));\nDEVICE_ATTR_RO(\n'
        parsed=parse_file('d.c',data)
        self.assertEqual([o['name'] for o in parsed['objects']],['dev_attr_real'])
        self.assertEqual([d['line'] for d in parsed['diagnostics'] if d['reason']=='UNMODELED_INTERFACE_MACRO'],[3,4])
        self.assertTrue(any(d['reason']=='C_SYNTAX_UNRESOLVED' and d['line']==4 for d in parsed['diagnostics']))

    def test_include_fallback_and_syscall_rows(self):
        text='/* \f */\n#if 0\n#include "off.h"\n#else\n#include "on.h"\n#endif\n'
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in ('off.h','on.h'):(root/name).write_bytes(b'')
            (root/'d.c').write_bytes(text.encode())
            rows=index_tree(root)['includes']
            self.assertEqual([(r['target'],Config({}).evaluate(r['guard'])) for r in rows],[('off.h',False),('on.h',True)])
        source='/* \u2028 */\n#if 0\n__SYSCALL(1, sys_off)\n#else\n__SYSCALL(2, \\\n sys_on)\n#endif\n'
        rows=[(n,s) for n,s in _logical_lines(source) if '__SYSCALL' in s]
        self.assertEqual([n for n,_ in rows],[3,5])
        guards=preprocessor_guards(source)
        self.assertEqual([Config({}).evaluate(guards[n-1]) for n,_ in rows],[False,True])

    def test_analyzer_exclusion_and_active_control(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'Makefile').write_text('obj-y += driver.o\n');(root/'.config').write_text('CONFIG_MODULES=y\n')
            results=[]
            for separator in SEPARATORS:
                with self.subTest(separator=repr(separator)):
                    (root/'driver.c').write_bytes(branches(separator).encode())
                    idx=index_tree(root);build=import_build(root,root/'.config',None,[],'arm64',capture_git=False)
                    rows=Analyzer(idx,build).run()['interfaces']
                    self.assertEqual([r['binding_state'] for r in rows],['EXCLUDED_BY_CONFIG','SOURCE_CANDIDATE'])
                    self.assertEqual([r['registration_state'] for r in rows],['INTERFACE_EXCLUDED','UNKNOWN'])
                    # The source hash is expected to change with comment bytes;
                    # the semantic interface rows should remain identical.
                    results.append([{**row, 'source': {key: value for key, value in row['source'].items()
                                                     if key != 'sha256'}} for row in rows])
            self.assertTrue(all(rows==results[0] for rows in results))

    def test_lone_cr_rejected_visibly_without_candidates(self):
        data=b'#if 0\rDEVICE_ATTR_RO(off);\r#endif\r'
        with self.assertRaisesRegex(ValueError,'CR'):preprocessor_guards(data.decode())
        with self.assertRaisesRegex(ValueError,'CR'):parse_file('d.c',data)
        with self.assertRaisesRegex(ValueError,'CR'):_logical_lines(data.decode())
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'d.c').write_bytes(data)
            result=index_tree(root)
            self.assertEqual(result['files'][0]['status'],'PARSE_ERROR')
            self.assertIn('CR',result['files'][0]['error'])
            self.assertEqual(result['objects'],[])
            self.assertEqual(result['includes'],[])

    def test_stray_cr_after_lf_keeps_line_and_source_hash(self):
        data=b'/* first row */\n\r\tDEVICE_ATTR_RO(real);\n'
        rows=parse_file('d.c',data)['objects']
        self.assertEqual([(row['name'],row['line']) for row in rows],[('dev_attr_real',2)])
        self.assertEqual(len(preprocessor_guards(data.decode())),2)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'d.c').write_bytes(data)
            result=index_tree(root)
            self.assertEqual(result['files'][0]['status'],'PARSED')
            self.assertEqual(result['files'][0]['sha256'],hashlib.sha256(data).hexdigest())

    @unittest.skipUnless(os.environ.get('GKI_COMMON_ROOT'),'requires pinned common')
    def test_actual_st_attribute(self):
        data=(Path(os.environ['GKI_COMMON_ROOT'])/'drivers/scsi/st.c').read_bytes()
        import hashlib
        self.assertEqual(hashlib.sha256(data).hexdigest(),'15c28a54c0628b3859194486d1e59e9e744bbda57f2d1d8555f0aa9238998743')
        rows=[o for o in parse_file('drivers/scsi/st.c',data)['objects'] if o['name']=='dev_attr_defined']
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['line'],4607)
        self.assertEqual(rows[0]['fields'][0]['value'],'defined_show')
        self.assertEqual(data.index(b'DEVICE_ATTR_RO(defined)'),123033)

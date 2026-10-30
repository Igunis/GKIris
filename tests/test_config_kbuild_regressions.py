"""S3 review regressions: CPP phase order and unresolved make includes."""
from pathlib import Path
import tempfile
import unittest

from gki_surface.config import Config, preprocessor_guards
from gki_surface.kbuild import Kbuild
from gki_surface.source import index_tree
from test_config_kbuild import build_result, write_files, MODULE_SOURCE


CPP_PREFIX = ('struct file_operations { long (*read)(void *); };\n'
              'static long live(void *p) { return 7; }\n')
CPP_OBJECT = 'static const struct file_operations live_fops = { .read = live };\n'
CPP_CASES = {
    'continued': (CPP_PREFIX+'// continued \\\n#if 0\n'+CPP_OBJECT, True),
    'ordinary': (CPP_PREFIX+'// ordinary\n// #if 0\n'+CPP_OBJECT, True),
    'inactive': (CPP_PREFIX+'// ordinary\n#if 0\n'+CPP_OBJECT+'#endif\n', False),
    'split_comment': (CPP_PREFIX+'/\\\n/ continued \\\n#if 0\n'+CPP_OBJECT, True),
    'block': (CPP_PREFIX+'/* block\n#if 0\n*/\n'+CPP_OBJECT, True),
    'continued_string': (CPP_PREFIX+'const char *s="// \\\n#if 0";\n'+CPP_OBJECT, True),
    'string': (CPP_PREFIX+'const char *s="// #if 0 /* */";\n'+CPP_OBJECT, True),
    'split_directive': (CPP_PREFIX+'#i\\\nf 0\n'+CPP_OBJECT+'#endif\n', False),
}

MAKE_CHANGES = {
    'add': ('obj-n += driver.o\n','obj-y += driver.o\n'),
    'remove': ('obj-y += driver.o\n','obj-y := other.o\n'),
    'mode': ('obj-y += driver.o\n','obj-y :=\nobj-m += driver.o\n'),
}


class ReviewRegressions(unittest.TestCase):
    def test_cpp_physical_guards(self):
        for name,(text,active) in CPP_CASES.items():
            for newline in ('\n','\r\n'):
                with self.subTest(case=name,newline=repr(newline)):
                    source=text.replace('\n',newline)
                    guards=preprocessor_guards(source)
                    self.assertEqual(len(guards),len(source.splitlines()))
                    line=next(i for i,s in enumerate(source.splitlines()) if 'live_fops' in s)
                    self.assertIs(Config({},False).evaluate(guards[line],False),active)

    def test_cpp_consumer_keeps_rows_and_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            write_files(root,{'Makefile':'obj-y += driver.o\n'})
            for name,(text,active) in CPP_CASES.items():
                # Tree-sitter sees unspliced bytes; delimiter/token splices are guard-only checks.
                if name in ('split_comment','split_directive','continued_string'):
                    continue
                ids=[]
                for newline in ('\n','\r\n'):
                    (root/'driver.c').write_bytes(text.replace('\n',newline).encode())
                    _,result=build_result(root,index_tree(root),{})
                    with self.subTest(case=name,newline=repr(newline)):
                        self.assertEqual(len(result['interfaces']),1)
                        item=result['interfaces'][0]
                        ids.append(item['id'])
                        self.assertEqual(item['source']['line'],next(i for i,s in enumerate(text.splitlines(),1) if 'live_fops' in s))
                        self.assertEqual(item['handler'],'live')
                        self.assertEqual(item['build']['state'],'SELECTED')
                        self.assertEqual(item['binding_state'],'SOURCE_CANDIDATE' if active else 'EXCLUDED_BY_CONFIG')
                        self.assertEqual(item['registration_state'],'UNKNOWN' if active else 'INTERFACE_EXCLUDED')
                self.assertEqual(len(set(ids)),1,name)

    def test_include_forms_preserve_uncertainty(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            for directive in ('include','-include','sinclude'):
                for name,(base,extra) in MAKE_CHANGES.items():
                    write_files(root,{'Makefile':base+directive+' extra.mk\n','extra.mk':extra})
                    actual=Kbuild(root).explain('driver.c',Config({},False))
                    with self.subTest(directive=directive,case=name):
                        self.assertEqual((actual['state'],actual['module']),('UNKNOWN',None))
                        self.assertIn('KBUILD_UNRESOLVED_INCLUDE',actual['guard'])
                        self.assertTrue(any(r.get('reason')=='KBUILD_UNRESOLVED_INCLUDE' and r['path']=='Makefile' and r['line']==2 and r['value']=='extra.mk' for r in actual['evidence']))
            for target in ('missing.mk','$(src)/extra.mk','../outside.mk','Makefile'):
                write_files(root,{'Makefile':'obj-y += driver.o\n-include '+target+'\n'})
                with self.subTest(target=target):
                    actual=Kbuild(root).explain('driver.c',Config({},False))
                    self.assertEqual((actual['state'],actual['module']),('UNKNOWN',None))
            write_files(root,{'Makefile':'include extra.mk\nobj-y := driver.o\nobj-m :=\n'})
            actual=Kbuild(root).explain('driver.c',Config({},False))
            self.assertEqual((actual['state'],actual['module']),('UNKNOWN',None))

    def test_include_scope_and_parent_context(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            write_files(root,{'Makefile':'obj-y += affected/ clean/\n',
                'affected/Makefile':'obj-y += driver.o\nifeq ($(FLAG),y)\ninclude extra.mk\nendif\n',
                'clean/Makefile':'obj-y += driver.o\n'})
            kb=Kbuild(root)
            affected=kb.explain('affected/driver.c',Config({},False))
            self.assertEqual((affected['state'],affected['module']),('UNKNOWN',None))
            self.assertTrue(any('KBUILD_UNRESOLVED_CONDITIONAL' in r['guard'] for r in affected['evidence']))
            clean=kb.explain('clean/driver.c',Config({},False))
            self.assertEqual((clean['state'],clean['module']),('SELECTED',False))
            write_files(root,{'Makefile':'obj-n += clean/\ninclude extra.mk\n'})
            parent=Kbuild(root).explain('clean/driver.c',Config({},False))
            self.assertEqual((parent['state'],parent['module']),('UNKNOWN',False))

    def test_include_context_reaches_callbacks(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            write_files(root,{'driver.c':MODULE_SOURCE,'Makefile':'obj-y += driver.o\ninclude extra.mk\n',
                'extra.mk':'obj-y :=\nobj-m += driver.o\n'})
            _,result=build_result(root,index_tree(root),{'CONFIG_FEATURE':'m','CONFIG_MODULES':'y'})
            self.assertEqual(len(result['interfaces']),2)
            for item in result['interfaces']:
                with self.subTest(candidate=item['id'],operation=item['operation']):
                    self.assertEqual(item['build']['state'],'UNKNOWN')
                    self.assertIsNone(item['build']['module'])
                    self.assertEqual(item['binding_state'],'SOURCE_CANDIDATE')
                    self.assertNotEqual(item['registration_state'],'INTERFACE_EXCLUDED')
                    self.assertIn('KBUILD_UNRESOLVED_INCLUDE',item['build']['selection']['guard'])

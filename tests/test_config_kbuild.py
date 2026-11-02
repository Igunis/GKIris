"""Independent config/Kbuild expectations; no final-kernel build claims."""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

from gki_surface.config import Config, preprocessor_guards
from gki_surface.kbuild import Kbuild
from gki_surface.source import index_tree, parse_file
from gki_surface.build import import_build
from gki_surface.analysis import Analyzer


def config_cases():
    # Truth tables follow include/linux/kconfig.h, not Config.evaluate().
    rows=[]
    expressions=['CONFIG_FOO','defined(CONFIG_FOO)','defined(CONFIG_FOO_MODULE)',
                 'IS_BUILTIN(CONFIG_FOO)','IS_MODULE(CONFIG_FOO)','IS_ENABLED(CONFIG_FOO)','IS_REACHABLE(CONFIG_FOO)']
    for value,complete in [('y',False),('m',False),('n',False),(None,True),(None,False)]:
        effective='n' if value is None and complete else value
        ordinary={'y':[True,True,False,True,False,True], 'm':[False,False,True,False,True,True],
                  'n':[False]*6,None:[None]*6}[effective]
        for module in (False,True,None):
            reachable=True if effective=='y' else module if effective=='m' else False if effective=='n' else None
            for expression,expected in zip(expressions,ordinary+[reachable]):
                rows.append(dict(case_id=f'cfg-{value}-{complete}-{module}-{expression}',values={} if value is None else {'CONFIG_FOO':value},
                    complete=complete,module=module,expression=expression,expected=expected,
                    reason='kconfig.h:47-73; absent fragment remains unknown; complete is a fixture-only assumption'))
    for module in (False,True,None):
        for expression in ('MODULE','defined(MODULE)','!defined(MODULE)'):
            rows.append(dict(case_id=f'context-{module}-{expression}',values={},complete=False,module=module,expression=expression,
                expected=(None if module is None else not module) if expression.startswith('!') else module,reason='MODULE definition follows compilation context, not CONFIG_MODULES'))
    for expression,expected in [('CONFIG_ZERO',False),('defined(CONFIG_ZERO)',True),('!CONFIG_ZERO',True),
            ('0 && CONFIG_ABSENT',False),('1 || CONFIG_ABSENT',True),('1 && CONFIG_ABSENT',None),
            ('0 || CONFIG_ABSENT',None),('!CONFIG_ABSENT',None),('CONFIG_ABSENT && 0',False),
            ('CONFIG_ABSENT || 1',True),('IS_ENABLED(CONFIG_FOO) && !CONFIG_ZERO',True),
            ('opaque(CONFIG_FOO)',None),('CONFIG_FOO ? 1 : 0',None),('CONFIG_FOO / 0',None)]:
        rows.append(dict(case_id='edge-'+expression,values={'CONFIG_ZERO':'0','CONFIG_FOO':'y'},complete=False,module=None,
                         expression=expression,expected=expected,reason='CPP value versus definition; three-valued logic; unsupported syntax stays unknown'))
    return rows


BRANCH_SOURCE = '''/* Header description.
#if 0
*/
#ifndef S3_HEADER_H /* include guard */
#define S3_HEADER_H
static long fixed(void *p) { if (hardware_ready) return 1; return 0; }
static const struct file_operations ops = {
    .read = fixed,
#if defined(CONFIG_A) && \\
    !defined(CONFIG_OFF)
    .compat_ioctl = alpha,
#elif IS_ENABLED(CONFIG_B)
#if defined(CONFIG_INNER)
    .compat_ioctl = beta,
#else
    .compat_ioctl = gamma,
#endif
#else
    .compat_ioctl = NULL,
#endif
};
#endif /* S3_HEADER_H */
'''

BRANCH_CASES = [
    ('alpha',{'CONFIG_A':'y','CONFIG_OFF':'n','CONFIG_B':'n','CONFIG_INNER':'n'},['SOURCE_CANDIDATE','EXCLUDED_BY_CONFIG','EXCLUDED_BY_CONFIG','EXCLUDED_BY_CONFIG']),
    ('beta',{'CONFIG_A':'n','CONFIG_B':'m','CONFIG_INNER':'y'},['EXCLUDED_BY_CONFIG','SOURCE_CANDIDATE','EXCLUDED_BY_CONFIG','EXCLUDED_BY_CONFIG']),
    ('gamma',{'CONFIG_A':'n','CONFIG_B':'y','CONFIG_INNER':'n'},['EXCLUDED_BY_CONFIG','EXCLUDED_BY_CONFIG','SOURCE_CANDIDATE','EXCLUDED_BY_CONFIG']),
    ('null',{'CONFIG_A':'n','CONFIG_B':'n'},['EXCLUDED_BY_CONFIG','EXCLUDED_BY_CONFIG','EXCLUDED_BY_CONFIG','NULL']),
    ('unknown',{},['SOURCE_CANDIDATE','SOURCE_CANDIDATE','SOURCE_CANDIDATE','NULL']),
]


def write_files(root, files):
    for name,content in files.items():
        path=root/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(content,encoding='utf-8')


def build_result(root,index,values):
    config=root/'test.config'
    config.write_text(''.join(f'{k}={v}\n' for k,v in sorted(values.items())),encoding='utf-8')
    build=import_build(root,config,None,[],'s3-fixture',config_kind='fragment',capture_git=False)
    return build,Analyzer(index,build).run()


class ConfigMatrixTests(unittest.TestCase):
    def test_independent_truth_table(self):
        for row in config_cases():
            with self.subTest(case_id=row['case_id']):
                self.assertIs(Config(row['values'],row['complete']).evaluate(row['expression'],row['module']),row['expected'])

    def test_guard_comments_and_continuations(self):
        for source in (BRANCH_SOURCE,BRANCH_SOURCE.replace('\n','\r\n')):
            guards=preprocessor_guards(source)
            lines=source.splitlines()
            config=Config({'CONFIG_A':'y','CONFIG_OFF':'n'},False)
            for needle in ('.read = fixed','.compat_ioctl = alpha'):
                line=next(i for i,s in enumerate(lines) if needle in s)
                self.assertIs(config.evaluate(guards[line],False),True)

    def test_only_enclosing_header_guard_is_ignored(self):
        source='int before;\n#ifndef LOCAL_FEATURE\n#define LOCAL_FEATURE\nint optional;\n#endif\n'
        self.assertIsNone(Config({},False).evaluate(preprocessor_guards(source)[3]))

    def test_nested_elif_candidates_and_runtime_if(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            write_files(root,{'driver.c':BRANCH_SOURCE,'Makefile':'obj-y += driver.o\n'})
            index=index_tree(root)
            expected_ids=None
            for case_id,values,bindings in BRANCH_CASES:
                _,result=build_result(root,index,values)
                items=result['interfaces']
                with self.subTest(case_id=case_id):
                    self.assertEqual(len(items),5)
                    ids=sorted(i['id'] for i in items)
                    self.assertEqual(len(set(ids)),5)
                    if expected_ids is None: expected_ids=ids
                    self.assertEqual(ids,expected_ids)
                    variants={i['handler']:i for i in items if i['operation']=='compat_ioctl'}
                    for handler,binding in zip(['alpha','beta','gamma','NULL'],bindings):
                        self.assertEqual(variants[handler]['binding_state'],binding,(case_id,handler))
                    fixed=next(i for i in items if i['handler']=='fixed')
                    self.assertEqual(fixed['binding_state'],'SOURCE_CANDIDATE')
                    self.assertEqual(fixed['build']['state'],'SELECTED')
                    self.assertEqual(fixed['guard'],'1')
                    self.assertEqual(fixed['registration_state'],'UNKNOWN')


def kbuild_cases():
    rows=[]
    def add(case_id,files,values,state,module,source='driver.c',evidence=()):
        rows.append(dict(case_id=case_id,files=files,values={'CONFIG_MODULES':'y',**values},complete=False,
            source=source,state=state,module=module,guard_truth={'SELECTED':True,'EXCLUDED':False,'UNKNOWN':None}[state],
            evidence=list(evidence),reason='makefiles.rst 3.1-3.6; scripts/Makefile.lib:16-63; explicit limited literal assignment model'))
    for suffix,mode in [('y',False),('m',True)]:
        add('direct-'+suffix,{'Makefile':f'obj-{suffix} += driver.o\n'},{},'SELECTED',mode,evidence=[['Makefile',1]])
    for value,state,mode in [('y','SELECTED',False),('m','SELECTED',True),('n','EXCLUDED',None),(None,'UNKNOWN',None)]:
        add('config-'+str(value),{'Makefile':'obj-$(CONFIG_DRIVER) += driver.o\n'},{} if value is None else {'CONFIG_DRIVER':value},state,mode,evidence=[['Makefile',1]])
    parent_files={'Makefile':'obj-$(CONFIG_PARENT) += sub/\n','sub/Makefile':'obj-$(CONFIG_CHILD) += driver.o\n'}
    for p,c,state,mode in [('n','y','EXCLUDED',None),('y','n','EXCLUDED',None),('y','y','SELECTED',False),
            ('y','m','SELECTED',True),('m','m','SELECTED',True),('m','y','EXCLUDED',None),
            (None,'n','EXCLUDED',None),('n',None,'EXCLUDED',None),(None,'m','UNKNOWN',True),('y',None,'UNKNOWN',None)]:
        add(f'parent-{p}-child-{c}',parent_files,{k:v for k,v in [('CONFIG_PARENT',p),('CONFIG_CHILD',c)] if v is not None},state,mode,'sub/driver.c',[['Makefile',1],['sub/Makefile',1]])
    add('two-directory-levels',{'Makefile':'obj-y += one/\n','one/Makefile':'obj-y += two/\n','one/two/Makefile':'obj-m += driver.o\n'},{},'SELECTED',True,'one/two/driver.c')
    add('directory-bypass-alternative',{'Makefile':'obj-n += one/\nobj-y += one/two/\n','one/Makefile':'obj-y += two/\n','one/two/Makefile':'obj-y += driver.o\n'},{},'SELECTED',False,'one/two/driver.c')
    for selector in ('y','objs'):
        for value,mode in [('y',False),('m',True)]:
            add(f'composite-{selector}-{value}',{'Makefile':f'obj-$(CONFIG_DRIVER) += bundle.o\nbundle-{selector} += driver.o\n'}, {'CONFIG_DRIVER':value},'SELECTED',mode,evidence=[['Makefile',1],['Makefile',2]])
    for parent,part,state,mode in [('y','m','EXCLUDED',None),('m','m','SELECTED',True),('y','y','SELECTED',False),('m','n','EXCLUDED',None),('m',None,'UNKNOWN',True)]:
        add(f'composite-conditional-{parent}-{part}',{'Makefile':'obj-$(CONFIG_DRIVER) += bundle.o\nbundle-$(CONFIG_PART) += driver.o\n'},
            {'CONFIG_DRIVER':parent,**({} if part is None else {'CONFIG_PART':part})},state,mode)
    for first,second,state,mode in [('n','y','SELECTED',False),('n','m','SELECTED',True),(None,'m','SELECTED',None),('y','m','SELECTED',False)]:
        add(f'alternative-{first}-{second}',{'Makefile':'obj-$(CONFIG_FIRST) += driver.o\nobj-$(CONFIG_SECOND) += driver.o\n'},
            {'CONFIG_SECOND':second,**({} if first is None else {'CONFIG_FIRST':first})},state,mode)
    add('direct-y-wins-m',{'Makefile':'obj-m += driver.o\nobj-y += driver.o\n'},{},'SELECTED',False)
    add('inactive-composite-does-not-taint',{'Makefile':'obj-$(CONFIG_OFF) += off.o\noff-y += driver.o\nobj-m += on.o\non-y += driver.o\n'}, {'CONFIG_OFF':'n'},'SELECTED',True)
    for op in (':=','='):
        add('reassigned-'+op,{'Makefile':f'obj-y += driver.o\nobj-y {op} replacement.o\n'},{},'EXCLUDED',None)
    add('dynamic-selector-reassignment',{'Makefile':'obj-y += driver.o\nobj-$(CONFIG_REPLACE) := replacement.o\n'}, {'CONFIG_REPLACE':'y'},'EXCLUDED',None)
    add('unknown-reassignment',{'Makefile':'obj-y += driver.o\nifeq ($(OPAQUE),yes)\nobj-y := replacement.o\nendif\n'}, {},'UNKNOWN',False)
    add('append-continuation',{'Makefile':'obj-y := first.o \\\n driver.o\nobj-y += last.o\n'}, {},'SELECTED',False,evidence=[['Makefile',1]])
    add('kbuild-preferred',{'Makefile':'obj-m += driver.o\n','Kbuild':'obj-y += driver.o\n'}, {},'SELECTED',False,evidence=[['Kbuild',1]])
    add('conditional-unknown',{'Makefile':'ifeq ($(OPAQUE),yes)\nobj-y += driver.o\nendif\n'}, {},'UNKNOWN',False)
    add('unknown-function-expansion',{'Makefile':'obj-y += $(wildcard *.o)\n'}, {},'UNKNOWN',False)
    add('unknown-variable-with-known-alternative',{'Makefile':'obj-y += driver.o $(EXTRA)\n'}, {},'SELECTED',False)
    add('unknown-selector',{'Makefile':'obj-$(OPAQUE) += driver.o\n'}, {},'UNKNOWN',None)
    add('cycle',{'Makefile':'a-y += b.o\nb-y += a.o driver.o\n'}, {},'UNKNOWN',None)
    add('unlisted',{'Makefile':'obj-y += other.o\n'}, {},'UNKNOWN',None)
    add('header',{'Makefile':'obj-y += driver.o\n'}, {},'UNKNOWN',None,'driver.h')
    return rows


MODULE_SOURCE='''static long enabled(void *p) { return 1; }
static long reachable(void *p) { return 2; }
static const struct file_operations ops = {
#if IS_ENABLED(CONFIG_FEATURE)
 .unlocked_ioctl = enabled,
#endif
#if IS_REACHABLE(CONFIG_FEATURE)
 .compat_ioctl = reachable,
#endif
};
static struct miscdevice dev = { .fops = &ops };
static int setup(void) { return misc_register(&dev); }
module_init(setup);
'''
MODULE_CASES=[('builtin','y','SELECTED',False,'EXCLUDED_BY_CONFIG',False),
 ('module','m','SELECTED',True,'SOURCE_CANDIDATE',True),
 ('excluded','n','EXCLUDED',None,'SOURCE_CANDIDATE',False),
 ('unknown',None,'UNKNOWN',None,'SOURCE_CANDIDATE',False)]


EXTRA_KBUILD_CASES = [
 ('compact',{'Makefile':'obj-y:=driver.o\nobj-$(CONFIG_EXTRA)+=other.o\n'},'driver.c',{},'SELECTED',False),
 ('aux-off',{'Makefile':'extra-y += $(head-y)\nobj-$(CONFIG_DRIVER) += driver.o\n'},'driver.c',{'CONFIG_DRIVER':'n'},'EXCLUDED',None),
 ('aux-on',{'Makefile':'extra-y += $(head-y)\nobj-$(CONFIG_DRIVER) += driver.o\n'},'driver.c',{'CONFIG_DRIVER':'y'},'SELECTED',False),
 ('nested-module',{'Makefile':'obj-m += one/\n','one/Makefile':'obj-y += two/\n','one/two/Makefile':'obj-m += driver.o\n'},'one/two/driver.c',{},'SELECTED',True),
 ('nested-orphan',{'Makefile':'obj-m += one/\n','one/Makefile':'obj-y += two/\n','one/two/Makefile':'obj-y += driver.o\n'},'one/two/driver.c',{},'EXCLUDED',None),
]


class KbuildMatrixTests(unittest.TestCase):
    def test_real_path_regressions(self):
        for case_id,files,source,values,state,module in EXTRA_KBUILD_CASES:
            with self.subTest(case_id=case_id),tempfile.TemporaryDirectory() as directory:
                root=Path(directory)
                write_files(root,files)
                result=Kbuild(root).explain(source,Config({'CONFIG_MODULES':'y',**values},False))
                self.assertEqual((result['state'],result['module']),(state,module))

    def test_compiler_flags_do_not_create_object_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            write_files(root,{'Makefile':'subdir-ccflags-y += -DDISABLE_TRACE\nobj-$(CONFIG_DRIVER) += driver.o\n'})
            kb=Kbuild(root)
            for value,state,module in [('n','EXCLUDED',None),('y','SELECTED',False)]:
                result=kb.explain('driver.c',Config({'CONFIG_DRIVER':value},False))
                self.assertEqual((result['state'],result['module']),(state,module))

    def test_literal_path_matrix(self):
        for row in kbuild_cases():
            with self.subTest(case_id=row['case_id']),tempfile.TemporaryDirectory() as directory:
                root=Path(directory)
                write_files(root,row['files'])
                config=Config(row['values'],row['complete'])
                actual=Kbuild(root).explain(row['source'],config)
                for key in ('state','module'):
                    self.assertEqual(actual[key],row[key],(row['case_id'],key,actual))
                self.assertIs(config.evaluate(actual['guard'],actual['module']),row['guard_truth'])
                for path,line in row['evidence']:
                    self.assertTrue(any(r['path']==path and r['line']==line for r in actual['evidence']),actual)

    def test_reused_kbuild_does_not_cache_config(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            write_files(root,{'Makefile':'obj-$(CONFIG_DRIVER) += driver.o\n'})
            kb=Kbuild(root)
            for value,state,module in [('m','SELECTED',True),('n','EXCLUDED',None),('y','SELECTED',False),(None,'UNKNOWN',None),('m','SELECTED',True)]:
                result=kb.explain('driver.c',Config({} if value is None else {'CONFIG_DRIVER':value},False))
                self.assertEqual((result['state'],result['module']),(state,module))

    def test_context_reaches_callbacks_and_registration(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            write_files(root,{'Makefile':'obj-$(CONFIG_DEMO) += driver.o\nobj-y += control.o\n',
                'driver.c':MODULE_SOURCE,'control.c':'static long control(void *p) { return 4; }\nstatic struct file_operations stable = {.read=control};\n'})
            index=index_tree(root)
            ids=None;stable=None
            for case_id,value,state,module,binding,load in MODULE_CASES:
                values={'CONFIG_MODULES':'y','CONFIG_FEATURE':'m',**({} if value is None else {'CONFIG_DEMO':value})}
                _,result=build_result(root,index,values)
                with self.subTest(case_id=case_id):
                    current={i['id'] for i in result['interfaces']}
                    if ids is None: ids=current
                    self.assertEqual(current,ids)
                    self.assertEqual(len(current),3)
                    control=next(i for i in result['interfaces'] if i['object']=='stable')
                    if stable is None: stable=control
                    self.assertEqual(control,stable)
                    item=next(i for i in result['interfaces'] if i['handler']=='reachable')
                    self.assertEqual((item['build']['state'],item['build']['module']),(state,module))
                    self.assertEqual(item['binding_state'],binding)
                    self.assertEqual('MODULE_LOAD' in item['runtime_conditions'],load)
                    self.assertEqual('GUARD_UNRESOLVED' in item['reasons'],module is None)
                    if state=='EXCLUDED' or binding=='EXCLUDED_BY_CONFIG':
                        self.assertEqual(item['registration_state'],'INTERFACE_EXCLUDED')


if __name__=='__main__':
    unittest.main()

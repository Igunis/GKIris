"""Lossless temporary AST storage, including failure and child cleanup paths."""
import copy
import gzip
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gki_surface.ast_recovery import recover_run
from gki_surface.build import extract_ast, import_build


# Isolate the watchdog and subreaper from the test suite. A broken join must
# fail within a fixed deadline, and even the unfixed producer must be cleaned up.
INHERITED_STDOUT_RUNNER = r'''
import ctypes, json, os, signal, subprocess, sys, time
from pathlib import Path
from unittest.mock import patch
from gki_surface.ast_recovery import recover_run
from gki_surface.ast_run import AstRunRecord
from gki_surface.build import _AstCompressor, extract_ast

if ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0):
    raise OSError(ctypes.get_errno(), 'PR_SET_CHILD_SUBREAPER')
build, root, mode, compressed = json.loads(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4] == 'True'
children, workers = [], []
real_popen, real_emit = subprocess.Popen, AstRunRecord.emit

def launch(*args, **kwargs):
    child = real_popen(*args, **kwargs)
    children.append(child)
    deadline = time.monotonic() + 3
    while not (root / 'ready').exists():
        if time.monotonic() > deadline:
            raise RuntimeError('compiler did not start its descendant')
        time.sleep(.005)
    return child

def worker(*args):
    item = _AstCompressor(*args)
    workers.append(item)
    return item

def emit(run, event, **fields):
    phase = fields.get('phase')
    if event == 'COMMAND':
        if mode == 'interrupt' and phase == 'RUNNING':
            raise KeyboardInterrupt()
        if ((mode == 'record-running' and phase == 'RUNNING') or
            (mode in ('record-exited', 'record-timeout') and phase == 'PROCESS_EXITED')):
            with patch('gki_surface.ast_run.write_bytes', side_effect=OSError('injected record failure')):
                return real_emit(run, event, **fields)
    return real_emit(run, event, **fields)

try:
    started = time.monotonic()
    manifest, error = None, None
    with patch('gki_surface.build.subprocess.Popen', side_effect=launch), \
         patch('gki_surface.build._AstCompressor', side_effect=worker), \
         patch.object(AstRunRecord, 'emit', emit):
        try:
            manifest = extract_ast(build, root / 'ast', compiler=str(root / 'forking-clang'),
                                   timeout=1, compress_ast=compressed)
        except (KeyboardInterrupt, OSError) as caught:
            error = type(caught).__name__
    elapsed = time.monotonic() - started
    descendant = int((root / 'ready').read_text())
    stat = Path(f'/proc/{descendant}/stat')
    deadline = time.monotonic() + 1
    while True:
        try:
            active = stat.exists() and stat.read_text().rsplit(')', 1)[1].split()[0] not in ('Z', 'X')
        except FileNotFoundError:
            active = False
        if not active or time.monotonic() >= deadline:
            break
        time.sleep(.005)
    commands = []
    recovery = recover_run(root / 'ast', on_command=commands.append)
    print(json.dumps(dict(elapsed=elapsed, error=error, manifest=manifest,
        recovery=recovery, commands=commands, returncode=children[0].returncode,
        descendant_active=active, workers_alive=[w.is_alive() for w in workers],
        pipes_closed=[w.source.closed for w in workers],
        targets_closed=[w.target.closed for w in workers])), flush=True)
finally:
    for child in children:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        child.wait(timeout=3)
    for item in workers:
        item.join(timeout=3)
        if item.is_alive():
            raise RuntimeError('compression worker survived test cleanup')
    deadline = time.monotonic() + 3
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            break
        if not pid:
            if time.monotonic() > deadline:
                raise RuntimeError('descendant survived test cleanup')
            time.sleep(.005)
'''


@unittest.skipUnless(os.environ.get('GKI_TEST_CLANG'), 'Set GKI_TEST_CLANG')
class AstCompressionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / 'unit.c'
        self.source.write_text('struct file_operations { long (*unlocked_ioctl)(void); };\n'
                               'long handler(void) { return 1; }\n'
                               'struct file_operations ops = { .unlocked_ioctl = handler };\n')
        config = self.root / 'config'
        config.write_text('CONFIG_DEMO=y\n')
        database = self.root / 'db.json'
        database.write_text(json.dumps([dict(directory=str(self.root), file='unit.c',
            arguments=[os.environ['GKI_TEST_CLANG'], '-c', 'unit.c'])]))
        self.build = import_build(self.root, config, database, [], 'fixture', capture_git=False)

    def test_compressed_and_plain_results_and_recovery_are_equivalent(self):
        manifests = []
        for compressed in (False, True):
            out = self.root / str(compressed)
            manifest = extract_ast(self.build, out, compress_ast=compressed)
            recovery = recover_run(out)
            self.assertEqual(recovery['state'], 'FINISHED')
            self.assertEqual(recovery['counts'], {'OK': 1})
            self.assertEqual(recovery['manifest_state'], 'COMMITTED')
            self.assertEqual(recovery['tail_bytes'], 0)
            self.assertFalse(list(out.glob('*.ast.json*')))
            normalized = copy.deepcopy(manifest)
            for entry in normalized['entries']:
                entry['stderr'] = Path(entry['stderr']).read_bytes()
            manifests.append(normalized)
        self.assertEqual(manifests[0], manifests[1])
        self.assertTrue(manifests[0]['facts'])
        self.assertTrue(manifests[0]['functions'])

    def test_compiler_error_retains_diagnostic_and_readable_compressed_output(self):
        self.source.write_text('int broken = ;\n')
        out = self.root / 'failed'
        manifest = extract_ast(self.build, out, compress_ast=True)
        self.assertEqual(manifest['entries'][0]['status'], 'COMPILER_ERROR')
        self.assertNotEqual(manifest['entries'][0]['returncode'], 0)
        self.assertIn('error:', Path(manifest['entries'][0]['stderr']).read_text())
        with gzip.open(next(out.glob('*.ast.json.gz')), 'rb') as stream:
            self.assertTrue(stream.read().startswith(b'{'))
        self.assertEqual(recover_run(out)['counts'], {'COMPILER_ERROR': 1})

    def test_storage_failure_is_ast_error_with_actual_exit_observation(self):
        out = self.root / 'storage-failure'
        with patch('gki_surface.build.gzip.GzipFile', side_effect=OSError('disk full')):
            manifest = extract_ast(self.build, out, compress_ast=True)
        entry = manifest['entries'][0]
        self.assertEqual(entry['status'], 'AST_ERROR')
        self.assertIn('AST compression failed: disk full', entry['error'])
        commands = []
        result = recover_run(out, on_command=commands.append)
        self.assertEqual(result['state'], 'FINISHED')
        self.assertEqual(result['counts'], {'AST_ERROR': 1})
        self.assertEqual(commands[0]['process_returncode'], entry['returncode'])

    def test_timeout_closes_compression_stream_and_preserves_observed_kill(self):
        compiler = self.root / 'slow-clang'
        compiler.write_text(f'#!{sys.executable}\nimport sys,time\nsys.stdout.write("{{");sys.stdout.flush()\ntime.sleep(30)\n')
        compiler.chmod(0o755)
        out = self.root / 'timeout'
        extract_ast(self.build, out, compiler=str(compiler), timeout=1, compress_ast=True)
        commands = []
        result = recover_run(out, on_command=commands.append)
        self.assertEqual(result['state'], 'FINISHED')
        self.assertEqual(result['counts'], {'AST_ERROR': 1})
        self.assertTrue(commands[0]['timed_out'])
        self.assertEqual(commands[0]['process_returncode'], -9)
        with gzip.open(next(out.glob('*.ast.json.gz')), 'rb') as stream:
            self.assertEqual(stream.read(), b'{')

    def test_interrupt_reaps_child_and_leaves_recoverable_incomplete_scope(self):
        out = self.root / 'interrupt'
        real_popen = subprocess.Popen
        children = []
        def launch(*args, **kwargs):
            child = real_popen(*args, **kwargs)
            children.append(child)
            return child
        with patch('gki_surface.build.subprocess.Popen', side_effect=launch), \
                patch('gki_surface.ast_run.AstRunRecord.running', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                extract_ast(self.build, out, compress_ast=True)
        self.assertTrue(children)
        self.assertTrue(all(child.poll() is not None for child in children))
        result = recover_run(out)
        self.assertEqual(result['state'], 'INTERRUPTED')
        self.assertEqual(result['completed_count'], 0)

    def inherited_stdout_case(self, mode, compressed=True):
        root = self.root / f'{mode}-{compressed}'
        root.mkdir()
        compiler = root / 'forking-clang'
        compiler.write_text(f'#!{sys.executable}\n'
            'import os,sys,time\nfrom pathlib import Path\n'
            'child = os.fork()\n'
            'if child == 0:\n    time.sleep(4)\n    os._exit(0)\n'
            f'Path({str(root / "compiler-pid")!r}).write_text(str(os.getpid()))\n'
            'sys.stdout.write(\'{"inner":[]}\'); sys.stdout.flush()\n'
            f'Path({str(root / "ready")!r}).write_text(str(child))\n'
            + ('sys.exit(7)\n' if mode == 'compiler-error' else
               'sys.exit(0)\n' if mode in ('success', 'record-exited') else 'time.sleep(30)\n'))
        compiler.chmod(0o755)
        sentinel = subprocess.Popen([sys.executable, '-B', '-c', 'import time; time.sleep(30)'],
                                    start_new_session=True)
        runner = None
        try:
            runner = subprocess.Popen([sys.executable, '-B', '-c', INHERITED_STDOUT_RUNNER,
                json.dumps(self.build), str(root), mode, str(compressed)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
            stdout, stderr = runner.communicate(timeout=10)
            self.assertEqual(runner.returncode, 0, stderr)
            self.assertIsNone(sentinel.poll(), 'cleanup killed an unrelated process')
            result = json.loads(stdout)
            print(f'inherited stdout: {mode}, compressed={compressed}, {result["elapsed"]:.3f}s', flush=True)
            self.assertLess(result['elapsed'], 2.5, 'waited for inherited stdout instead of cleaning up')
            self.assertIsNotNone(result['returncode'])
            if compressed:
                self.assertEqual(result['workers_alive'], [False])
                self.assertEqual(result['pipes_closed'], [True])
                self.assertEqual(result['targets_closed'], [True])
                self.assertFalse(result['descendant_active'])
            return result
        finally:
            # Also covers a watchdog expiry or a failure before the runner's finally.
            pid_file = root / 'compiler-pid'
            if pid_file.exists():
                try:
                    os.killpg(int(pid_file.read_text()), signal.SIGKILL)
                except ProcessLookupError:
                    pass
            for child in (runner, sentinel):
                if child is not None:
                    if child.poll() is None:
                        child.kill()
                    child.communicate(timeout=5)

    def test_inherited_stdout_timeout_matches_plain_and_finishes_cleanup(self):
        for compressed in (False, True):
            with self.subTest(compressed=compressed):
                result = self.inherited_stdout_case('timeout', compressed)
                self.assertEqual(result['manifest']['entries'][0]['status'], 'AST_ERROR')
                self.assertEqual(result['returncode'], -signal.SIGKILL)
                self.assertEqual(result['recovery']['state'], 'FINISHED')
                self.assertEqual(result['recovery']['counts'], {'AST_ERROR': 1})
                self.assertTrue(result['commands'][0]['timed_out'])
                self.assertEqual(result['commands'][0]['process_returncode'], -signal.SIGKILL)
                if compressed:
                    with gzip.open(next((self.root / 'timeout-True' / 'ast').glob('*.ast.json.gz')), 'rb') as stream:
                        self.assertEqual(stream.read(), b'{"inner":[]}')

    def test_inherited_stdout_interrupt_finishes_cleanup(self):
        result = self.inherited_stdout_case('interrupt')
        self.assertEqual(result['error'], 'KeyboardInterrupt')
        self.assertEqual(result['returncode'], -signal.SIGKILL)
        self.assertEqual(result['recovery']['state'], 'INTERRUPTED')
        self.assertEqual(result['recovery']['completed_count'], 0)

    def test_inherited_stdout_recording_failures_finish_cleanup(self):
        for mode in ('record-running', 'record-exited', 'record-timeout'):
            with self.subTest(mode=mode):
                result = self.inherited_stdout_case(mode)
                self.assertEqual(result['error'], 'RecordingError')
                self.assertEqual(result['recovery']['state'], 'RECORDING_FAILED')
                self.assertEqual(result['recovery']['completed_count'], 0)
                self.assertEqual(result['returncode'], 0 if mode == 'record-exited' else -signal.SIGKILL)
                if mode == 'record-timeout':
                    self.assertTrue(result['commands'][0]['timed_out'])
                    self.assertEqual(result['commands'][0]['process_returncode'], -signal.SIGKILL)

    def test_inherited_stdout_after_success_finishes_cleanup(self):
        result = self.inherited_stdout_case('success')
        self.assertEqual(result['returncode'], 0)
        self.assertEqual(result['manifest']['entries'][0]['status'], 'OK')
        self.assertEqual(result['recovery']['state'], 'FINISHED')
        self.assertEqual(result['recovery']['counts'], {'OK': 1})

    def test_inherited_stdout_after_compiler_error_finishes_cleanup(self):
        result = self.inherited_stdout_case('compiler-error')
        self.assertEqual(result['returncode'], 7)
        self.assertEqual(result['manifest']['entries'][0]['status'], 'COMPILER_ERROR')
        self.assertEqual(result['recovery']['counts'], {'COMPILER_ERROR': 1})

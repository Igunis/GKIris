import json
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from gki_surface.device import NAMESPACES, PROPERTIES, collect_device, parse_modules, parse_stat, parse_subject, subject_script
from gki_surface.device_transport import AdbTransport
from gki_surface.model import read_json


def subject_text():
    status = 'Pid:\t100\nUid:\t2000 2000 2000 2000\nGid:\t2000 2000 2000 2000\nGroups:\t1004 1007\n'
    status += ''.join(key + ':\t0000000000000000\n' for key in ('CapInh','CapPrm','CapEff','CapBnd','CapAmb'))
    status += 'Seccomp:\t2\nSeccomp_filters:\t1\nNoNewPrivs:\t1\n'
    pieces = [('status', status), ('selinux', 'u:r:shell:s0\n')]
    pieces += [('ns_' + name, name + ':[12345]\n') for name in NAMESPACES]
    return 'GKI_PID 100\n' + ''.join(f'GKI_BEGIN {key}\n{body}\nGKI_END {key} 0\n' for key, body in pieces)


class FakeAdb:
    overrides = {}
    def __init__(self, adb, serial, output, **options):
        self.records = []
        self.timeout = options['timeout']

    def remote(self, key, command):
        data = {'boot_before': b'boot-1\n', 'boot_after': b'boot-1\n', 'kernel_release': b'6.1-test\n',
                'kernel_machine': b'x86_64\n', 'selinux_before': b'Enforcing\n', 'selinux_after': b'Enforcing\n',
                'kernel_notes': struct.pack('<III', 4, 20, 3) + b'GNU\0' + b'\xaa' * 20,
                'policy_sha256': b'a'*64 + b'  /sys/fs/selinux/policy\n',
                'subject_before': subject_text().encode(), 'subject_after': subject_text().encode(),
                'loaded_modules': b'', 'enumerate:/dev': b'/dev\0/dev/null\0',
                'ancestor_stat:/': b'41ed 0 0 0 0 9 5 0\n',
                'ancestor_label:/': b'u:object_r:rootfs:s0\n',
                'stat:/dev': b'41ed 0 0 0 0 1 5 0\n', 'stat:/dev/null': b'21b6 0 0 1 3 2 5 0\n',
                'label:/dev': b'u:object_r:device:s0\n', 'label:/dev/null': b'u:object_r:null_device:s0\n',
                'sysfs:/dev/null': b'/sys/devices/virtual/mem/null\n', 'driver:/dev/null': b'/sys/bus/test/drivers/null\n'}
        data.update({p: b'test-property\n' for p in PROPERTIES})
        data['ro.kernel.qemu'] = b'1\n'
        state, body = self.overrides.get(key, ('OK', data[key]))
        record = {'id': f'command-{len(self.records):05d}', 'key': key, 'status': state,
                  'exit_code': 0 if state == 'OK' else 1, 'command': command}
        self.records.append(record)
        return record, body


class DeviceCollectorTests(unittest.TestCase):
    def collect(self, overrides=None, **options):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        output = Path(temporary.name) / 'snapshot'
        class Transport(FakeAdb):
            pass
        Transport.overrides = overrides or {}
        result = collect_device('fake-adb', 'emulator-5554', output, transport_factory=Transport, **options)
        self.assertEqual(read_json(output / 'snapshot.json', 'device'), result)
        return result

    def test_complete_scope_keeps_kernel_identity_and_collector_role(self):
        result = self.collect()
        self.assertEqual(result['status'], 'COLLECTED_WITHIN_SCOPE')
        self.assertEqual(result['device']['kernel_machine']['value'], 'x86_64')
        self.assertEqual(result['boot_consistency'], 'SAME_BOOT')
        self.assertTrue(result['scope']['independent_of_static_candidates'])
        self.assertEqual(result['subjects'][0]['credentials']['Uid'], [2000]*4)
        self.assertEqual(result['subjects'][0]['role'], 'ADB_COLLECTOR_SAMPLE')
        self.assertEqual(result['device']['policy_sha256']['digest'], 'a'*64)
        self.assertEqual(result['device']['kernel_build_id']['value'], 'aa'*20)
        self.assertEqual(result['path_ancestors'][0]['path'], '/')
        self.assertEqual(result['path_ancestors'][0]['presence'], 'PRESENT')
        node = next(o for o in result['objects'] if o['path'] == '/dev/null')
        self.assertEqual((node['presence'], node['kind'], node['major'], node['minor']), ('PRESENT','char',1,3))
        self.assertNotIn('build_match', result)

    def test_permission_failure_is_unknown_not_absent(self):
        result = self.collect({'stat:/dev/null': ('COMMAND_FAILED', b'')})
        node = next(o for o in result['objects'] if o['path'] == '/dev/null')
        self.assertEqual(node['presence'], 'UNKNOWN')
        self.assertEqual(result['status'], 'PARTIAL')
        self.assertFalse(any(c['key'] == 'label:/dev/null' for c in result['commands']))

    def test_enumeration_failure_and_limits_are_recorded(self):
        result = self.collect({'enumerate:/dev': ('TIMEOUT', b'')})
        self.assertFalse(result['enumeration'][0]['complete'])
        self.assertEqual(result['objects'], [])
        self.assertEqual(result['status'], 'PARTIAL')
        result = self.collect(max_objects=1)
        self.assertEqual(result['discovered_paths'], 2)
        self.assertEqual(len(result['objects']), 1)
        self.assertIn('OBJECT_LIMIT', [d['reason'] for d in result['diagnostics']])

    def test_bad_paths_and_framing_do_not_become_objects(self):
        for body, reason in [(b'/elsewhere\0', 'UNREPRESENTABLE_PATH'),
                             (b'/dev/\xff\0', 'UNREPRESENTABLE_PATH'),
                             (b'/dev/null', 'ENUMERATION_FRAMING_ERROR')]:
            with self.subTest(body=body):
                result = self.collect({'enumerate:/dev': ('OK', body)})
                self.assertEqual(result['objects'], [])
                self.assertIn(reason, [d['reason'] for d in result['diagnostics']])

    def test_reboot_and_missing_labels_remain_partial(self):
        result = self.collect({'boot_after': ('OK', b'boot-2\n'), 'label:/dev/null': ('OK', b'?\n')})
        self.assertEqual(result['boot_consistency'], 'CHANGED')
        self.assertEqual(result['status'], 'PARTIAL')
        self.assertEqual(result['summary']['objects_with_missing_metadata'], 1)

    def test_credential_or_enforcement_changes_are_conflicts(self):
        result = self.collect({'subject_after': ('OK', subject_text().replace('2000 2000 2000 2000', '0 0 0 0').encode()),
                               'selinux_after': ('OK', b'Permissive\n')})
        reasons = {d['reason'] for d in result['diagnostics']}
        self.assertIn('COLLECTOR_CREDENTIALS_CHANGED', reasons)
        self.assertIn('SELINUX_ENFORCEMENT_CHANGED', reasons)
        self.assertEqual(result['status'], 'PARTIAL')

    def test_modules_empty_unavailable_and_malformed_are_distinct(self):
        self.assertEqual(self.collect()['device']['loaded_modules']['entries'], [])
        result = self.collect({'loaded_modules': ('COMMAND_FAILED', b'')})
        self.assertIsNone(result['device']['loaded_modules']['entries'])
        result = self.collect({'loaded_modules': ('OK', b'malformed')})
        self.assertIn('MODULES_PARSE_ERROR', [d['reason'] for d in result['diagnostics']])
        module = parse_modules('driver 4096 1 user, Live 0x00000000 (O)\n')[0]
        self.assertEqual(module['dependents'], ['user'])
        self.assertEqual(module['load_state'], 'OBSERVED_LOADED')

    def test_overall_deadline_keeps_a_partial_snapshot(self):
        with patch('gki_surface.device.time.monotonic', side_effect=[0, 100]):
            result = self.collect(duration=1)
        self.assertEqual(result['status'], 'PARTIAL')
        self.assertIn('COLLECTION_TIMEOUT', [d['reason'] for d in result['diagnostics']])

    def test_subject_missing_fields_and_failed_sections_are_explicit(self):
        parsed = parse_subject(subject_text().replace('CapEff:\t0000000000000000\n', '').replace('GKI_END ns_time 0', 'GKI_END ns_time 1'))
        self.assertIsNone(parsed['credentials']['CapEff'])
        self.assertIn('CapEff', parsed['missing'])
        self.assertIn('ns_time', parsed['missing'])
        result = self.collect({'subject_before': ('OK', b'not a valid subject')})
        self.assertEqual(result['subjects'][0]['status'], 'UNKNOWN')
        self.assertEqual(result['status'], 'PARTIAL')

    def test_local_subject_script_reads_the_shell_pid_not_cat(self):
        result = subprocess.run(['/bin/sh', '-c', subject_script()], capture_output=True, text=True, check=True)
        parsed = parse_subject(result.stdout)
        self.assertNotIn('PID_STATUS_MISMATCH', parsed['missing'])
        self.assertEqual(parsed['credentials']['Uid'][1], os.geteuid())

    def test_bad_stat_and_invalid_roots_are_rejected(self):
        for value in (b'1 2', b'not hex 0 0 0 0 0 0', b'21b6 -1 0 1 3 2 5 0'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_stat(value)
        for roots in (('/proc',), ('/dev/../proc',), ()):
            with self.subTest(roots=roots), self.assertRaises(ValueError):
                self.collect(roots=roots)


class AdbTransportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def transport(self, **options):
        return AdbTransport('unused', 'emulator-5554', self.root, **options)

    def test_failure_and_raw_evidence_are_durable(self):
        transport = self.transport()
        record, body = transport.run('failure', [sys.executable, '-c', 'import sys; print("observation"); print("denied",file=sys.stderr); sys.exit(13)'])
        self.assertEqual((record['status'], record['exit_code']), ('COMMAND_FAILED', 13))
        self.assertEqual(body, b'observation\n')
        self.assertEqual((self.root / record['stderr']['path']).read_bytes(), b'denied\n')
        self.assertEqual(json.loads((self.root / 'commands.jsonl').read_text()), record)

    def test_timeout_and_output_limit_bound_commands(self):
        transport = self.transport(timeout=0.1, max_bytes=100)
        timed, _ = transport.run('timeout', [sys.executable, '-c', 'import time; time.sleep(60)'])
        self.assertEqual(timed['status'], 'TIMEOUT')
        self.assertEqual(timed['reap_status'], 'REAPED')
        limited, _ = transport.run('limit', [sys.executable, '-c', 'print("x"*10000)'])
        self.assertEqual(limited['status'], 'OUTPUT_LIMIT')
        self.assertEqual(limited['stdout']['size'] + limited['stderr']['size'], 100)

    def test_reap_timeout_is_journaled_without_unbounded_wait(self):
        transport = self.transport(timeout=0.1)
        original_wait = subprocess.Popen.wait

        def unconfirmed_wait(process, timeout=None):
            result = original_wait(process, timeout=timeout)
            if timeout == 2:
                raise subprocess.TimeoutExpired(process.args, timeout)
            return result

        with patch.object(subprocess.Popen, 'wait', new=unconfirmed_wait):
            record, _ = transport.run('reap', [sys.executable, '-c', 'import time; time.sleep(60)'])
        self.assertEqual(record['status'], 'TIMEOUT')
        self.assertEqual(record['reap_status'], 'UNCONFIRMED')
        self.assertIn('did not exit within 2 seconds', record['error'])
        self.assertEqual(json.loads((self.root / 'commands.jsonl').read_text()), record)

    def test_missing_adb_and_invalid_options_are_explicit(self):
        transport = self.transport()
        record, _ = transport.run('missing', [str(self.root / 'missing')])
        self.assertEqual(record['status'], 'TOOL_ERROR')
        for serial in ('', '-d', 'two devices'):
            with self.subTest(serial=serial), self.assertRaises(ValueError):
                AdbTransport('adb', serial, self.root / 'new')

    def test_interrupt_kills_child_and_preserves_record(self):
        transport = self.transport()
        with patch('selectors.EpollSelector.select', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            transport.run('interrupted', [sys.executable, '-c', 'import time; time.sleep(60)'])
        record = json.loads((self.root / 'commands.jsonl').read_text())
        self.assertEqual(record['status'], 'INTERRUPTED')
        self.assertIsNotNone(record['exit_code'])

    def test_exited_parent_does_not_leave_descendant_holding_pipes(self):
        transport = self.transport(timeout=0.1)
        pid_file = self.root / 'child.pid'
        script = ('import subprocess,sys,pathlib\n'
                  'p=subprocess.Popen([sys.executable,"-c","import time; time.sleep(60)"])\n'
                  'pathlib.Path(sys.argv[1]).write_text(str(p.pid))\n')
        record, _ = transport.run('descendant', [sys.executable, '-c', script, str(pid_file)])
        self.assertEqual(record['status'], 'TIMEOUT')
        pid = int(pid_file.read_text())
        status = Path(f'/proc/{pid}/stat')
        # A killed descendant can briefly remain an unreaped zombie.
        deadline = time.monotonic() + 1
        while status.exists():
            try:
                state = status.read_text().split(') ', 1)[1].split()[0]
            except (FileNotFoundError, ProcessLookupError):
                break
            if state in ('Z', 'X'):
                break
            if time.monotonic() >= deadline:
                self.fail(f'Descendant remained active after SIGKILL: {state}')
            time.sleep(0.01)

    def test_remote_quoting_keeps_paths_literal(self):
        fake = self.root / 'fake-adb'
        fake.write_text('#!' + sys.executable + '\nimport subprocess,sys\nraise SystemExit(subprocess.call(["/bin/sh","-c"," ".join(sys.argv[5:])]))\n')
        fake.chmod(0o755)
        transport = self.transport()
        transport.adb = str(fake)
        sentinel = self.root / 'injected'
        path = f"/dev/name'$(touch {sentinel})\nsecond line"
        record, body = transport.remote('literal', ['printf', '%s', path])
        self.assertEqual(record['status'], 'OK')
        self.assertEqual(body.decode(), path)
        self.assertFalse(sentinel.exists())


if __name__ == '__main__':
    unittest.main()

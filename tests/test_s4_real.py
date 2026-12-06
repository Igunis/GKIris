"""Reviewed S4 fragment boundaries on the README common source (not build tests)."""
import hashlib
import os
from pathlib import Path
import unittest

from gki_surface.analysis import Analyzer
from gki_surface.source import parse_file

ROOT = Path(os.environ.get('GKI_COMMON_ROOT', Path(__file__).resolve().parents[2] /
                          'environ/android-kernel-gki/common')).resolve()


@unittest.skipUnless(ROOT.is_dir(), 'GKI common source is not installed')
class RemainingRealFamilies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = dict(source_root=str(ROOT), objects=[], functions=[], calls=[], roots=[],
                         assignments=[], includes=[], files=[], diagnostics=[], layouts=[], syscalls=[], limitations=[])
        digest = hashlib.sha256()
        for name in ('drivers/block/loop.c', 'net/ipv4/af_inet.c', 'net/ipv4/tcp_ipv4.c',
                     'drivers/usb/gadget/configfs.c', 'kernel/sysctl.c', 'kernel/panic.c',
                     'net/netlink/genetlink.c', 'net/socket.c'):
            data = (ROOT / name).read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            parsed = parse_file(name, data)
            for key, value in parsed.items():
                cls.index[key].extend(value)
            cls.index['files'].append(dict(path=name, sha256=sha, status='PARSED'))
            digest.update(name.encode() + b'\0' + sha.encode())
        cls.index['source_digest'] = 'subset-sha256:' + digest.hexdigest()
        cls.values = {'CONFIG_' + key: 'y' for key in ('MODULES', 'BLOCK', 'BLK_DEV_LOOP',
                      'NET', 'INET', 'COMPAT', 'USB_SUPPORT', 'USB_GADGET', 'USB_LIBCOMPOSITE',
                      'USB_CONFIGFS', 'CONFIGFS_FS', 'SYSCTL', 'NUMA_BALANCING')}

    def run_case(self, key=None, value=None):
        values = dict(self.values)
        if key:
            if value is None:
                values.pop(key)
            else:
                values[key] = value
        build = dict(source_root=str(ROOT), commands=[], build_status='BUILD_NOT_VERIFIED',
                     config=dict(values=values, kind='fragment', sha256=hashlib.sha256(repr(sorted(values.items())).encode()).hexdigest()))
        items = Analyzer(self.index, build).run()['interfaces']
        return {i['id']: i for i in items}

    def target(self, rows, handler, obj=None):
        matches = [i for i in rows.values() if i['handler'] == handler and (obj is None or i['object'] == obj)]
        self.assertEqual(len(matches), 1)
        return matches[0]

    def test_loop_file_exclusion_and_module(self):
        base = self.run_case()
        for value, state in (('n', 'EXCLUDED'), ('m', 'SELECTED'), (None, 'UNKNOWN')):
            with self.subTest(value=value):
                rows = self.run_case('CONFIG_BLK_DEV_LOOP', value)
                self.assertEqual(rows.keys(), base.keys())
                item = self.target(rows, 'lo_ioctl')
                self.assertEqual(item['build']['state'], state)
                self.assertEqual(item['binding_state'], 'SOURCE_CANDIDATE')
                if value == 'm':
                    self.assertIs(item['build']['module'], True)
                    self.assertIn('MODULE_LOAD', item['runtime_conditions'])

    def test_inet_file_uncertainty_and_compat_slot(self):
        base = self.run_case()
        for value in ('n', None):
            rows = self.run_case('CONFIG_INET', value)
            self.assertEqual(rows.keys(), base.keys())
            item = self.target(rows, 'inet_stream_connect', 'inet_stream_ops')
            self.assertEqual(item['build']['state'], 'UNKNOWN')
            self.assertIn('KBUILD_UNRESOLVED_VALUE', item['build']['selection']['guard'])
        rows = self.run_case('CONFIG_COMPAT', 'n')
        self.assertEqual(self.target(rows, 'inet_compat_ioctl', 'inet_stream_ops')['binding_state'], 'EXCLUDED_BY_CONFIG')
        native = self.target(base, 'inet_stream_connect', 'inet_stream_ops')
        self.assertEqual(rows[native['id']], native)
        missing = self.target(self.run_case('CONFIG_COMPAT', None), 'inet_compat_ioctl', 'inet_stream_ops')
        self.assertIn('GUARD_UNRESOLVED', missing['reasons'])

    def test_configfs_direct_build_gate(self):
        base = self.run_case()
        for key in ('CONFIG_USB_CONFIGFS', 'CONFIG_CONFIGFS_FS'):
            # These are structural fragments, not Kconfig-resolved final configurations.
            self.assertEqual(self.run_case(key, 'n'), base)
        for value, state in (('n', 'EXCLUDED'), (None, 'UNKNOWN')):
            rows = self.run_case('CONFIG_USB_LIBCOMPOSITE', value)
            self.assertEqual(rows.keys(), base.keys())
            self.assertEqual(self.target(rows, 'gadgets_make')['build']['state'], state)

    def test_sysctl_file_and_callback_are_separate(self):
        base = self.run_case()
        for key in ('CONFIG_SYSCTL', 'CONFIG_NUMA_BALANCING'):
            rows = self.run_case(key, 'n')
            self.assertEqual(rows.keys(), base.keys())
            item = self.target(rows, 'sysctl_numa_balancing')
            self.assertEqual(item['build']['state'], 'SELECTED')
            self.assertEqual(item['binding_state'], 'EXCLUDED_BY_CONFIG')
            missing = self.target(self.run_case(key, None), 'sysctl_numa_balancing')
            self.assertEqual(missing['binding_state'], 'SOURCE_CANDIDATE')
            self.assertIn('GUARD_UNRESOLVED', missing['reasons'])

    def test_netlink_parent_exclusion_remains_uncertain(self):
        base = self.run_case()
        for value in ('n', None):
            rows = self.run_case('CONFIG_NET', value)
            self.assertEqual(rows.keys(), base.keys())
            item = self.target(rows, 'ctrl_getfamily')
            self.assertEqual(item['build']['state'], 'UNKNOWN')
            self.assertIn('KBUILD_UNRESOLVED_VALUE', item['build']['selection']['guard'])
            self.assertTrue(any(p['api'] == 'genl_register_family' for p in item['registration_paths']))


if __name__ == '__main__':
    unittest.main()

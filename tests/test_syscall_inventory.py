"""ARM64 table declarations: multiline rows, architecture guards and uncertainty."""
from pathlib import Path
import tempfile
import unittest

from gki_surface.config import Config
from gki_surface.syscalls import syscall_inventory


class SyscallInventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.native = self.root / 'include/uapi/asm-generic/unistd.h'
        self.compat = self.root / 'arch/arm64/include/asm/unistd32.h'
        self.native.parent.mkdir(parents=True)
        self.compat.parent.mkdir(parents=True)
        self.compat.write_text('__SYSCALL(7, sys_ni_syscall)\n')

    def headers(self):
        (self.compat.parent / 'unistd.h').write_text(
            '#ifdef CONFIG_COMPAT\n#define __ARCH_WANT_COMPAT_STAT\n#endif\n')
        uapi = self.root / 'arch/arm64/include/uapi/asm/unistd.h'
        uapi.parent.mkdir(parents=True)
        uapi.write_text('#define __ARCH_WANT_NEW_STAT\n')

    def inventory(self, compat='y'):
        values = {'CONFIG_MMU': 'y'}
        if compat is not None:
            values['CONFIG_COMPAT'] = compat
        return syscall_inventory(self.root, Config(values, False), {})

    def test_multiline_forms_keep_physical_line_and_id(self):
        text = ('#define __NR_statfs 43\n'
                '__SC_COMP_3264(__NR_statfs, sys_statfs64, sys_statfs, \\\n'
                ' compat_sys_statfs64)\n'
                '__SC_3264(86, sys_timerfd_settime32, \\\n'
                ' sys_timerfd_settime)\n'
                '__SC_COMP(29, sys_ioctl, \\\n'
                ' compat_sys_ioctl)\n'
                '__SYSCALL(7, \\\n'
                ' sys_ni_syscall)\n')
        for newline in ('\n', '\r\n'):
            with self.subTest(newline=newline):
                self.native.write_bytes(text.replace('\n', newline).encode())
                rows = [r for r in self.inventory() if r['abi'] == 'native']
                self.assertEqual([(r['number'], r['handler_expression'], r['source']['line']) for r in rows],
                                 [(43, 'sys_statfs', 2), (86, 'sys_timerfd_settime', 4),
                                  (29, 'sys_ioctl', 6), (7, 'sys_ni_syscall', 8)])
                ids = [r['id'] for r in rows]
                if newline == '\n':
                    original_ids = ids
                else:
                    self.assertEqual(ids, original_ids)

    def test_native_32bit_rows_are_excluded_independent_of_compat(self):
        self.headers()
        self.native.write_text(
            '#if defined(__SYSCALL_COMPAT) || __BITS_PER_LONG == 32\n'
            '__SYSCALL(403, sys_clock_gettime)\n#endif\n'
            '#ifdef __ARCH_WANT_SYNC_FILE_RANGE2\n__SYSCALL(84, sys_sync_file_range2)\n'
            '#else\n__SYSCALL(84, sys_sync_file_range)\n#endif\n')
        for compat in ('y', 'n', None):
            with self.subTest(compat=compat):
                rows = [r for r in self.inventory(compat) if r['abi'] == 'native']
                self.assertEqual([r['state'] for r in rows],
                                 ['EXCLUDED_BY_CONFIG', 'EXCLUDED_BY_CONFIG', 'IMPLEMENTATION_UNVERIFIED'])

    def test_conditional_arch_definition_and_missing_compat_remain_uncertain(self):
        self.headers()
        self.native.write_text('#ifdef __ARCH_WANT_COMPAT_STAT\n__SYSCALL(9, sys_demo)\n#endif\n')
        self.assertEqual(self.inventory('n')[0]['state'], 'EXCLUDED_BY_CONFIG')
        self.assertEqual(self.inventory('y')[0]['state'], 'IMPLEMENTATION_UNVERIFIED')
        rows = self.inventory(None)
        self.assertIn('unresolved', rows[0]['reason'])
        self.assertIn('unresolved', rows[1]['reason'])
        self.assertEqual(rows[1]['state'], 'UNIMPLEMENTED_ENTRY')

    def test_unresolved_number_and_missing_headers_are_not_invented(self):
        self.native.write_text('#ifdef __ARCH_WANT_UNKNOWN\n__SYSCALL(__NR_base + 2, sys_demo)\n#endif\n')
        rows = self.inventory()
        self.assertIsNone(rows[0]['number'])
        self.assertEqual(rows[0]['number_expression'], '__NR_base + 2')
        self.assertEqual(rows[0]['state'], 'IMPLEMENTATION_UNVERIFIED')
        self.assertEqual(self.inventory('n')[1]['state'], 'EXCLUDED_BY_CONFIG')

    def test_want_definition_comments_keep_stat_entries(self):
        self.headers()
        header = self.root / 'arch/arm64/include/uapi/asm/unistd.h'
        self.native.write_text('#ifdef __ARCH_WANT_NEW_STAT\n'
                               '__SYSCALL(79, sys_newfstatat)\n'
                               '__SYSCALL(80, sys_newfstat)\n#endif\n')
        for comment in ('', ' /* review comment */', ' // review comment',
                        ' /* first\nsecond */'):
            with self.subTest(comment=comment):
                header.write_text('#define __ARCH_WANT_NEW_STAT' + comment + '\n')
                rows = [r for r in self.inventory() if r['abi'] == 'native']
                self.assertEqual([(r['number'], r['handler_expression'], r['entry'], r['source']['line'], r['state']) for r in rows],
                                 [(79, 'sys_newfstatat', '__arm64_sys_newfstatat', 2, 'IMPLEMENTATION_UNVERIFIED'),
                                  (80, 'sys_newfstat', '__arm64_sys_newfstat', 3, 'IMPLEMENTATION_UNVERIFIED')])

    def test_identifier_splice_preserves_handler_entry_and_physical_location(self):
        text = '#define __NR_ioctl 29\n__SC_COMP(__NR_ioctl, sys_io\\\nctl, compat_sys_ioctl)\n__SYSCALL(30, sys_next)\n'
        for newline in ('\n', '\r\n'):
            with self.subTest(newline=newline):
                self.native.write_bytes(text.replace('\n', newline).encode())
                rows = [r for r in self.inventory() if r['abi'] == 'native']
                self.assertEqual([(r['number'], r['handler_expression'], r['entry'], r['source']['line']) for r in rows],
                                 [(29, 'sys_ioctl', '__arm64_sys_ioctl', 2), (30, 'sys_next', '__arm64_sys_next', 4)])
                ids = [r['id'] for r in rows]
                if newline == '\n':
                    original_ids = ids
                else:
                    self.assertEqual(ids, original_ids)

    def test_want_presence_is_separate_from_numeric_replacement(self):
        self.headers()
        header = self.root / 'arch/arm64/include/uapi/asm/unistd.h'
        self.native.write_text('#ifdef __ARCH_WANT_NEW_STAT\n__SYSCALL(79, sys_newfstatat)\n#endif\n')
        for body in ('(1 << 0)', 'SOME_OTHER_MACRO', '(x) x'):
            with self.subTest(body=body):
                header.write_text('#define __ARCH_WANT_NEW_STAT ' + body + '\n')
                self.assertEqual(self.inventory()[0]['state'], 'IMPLEMENTATION_UNVERIFIED')
        header.write_text('#ifdef CONFIG_UNKNOWN\n#define __ARCH_WANT_NEW_STAT (1 << 0)\n#endif\n')
        self.assertEqual(self.inventory()[0]['state'], 'IMPLEMENTATION_UNVERIFIED')
        self.assertIn('unresolved', self.inventory()[0]['reason'])

    def test_want_splicing_precedes_comments(self):
        self.headers()
        header = self.root / 'arch/arm64/include/uapi/asm/unistd.h'
        self.native.write_text('#ifdef __ARCH_WANT_NEW_STAT\n__SYSCALL(79, sys_newfstatat)\n#endif\n')
        for newline in ('\n', '\r\n'):
            with self.subTest(newline=newline):
                header.write_bytes(('// continued comment \\\n#define __ARCH_WANT_NEW_STAT\n').replace('\n', newline).encode())
                self.assertEqual(self.inventory()[0]['state'], 'EXCLUDED_BY_CONFIG')
                header.write_bytes(('#define __ARCH_WANT_NEW_STA\\\nT /* real definition */\n').replace('\n', newline).encode())
                self.assertEqual(self.inventory()[0]['state'], 'IMPLEMENTATION_UNVERIFIED')

    def test_generated_compat_table_uses_compat_entry_and_source_line(self):
        self.native.write_text('__SYSCALL(63, sys_read)\n')
        self.compat.write_text('/* generated table */\n# include <asm/unistd_32.h>\n')
        table = self.root / 'arch/arm64/tools/syscall_32.tbl'
        table.parent.mkdir(parents=True)
        table.write_text('# nr abi name native compat\n'
                         '3 common read sys_read\n'
                         '5 common open sys_open compat_sys_open\n'
                         '7 common unused\n'
                         '8 common close sys_close - # no compat override\n')
        rows = [r for r in self.inventory() if r['abi'] == 'compat']
        self.assertEqual([(r['number'], r['handler_expression'], r['source']['line'], r['state']) for r in rows],
                         [(3, 'sys_read', 2, 'IMPLEMENTATION_UNVERIFIED'),
                          (5, 'compat_sys_open', 3, 'IMPLEMENTATION_UNVERIFIED'),
                          (7, 'sys_ni_syscall', 4, 'UNIMPLEMENTED_ENTRY'),
                          (8, 'sys_close', 5, 'IMPLEMENTATION_UNVERIFIED')])
        self.assertTrue(all(r['source']['path'] == 'arch/arm64/tools/syscall_32.tbl' for r in rows))
        self.assertEqual([r['state'] for r in self.inventory('n') if r['abi'] == 'compat'],
                         ['EXCLUDED_BY_CONFIG'] * 4)


if __name__ == '__main__':
    unittest.main()

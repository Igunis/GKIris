import json
import tempfile
import unittest
from pathlib import Path

from gki_surface.model import digest
from gki_surface.syscall_link import _direct_ni_wrapper_calls, _preprocessed_slots, _scan_from_record


class SyscallLinkTests(unittest.TestCase):
    def test_arm64_ni_wrapper_branch_target(self):
        wrapper = bytes.fromhex("3f2303d5fd7bbfa9fd03009157fc0294fd7bc1a8bf2303d5c0035fd6")
        self.assertTrue(_direct_ni_wrapper_calls(wrapper, 0xffffffc008022c10,
                                                  0xffffffc0080e1d78))
        self.assertFalse(_direct_ni_wrapper_calls(wrapper, 0xffffffc008022c10,
                                                   0xffffffc0080e1d7c))
        self.assertFalse(_direct_ni_wrapper_calls(wrapper[:-4] + bytes.fromhex("00000000"),
                                                   0xffffffc008022c10, 0xffffffc0080e1d78))

    def test_preprocessed_table_preserves_default_and_explicit_targets(self):
        source = '''
const syscall_fn_t sys_call_table[4] = {
 [0 ... 4 - 1] = __arm64_sys_ni_syscall,
#include <asm/unistd.h> /* clang -E -dI */
# 1 "asm/unistd.h" 1
 [0] = __arm64_sys_read,
 [2] = __arm64_sys_arm64_personality,
};
'''
        self.assertEqual(_preprocessed_slots(source, "sys_call_table"), [
            "__arm64_sys_read", "__arm64_sys_ni_syscall",
            "__arm64_sys_arm64_personality", "__arm64_sys_ni_syscall"])

    def test_preprocessed_table_rejects_unparsed_and_duplicate_initializers(self):
        body = "const syscall_fn_t sys_call_table[2] = {\n" \
               "[0 ... 2 - 1] = __arm64_sys_ni_syscall,\n"
        for extra in ("[1] = __arm64_sys_read,\n[1] = __arm64_sys_write,\n",
                      "[1] = unusual_target,\n", "[2] = __arm64_sys_read,\n"):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                _preprocessed_slots(body + extra + "};", "sys_call_table")

    def test_preprocessor_record_rejects_modified_stdout(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source_root = root / "common"
            source = source_root / "arch/arm64/kernel/sys.c"
            source.parent.mkdir(parents=True)
            source.write_text("int value;\n")
            build_path = root / "build.json"
            build_path.write_text("{}")
            stdout = root / "scan.stdout"
            stdout.write_text("const syscall_fn_t sys_call_table[1] = {\n"
                              "[0 ... 1 - 1] = __arm64_sys_ni_syscall,\n};\n")
            record_path = root / "record.json"
            record_path.write_text(json.dumps({"build": {"sha256": digest(build_path)},
                "commands": [{"file": "arch/arm64/kernel/sys.c", "id": "command",
                              "source_sha256": digest(source),
                              "forced_header_scan": {"exit_code": 0,
                                  "stdout": {"path": str(stdout), "sha256": digest(stdout)}}}]}))
            build = {"source_root": str(source_root), "commands": [
                {"file": "arch/arm64/kernel/sys.c", "id": "command",
                 "source_sha256": digest(source)}]}
            slots, _ = _scan_from_record(build, build_path, record_path,
                                         "arch/arm64/kernel/sys.c", "sys_call_table")
            self.assertEqual(slots, ["__arm64_sys_ni_syscall"])
            stdout.write_text(stdout.read_text() + "changed\n")
            with self.assertRaisesRegex(ValueError, "output hash changed"):
                _scan_from_record(build, build_path, record_path,
                                  "arch/arm64/kernel/sys.c", "sys_call_table")

import json
import tempfile
import unittest
from pathlib import Path

from gki_surface.build_discovery import auto_import, commands_from_cmd


class BuildDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        self.build = self.root / "build"
        self.source.mkdir()
        self.build.mkdir()
        (self.source / "foo.c").write_text("int foo(void) { return 0; }\n")
        (self.build / ".config").write_text("CONFIG_TEST=y\n")
        command = f"savedcmd_foo.o := clang -DMODULE -c -o foo.o {self.source / 'foo.c'}\n"
        (self.build / ".foo.o.cmd").write_text(command)

    def tearDown(self):
        self.temporary.cleanup()

    def test_cmd_is_converted_without_execution(self):
        commands, diagnostics, summary = commands_from_cmd(self.source, [self.build])
        self.assertFalse(diagnostics)
        self.assertEqual(len(commands), 1)
        self.assertEqual(commands[0]["file"], str(self.source / "foo.c"))
        self.assertEqual(summary["commands"], 1)

    def test_auto_import_discovers_kernel_and_module_evidence(self):
        (self.build / "vmlinux").write_bytes(b"ELF fixture")
        (self.build / "System.map").write_text("00000000 T foo\n")
        (self.build / "Module.symvers").write_text("0x1\tfoo\tfoo\tEXPORT_SYMBOL\n")
        (self.build / "foo.mod").write_text("foo.o\n")
        (self.build / "modules.order").write_text("foo.ko\n")
        (self.build / "foo.ko").write_bytes(b"module")
        output = self.root / "evidence"
        result = auto_import(self.source, [self.build], output, capture_git=False)
        self.assertEqual(result["summary"]["compile_commands"], 1)
        self.assertEqual(result["summary"]["modules"], 1)
        build = json.loads((output / "build.json").read_text())
        roles = {row.get("role") for row in build["artifacts"]}
        self.assertTrue({"vmlinux", "system_map", "module_symvers",
                         "module_object_list", "module_order", "module_binary"} <= roles)
        self.assertEqual(build["discovery"]["compile_database_source"],
                         "GENERATED_FROM_KBUILD_CMD")
        self.assertTrue((output / "inventory.json").is_file())
        self.assertTrue((output / "discovery.json").is_file())

    def test_multiple_configs_require_selection(self):
        nested = self.build / "other"
        nested.mkdir()
        (nested / ".config").write_text("CONFIG_OTHER=y\n")
        with self.assertRaisesRegex(ValueError, "Multiple .config"):
            auto_import(self.source, [self.build], self.root / "evidence", capture_git=False)


if __name__ == "__main__":
    unittest.main()

import tempfile
import unittest
import json
from pathlib import Path

from gki_surface.analysis import Analyzer
from gki_surface.build import import_build
from gki_surface.multi_root import combine_components, component_for, verify_source_copy
from gki_surface.model import identity
from gki_surface.source import index_tree


class MultiRootTests(unittest.TestCase):
    def test_component_config_and_cross_root_call(self):
        with tempfile.TemporaryDirectory() as name:
            base, vendor = Path(name) / "base", Path(name) / "vendor"
            base.mkdir()
            vendor.mkdir()
            (base / "init.c").write_text("""
extern int register_vendor(void);
static int start(void) { return register_vendor(); }
module_init(start);
""")
            (base / "Makefile").write_text("obj-y += init.o\n")
            (base / ".config").write_text("# CONFIG_VENDOR is not set\n")
            (vendor / "vendor.c").write_text("""
struct file_operations { int (*open)(void); };
struct miscdevice { const struct file_operations *fops; };
static int vendor_open(void) { return 0; }
#ifdef CONFIG_VENDOR
static const struct file_operations vendor_fops = { .open = vendor_open };
static struct miscdevice misc = { .fops = &vendor_fops };
int register_vendor(void) { return misc_register(&misc); }
#endif
""")
            (vendor / "other.c").write_text("int other(void) { return 0; }\n")
            (vendor / "Makefile").write_text("obj-$(CONFIG_VENDOR) += vendor.o other.o\n")
            (vendor / ".config").write_text("CONFIG_VENDOR=y\n")
            parts = [(label, index_tree(root), import_build(root, root / ".config", None, [],
                      label, capture_git=False)) for label, root in (("base", base), ("vendor", vendor))]
            index, build = combine_components(parts)
            self.assertEqual(index["source_roots"], build["source_roots"])
            self.assertEqual(len({row["id"] for row in index["objects"]}), len(index["objects"]))
            with Analyzer(index, build) as analyzer:
                first = analyzer.file_state("vendor/vendor.c")
                second = analyzer.file_state("vendor/other.c")
                self.assertTrue(all(row["path"] == "vendor/Makefile" for row in
                                    first["selection"]["evidence"] + second["selection"]["evidence"]))
                result = analyzer.run()
            item = next(row for row in result["interfaces"] if row["object"] == "vendor_fops"
                        and row["operation"] == "open")
            self.assertEqual(item["source"]["path"], "vendor/vendor.c")
            self.assertEqual(item["source"]["component"], "vendor")
            self.assertEqual(item["source"]["relative_path"], "vendor.c")
            self.assertEqual(item["build"]["state"], "SELECTED")
            self.assertTrue(any(route["api"] == "misc_register" and route["root_resolved"]
                                for route in item["registration_paths"]))
            self.assertEqual(result["component_config_sha256"]["vendor"], parts[1][2]["config"]["sha256"])

    def test_rejects_mixed_source_snapshots(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "a.c").write_text("int a(void) { return 0; }\n")
            (root / ".config").write_text("")
            index = index_tree(root)
            build = import_build(root, root / ".config", None, [], "base", capture_git=False)
            build["source_root"] = str(root / "different")
            with self.assertRaisesRegex(ValueError, "Source roots do not match"):
                combine_components([("base", index, build)])

    def test_caller_guard_uses_caller_component_config(self):
        with tempfile.TemporaryDirectory() as name:
            base, vendor = Path(name) / "base", Path(name) / "vendor"
            base.mkdir()
            vendor.mkdir()
            (base / "init.c").write_text("""
extern int register_vendor(void);
static int start(void) {
#ifdef CONFIG_ROUTE
    return register_vendor();
#else
    return 0;
#endif
}
module_init(start);
""")
            (base / "Makefile").write_text("obj-y += init.o\n")
            (base / ".config").write_text("# CONFIG_ROUTE is not set\n")
            (vendor / "vendor.c").write_text("""
struct file_operations { int (*open)(void); };
struct miscdevice { const struct file_operations *fops; };
static int opened(void) { return 0; }
static const struct file_operations ops = { .open = opened };
static struct miscdevice misc = { .fops = &ops };
int register_vendor(void) { return misc_register(&misc); }
""")
            (vendor / "Makefile").write_text("obj-y += vendor.o\n")
            (vendor / ".config").write_text("CONFIG_ROUTE=y\n")
            parts = [(label, index_tree(root), import_build(root, root / ".config", None, [],
                      label, capture_git=False)) for label, root in (("base", base), ("vendor", vendor))]
            index, build = combine_components(parts)
            item = next(row for row in Analyzer(index, build).run()["interfaces"]
                        if row["object"] == "ops" and row["operation"] == "open")
            self.assertTrue(item["registration_paths"])
            self.assertTrue(all(path["state"] == "BLOCKED_BY_CONFIG"
                                for path in item["registration_paths"]))

    def test_source_copy_verification_rejects_changed_content(self):
        with tempfile.TemporaryDirectory() as name:
            base, copy = Path(name) / "base", Path(name) / "copy"
            base.mkdir()
            copy.mkdir()
            (base / "a.c").write_text("int a(void) { return 0; }\n")
            (copy / "a.c").write_bytes((base / "a.c").read_bytes())
            index = index_tree(base)
            self.assertTrue(verify_source_copy(index, copy)["valid"])
            (copy / "a.c").write_text("int a(void) { return 1; }\n")
            result = verify_source_copy(index, copy)
            self.assertFalse(result["valid"])
            self.assertEqual(result["counts"]["alternate_changed"], 1)

    def test_component_path_cannot_escape_root(self):
        for value in ("vendor/../outside.c", "vendor//etc/passwd", "other/a.c"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                component_for(value, {"vendor": "/source"})

    def test_cached_compile_command_requires_identical_source_alias(self):
        with tempfile.TemporaryDirectory() as name:
            root, old = Path(name) / "current", Path(name) / "cached"
            root.mkdir()
            old.mkdir()
            (root / "a.c").write_text("int a(void) { return 0; }\n")
            (old / "a.c").write_bytes((root / "a.c").read_bytes())
            (root / ".config").write_text("")
            db = root / "compile_commands.json"
            db.write_text(json.dumps([{"directory": str(old), "file": str(old / "a.c"),
                                       "arguments": ["clang", "-c", str(old / "a.c")]}]))
            build = import_build(root, root / ".config", db, [], "test", capture_git=False,
                                 source_aliases=[old])
            self.assertEqual([row["file"] for row in build["commands"]], ["a.c"])
            self.assertEqual(build["commands"][0]["id"],
                             identity(str(root / "a.c"), ["clang", "-c", str(old / "a.c")]))
            self.assertEqual(build["diagnostics"], [])
            (old / "a.c").write_text("int a(void) { return 1; }\n")
            stale = import_build(root, root / ".config", db, [], "test", capture_git=False,
                                 source_aliases=[old])
            self.assertEqual(stale["commands"], [])
            self.assertEqual(stale["diagnostics"][0]["reason"], "SOURCE_ALIAS_CONTENT_MISMATCH")


if __name__ == "__main__":
    unittest.main()

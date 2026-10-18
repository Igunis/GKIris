import copy
import tempfile
import unittest
from pathlib import Path

from gki_surface.analysis import Analyzer
from gki_surface.build import import_build
from gki_surface.config import Config
from gki_surface.source import index_tree, parse_file
from gki_surface.syscalls import syscall_inventory


def analyze_source(code, config="CONFIG_DEMO=y\n"):
    with tempfile.TemporaryDirectory() as name:
        root = Path(name)
        (root / "driver.c").write_text(code)
        (root / "Makefile").write_text("obj-$(CONFIG_DEMO) += driver.o\n")
        (root / "config").write_text(config)
        return Analyzer(index_tree(root), import_build(root, root / "config", None, [], "test", capture_git=False)).run()


BASE = """
struct file_operations { long (*unlocked_ioctl)(void *, unsigned int, unsigned long); };
struct miscdevice { const struct file_operations *fops; };
static long test_ioctl(void *f, unsigned int c, unsigned long a) { return c; }
static const struct file_operations ops = { .unlocked_ioctl = test_ioctl };
static struct miscdevice dev = { .fops = &ops };
"""


class EdgeTests(unittest.TestCase):
    def test_config_blocks_registration(self):
        result = analyze_source(BASE + """
static int setup(void) {
#ifdef CONFIG_ENABLE_REGISTER
 return misc_register(&dev);
#else
 return 0;
#endif
}
module_init(setup);
""")
        self.assertEqual(result["interfaces"][0]["registration_state"], "KNOWN_PATHS_BLOCKED")

    def test_runtime_conditional_kept(self):
        result = analyze_source(BASE + "static int setup(void) { if (hardware_ready) misc_register(&dev); return 0; } module_init(setup);")
        self.assertEqual(result["interfaces"][0]["registration_state"], "CONDITIONAL")

    def test_module_condition_preserved(self):
        result = analyze_source(BASE + "static int setup(void) { return misc_register(&dev); } module_init(setup);", "CONFIG_DEMO=m\n")
        self.assertTrue(result["interfaces"][0]["build"]["module"])
        self.assertIn("MODULE_LOAD", result["interfaces"][0]["runtime_conditions"])

    def test_returned_object(self):
        result = analyze_source(BASE + "static struct miscdevice *get_dev(void) { return &dev; } static int setup(void) { return misc_register(get_dev()); } module_init(setup);")
        self.assertTrue(result["interfaces"][0]["registration_paths"])

    def test_cdev_init_is_not_registration(self):
        result = analyze_source(BASE + "struct cdev device; static int setup(void) { cdev_init(&device, &ops); return 0; } module_init(setup);")
        self.assertEqual(result["interfaces"][0]["registration_state"], "UNKNOWN")

    def test_cdev_pair(self):
        result = analyze_source(BASE + "struct cdev device; static int setup(void) { cdev_init(&device, &ops); return cdev_add(&device, 1, 1); } module_init(setup);")
        self.assertTrue(result["interfaces"][0]["registration_paths"])

    def test_module_misc_macro_is_registration(self):
        result = analyze_source(BASE + "module_misc_device(dev);", "CONFIG_DEMO=m\n")
        item = next(i for i in result["interfaces"] if i["object"] == "ops")
        self.assertTrue(any(p["api"] == "misc_register" and p["root_resolved"] for p in item["registration_paths"]))
        self.assertIn("MODULE_LOAD", item["runtime_conditions"])

    def test_macro_definition_is_not_registration(self):
        parsed = parse_file("include/demo.h", b"#define module_misc_device(dev) \\\n+ module_driver(dev, misc_register, misc_deregister)\n")
        self.assertFalse(any(r.get("macro") in {"module_misc_device", "module_driver"} for r in parsed["roots"]))

    def test_sequential_assignment_not_cross_connected(self):
        result = analyze_source(BASE + """
static const struct file_operations other_ops = { .unlocked_ioctl = test_ioctl };
static int setup(void) { struct miscdevice *p; p->fops = &ops; p->fops = &other_ops; return misc_register(p); }
module_init(setup);
""")
        items = {i["object"]: i for i in result["interfaces"]}
        self.assertFalse(items["ops"]["registration_paths"])
        self.assertTrue(items["other_ops"]["registration_paths"])

    def test_wrapper_routes_are_call_site_specific(self):
        result = analyze_source(BASE + """
static const struct file_operations other_ops = { .unlocked_ioctl = test_ioctl };
static struct miscdevice other_dev = { .fops = &other_ops };
static int wrapper(struct miscdevice *p) { return misc_register(p); }
static int setup(void) { return wrapper(&dev); }
static int unreachable(void) { return wrapper(&other_dev); }
module_init(setup);
""")
        items = {i["object"]: i for i in result["interfaces"]}
        self.assertTrue(items["ops"]["registration_paths"])
        self.assertFalse(items["other_ops"]["registration_paths"])

    def test_positional_miscdevice_layout(self):
        result = analyze_source(BASE + """
struct miscdevice positional = { 1, "demo", &ops };
static int setup(void) { return misc_register(&positional); }
module_init(setup);
""".replace("struct miscdevice { const struct file_operations *fops; };",
             "struct miscdevice { int minor; const char *name; const struct file_operations *fops; };"))
        item = next(i for i in result["interfaces"] if i["object"] == "ops")
        self.assertTrue(any(p["origin_object"]["name"] == "positional" for p in item["registration_paths"]))

    def test_probe_root(self):
        result = analyze_source(BASE + "struct platform_driver { int (*probe)(void *); }; static int probe(void *p) { return misc_register(&dev); } static struct platform_driver drv = {.probe = probe}; module_platform_driver(drv);")
        item = result["interfaces"][0]
        self.assertIn("DEVICE_MATCH", item["runtime_conditions"])
        self.assertEqual(item["registration_state"], "CONDITIONAL")

    def test_unrooted_registration_unknown(self):
        result = analyze_source(BASE + "static int never_called(void) { return misc_register(&dev); }")
        self.assertEqual(result["interfaces"][0]["registration_state"], "UNKNOWN")

    def test_macro_attribute(self):
        parsed = parse_file("d.c", b"static DEVICE_ATTR_RW(example);")
        obj = next(o for o in parsed["objects"] if o["name"] == "dev_attr_example")
        self.assertEqual({f["value"] for f in obj["fields"]}, {"example_show", "example_store"})

    def test_direct_proc_show(self):
        result = analyze_source("""
static int show(void *a, void *b) { return 0; }
static int setup(void) { proc_create_single("cmdline", 0, 0, show); return 0; }
fs_initcall(setup);
""")
        item = next(i for i in result["interfaces"] if i["handler"] == "show")
        self.assertEqual(item["family"], "seq")
        self.assertTrue(any(p["api"] == "proc_create_single" for p in item["registration_paths"]))

    def test_unknown_macro_reported(self):
        parsed = parse_file("d.c", b"static DEVICE_ATTR_ADMIN_RW(example);")
        self.assertTrue(any(d["reason"] == "UNMODELED_INTERFACE_MACRO" for d in parsed["diagnostics"]))

    def test_syscall_native_compat(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "include/uapi/asm-generic").mkdir(parents=True)
            (root / "arch/arm64/include/asm").mkdir(parents=True)
            (root / "include/uapi/asm-generic/unistd.h").write_text("#define __NR_demo 42\n__SC_3264(__NR_demo, sys_32, sys_64)\n")
            (root / "arch/arm64/include/asm/unistd32.h").write_text("__SYSCALL(12, sys_demo)\n")
            items = syscall_inventory(root, Config({"CONFIG_COMPAT": "n"}), {})
            self.assertEqual(items[0]["handler_expression"], "sys_64")
            self.assertEqual(items[0]["number"], 42)
            self.assertEqual(items[1]["state"], "EXCLUDED_BY_CONFIG")

    def test_source_config_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "driver.c").write_text(BASE)
            (root / "config").write_text("CONFIG_DEMO=y\n")
            index = index_tree(root)
            build = import_build(root, root / "config", None, [], "test", capture_git=False)
            with self.assertRaises(ValueError):
                Analyzer(index, build, {"config_sha256": "wrong"})


if __name__ == "__main__":
    unittest.main()

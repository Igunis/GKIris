import copy
import json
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
    def test_many_callbacks_through_one_registration_wrapper_keep_routes(self):
        source = "struct file_operations { long (*read)(void *); };\n"
        for number in range(12):
            source += (f"static long read_{number}(void *p) {{ return {number}; }}\n"
                       f"static const struct file_operations ops_{number} = {{ .read = read_{number} }};\n")
        source += ('static void publish(const struct file_operations *fops) { '
                   'debugfs_create_file("x", 0400, 0, 0, fops); }\n'
                   'static int init(void) {\n')
        source += "".join(f"publish(&ops_{number});\n" for number in range(12))
        source += "return 0; }\nmodule_init(init);\n"
        result = analyze_source(source)
        self.assertEqual(len(result["interfaces"]), 12)
        self.assertTrue(all(item["registration_state"] == "CONDITIONAL"
                            for item in result["interfaces"]))

    def test_new_anon_inode_creation_variants_link_operations(self):
        result = analyze_source("""
struct file_operations { long (*unlocked_ioctl)(void *, unsigned int, unsigned long); };
static long demo_ioctl(void *file, unsigned int cmd, unsigned long arg) { return cmd; }
static const struct file_operations demo_fops = { .unlocked_ioctl = demo_ioctl };
static int demo_init(void) {
    anon_inode_getfile_fmode("demo", &demo_fops, 0, 0, 0);
    anon_inode_create_getfile("demo", &demo_fops, 0, 0, 0);
    anon_inode_create_getfd("demo", &demo_fops, 0, 0, 0);
    return 0;
}
module_init(demo_init);
""")
        item = next(row for row in result["interfaces"] if row["handler"] == "demo_ioctl")
        self.assertEqual({path["api"] for path in item["registration_paths"]},
                         {"anon_inode_getfile_fmode", "anon_inode_create_getfile",
                          "anon_inode_create_getfd"})

    def test_generic_netlink_split_operations_are_registered(self):
        result = analyze_source("""
struct genl_split_ops { int (*dumpit)(void *, void *); };
struct genl_family { const struct genl_split_ops *split_ops; };
static int demo_dump(void *skb, void *cb) { return 0; }
static const struct genl_split_ops split_ops[] = { { .dumpit = demo_dump } };
static struct genl_family family = { .split_ops = split_ops };
static int demo_init(void) { return genl_register_family(&family); }
module_init(demo_init);
""")
        item = next(row for row in result["interfaces"] if row["handler"] == "demo_dump")
        self.assertTrue(any(path["api"] == "genl_register_family" and path["root_resolved"]
                            for path in item["registration_paths"]))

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

    def test_generic_module_driver_roots_vendor_probe(self):
        code = BASE + """
static int vendor_probe(void) { return misc_register(&dev); }
static struct i2c_driver vendor_driver = { .probe = vendor_probe };
module_driver(vendor_driver, vendor_bus_register, vendor_bus_unregister);
"""
        parsed = parse_file("d.c", code.encode())
        self.assertFalse(any(row.get("reason") == "UNMODELED_REGISTRATION_API"
                             for row in parsed["diagnostics"]))
        result = analyze_source(code, "CONFIG_DEMO=m\n")
        item = next(candidate for candidate in result["interfaces"]
                    if candidate["object"] == "ops")
        self.assertTrue(any(path["api"] == "misc_register" and path["root_resolved"]
                            for path in item["registration_paths"]))

    def test_i2c_add_driver_reaches_probe_from_init(self):
        code = BASE + """
static int vendor_probe(void) { return misc_register(&dev); }
static struct i2c_driver vendor_driver = { .probe = vendor_probe };
static int setup_driver(void) { return i2c_add_driver(&vendor_driver); }
module_init(setup_driver);
"""
        result = analyze_source(code, "CONFIG_DEMO=m\n")
        item = next(candidate for candidate in result["interfaces"]
                    if candidate["object"] == "ops")
        self.assertTrue(any(path["api"] == "misc_register" and path["root_resolved"]
                            for path in item["registration_paths"]))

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

    def test_config_selected_platform_or_spi_probe_publishes_only_its_interface(self):
        code = BASE + """
struct platform_driver { int (*probe)(void *); };
struct spi_driver { int (*probe)(void *); };
static const struct file_operations spi_ops = { .unlocked_ioctl = test_ioctl };
static struct miscdevice spi_dev = { .fops = &spi_ops };
static int platform_probe(void *p) { return misc_register(&dev); }
static int spi_probe(void *p) { return misc_register(&spi_dev); }
static struct platform_driver pdrv = { .probe = platform_probe };
static struct spi_driver sdrv = { .probe = spi_probe };
static int setup(void) {
    bool use_platform_drv = false;
#ifdef CONFIG_CHOOSE_PLATFORM
    use_platform_drv = true;
#endif
    if (use_platform_drv)
        return platform_driver_register(&pdrv);
    else
        return spi_register_driver(&sdrv);
}
module_init(setup);
"""
        for enabled, expected, excluded in ((True, "ops", "spi_ops"), (False, "spi_ops", "ops")):
            with self.subTest(enabled=enabled):
                config = "CONFIG_DEMO=y\n" + ("CONFIG_CHOOSE_PLATFORM=y\n" if enabled else
                                               "# CONFIG_CHOOSE_PLATFORM is not set\n")
                items = {item["object"]: item for item in analyze_source(code, config)["interfaces"]}
                self.assertTrue(any(path["api"] == "misc_register" and path["root_resolved"]
                                    for path in items[expected]["registration_paths"]))
                self.assertFalse(any(path["api"] == "misc_register" and path["root_resolved"] and
                                     path["state"] != "BLOCKED_BY_CONFIG"
                                     for path in items[excluded]["registration_paths"]))
                for item in items.values():
                    self.assertFalse(any(path["api"] in {"platform_driver_register", "spi_register_driver"}
                                         for path in item["registration_paths"]))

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

    def test_ast_provenance_controls_clang_confirmation(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "driver.c").write_text(BASE)
            (root / "config").write_text("CONFIG_DEMO=y\n")
            compdb = root / "compile_commands.json"
            compdb.write_text(json.dumps([{"directory": str(root), "file": "driver.c",
                                           "arguments": ["clang", "-c", "driver.c"]}]))
            index = index_tree(root)
            build = import_build(root, root / "config", compdb, [], "test", capture_git=False)
            command = build["commands"][0]
            entry = {key: command[key] for key in ("id", "file", "source_sha256", "module")}
            entry["status"] = "OK"
            fact = {"command_id": command["id"], "translation_unit": "driver.c", "path": "driver.c",
                    "source_sha256": command["source_sha256"], "name": "ops",
                    "struct": "file_operations", "bindings": {"unlocked_ioctl": "test_ioctl"}}
            ast = {"source_root": str(root), "config_sha256": build["config"]["sha256"],
                   "entries": [entry], "facts": [fact], "functions": []}
            self.assertEqual(next(i for i in Analyzer(index, build, ast).run()["interfaces"]
                                  if i["object"] == "ops")["binding_state"], "CLANG_CONFIRMED")

            wrong_root = copy.deepcopy(ast)
            wrong_root["source_root"] = str(root / "other")
            with self.assertRaisesRegex(ValueError, "source roots"):
                Analyzer(index, build, wrong_root)
            for field, replacement in (("id", "other-command"), ("file", "other.c"),
                                       ("source_sha256", "different-hash"), ("module", True),
                                       ("module", 0)):
                with self.subTest(field=field):
                    wrong_command = copy.deepcopy(ast)
                    wrong_command["entries"][0][field] = replacement
                    with self.assertRaisesRegex(ValueError, "command metadata"):
                        Analyzer(index, build, wrong_command)

            for field, replacement in (("translation_unit", "other.c"), ("source_sha256", None)):
                with self.subTest(field=field):
                    wrong_fact = copy.deepcopy(ast)
                    wrong_fact["facts"][0][field] = replacement
                    self.assertEqual(next(i for i in Analyzer(index, build, wrong_fact).run()["interfaces"]
                                          if i["object"] == "ops")["binding_state"], "SOURCE_CANDIDATE")

    def test_ast_header_fact_rejected_after_header_changes(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "driver.c").write_text("#include \"handler.h\"\n")
            (root / "handler.h").write_text("static int handler(void) { return 0; }\n")
            (root / "config").write_text("CONFIG_DEMO=y\n")
            compdb = root / "compile_commands.json"
            compdb.write_text(json.dumps([{"directory": str(root), "file": "driver.c",
                                           "arguments": ["clang", "-c", "driver.c"]}]))
            index = index_tree(root)
            build = import_build(root, root / "config", compdb, [], "test", capture_git=False)
            command = build["commands"][0]
            entry = {key: command[key] for key in ("id", "file", "source_sha256", "module")}
            entry["status"] = "OK"
            fact = {"command_id": command["id"], "translation_unit": "driver.c", "path": "handler.h",
                    "source_sha256": next(f["sha256"] for f in index["files"] if f["path"] == "handler.h"),
                    "name": "handler", "trivial_stub": True, "calls": []}
            ast = {"source_root": str(root), "config_sha256": build["config"]["sha256"],
                   "entries": [entry], "facts": [], "functions": [fact]}
            self.assertIn(("handler.h", "handler"), Analyzer(index, build, ast).ast_stubs)
            (root / "handler.h").write_text("static int handler(void) { return 1; }\n")
            self.assertNotIn(("handler.h", "handler"), Analyzer(index, build, ast).ast_stubs)
            (root / "handler.h").write_text("static int handler(void) { return 0; }\n")
            (root / "driver.c").write_text("#include \"handler.h\"\nint changed;\n")
            self.assertNotIn(("handler.h", "handler"), Analyzer(index, build, ast).ast_stubs)


if __name__ == "__main__":
    unittest.main()

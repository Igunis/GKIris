import os
import tempfile
import unittest
from pathlib import Path

from gki_surface.analysis import Analyzer
from gki_surface.build import import_build
from gki_surface.source import index_tree, parse_file


BASE = '''
struct file_operations { int (*open)(void *, void *); long (*unlocked_ioctl)(void *, int, long); };
struct entry { const char *name; const struct file_operations *fops; };
static long handle(void *p, int c, long a) { return c; }
static const struct file_operations live_ops = { .unlocked_ioctl = handle };
static const struct file_operations disabled_ops = { .unlocked_ioctl = handle };
static const struct file_operations other_ops = { .unlocked_ioctl = handle };
static const struct entry table[] = {
#ifdef CONFIG_DISABLED
    [3] = { "disabled", &disabled_ops },
#endif
    [8] = { "live", &live_ops },
    [9] = { .name = "other", .fops = &other_ops },
};
static int open_device(void *inode, void *file) {
    const struct entry *dev;
    int minor = get_minor(inode);
    BODY
    return 0;
}
static const struct file_operations parent_ops = { .open = open_device };
static int setup(void) { return register_chrdev(1, "demo", &parent_ops); }
module_init(setup);
'''


def analyze(body, config="", base=BASE):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "driver.c").write_text(base.replace("BODY", body))
        (root / "Makefile").write_text("obj-y += driver.o\n")
        (root / "config").write_text(config)
        idx = index_tree(root)
        result = Analyzer(idx, import_build(root, root / "config", None, [], "test", capture_git=False)).run()
    return {i["object"]: i for i in result["interfaces"]}, idx


class ArrayFlowTests(unittest.TestCase):
    def test_designators_guards_and_mixed_initializers(self):
        _, idx = analyze("dev = &table[minor]; file->f_op = dev->fops;")
        elements = {o["name"]: o for o in idx["objects"] if o["base_name"] == "table"}
        self.assertEqual(set(elements), {"table[3]", "table[8]", "table[9]"})
        self.assertIn("CONFIG_DISABLED", elements["table[3]"]["guard"])
        self.assertEqual(next(f["value"] for f in elements["table[8]"]["fields"] if f["field"] == "fops"), "&live_ops")
        self.assertEqual(next(f["value"] for f in elements["table[9]"]["fields"] if f["field"] == "fops"), "&other_ops")

    def test_dynamic_minor_keeps_conditions_and_disabled_paths(self):
        items, _ = analyze("dev = &table[minor]; file->f_op = dev->fops;")
        self.assertEqual(items["live_ops"]["registration_state"], "CONDITIONAL")
        self.assertEqual(items["disabled_ops"]["registration_state"], "KNOWN_PATHS_BLOCKED")
        self.assertTrue(all(p["state"] == "BLOCKED_BY_CONFIG" for p in items["disabled_ops"]["registration_paths"]))
        self.assertIn("ARRAY_INDEX_MATCH", items["live_ops"]["runtime_conditions"])
        self.assertIn("DEVICE_NODE_PRESENT", items["live_ops"]["runtime_conditions"])
        links = items["live_ops"]["registration_paths"][0]["links"]
        self.assertEqual(links[0]["array_selection"]["element_index"], "8")
        self.assertEqual(links[0]["array_selection"]["index_expression"], "minor")

    def test_literal_index_does_not_connect_other_slots(self):
        items, _ = analyze("dev = &table[8]; file->f_op = dev->fops;", "CONFIG_DISABLED=y\n")
        self.assertTrue(items["live_ops"]["registration_paths"])
        self.assertFalse(items["other_ops"]["registration_paths"])
        self.assertFalse(items["disabled_ops"]["registration_paths"])

    def test_declaration_initializer_and_alias_chain(self):
        items, _ = analyze("const struct entry *first = &table[8]; dev = first; file->f_op = dev->fops;")
        self.assertTrue(items["live_ops"]["registration_paths"])
        self.assertFalse(items["other_ops"]["registration_paths"])

    def test_latest_store_kills_old_selection(self):
        items, _ = analyze("dev = &table[8]; dev = &table[9]; file->f_op = dev->fops;")
        self.assertFalse(items["live_ops"]["registration_paths"])
        self.assertTrue(items["other_ops"]["registration_paths"])

    def test_unknown_store_does_not_reuse_old_selection(self):
        items, _ = analyze("dev = &table[8]; dev = lookup(); file->f_op = dev->fops;")
        self.assertFalse(items["live_ops"]["registration_paths"])

    def test_conditional_store_keeps_complement_for_previous_value(self):
        items, _ = analyze("dev = &table[8]; if (choice) dev = &table[9]; file->f_op = dev->fops;")
        self.assertIn("!(", items["live_ops"]["registration_paths"][0]["guard"])
        self.assertIn("choice", items["other_ops"]["registration_paths"][0]["guard"])

    def test_disabled_reassignment_keeps_live_value(self):
        items, _ = analyze("dev = &table[8];\n#ifdef CONFIG_DISABLED\n dev = &table[9];\n#endif\nfile->f_op = dev->fops;")
        self.assertEqual(items["live_ops"]["registration_state"], "CONDITIONAL")
        self.assertEqual(items["other_ops"]["registration_state"], "KNOWN_PATHS_BLOCKED")

    def test_store_after_use_is_not_a_source(self):
        items, _ = analyze("file->f_op = dev->fops; dev = &table[8];")
        self.assertFalse(items["live_ops"]["registration_paths"])

    def test_direct_member_and_unknown_field(self):
        items, _ = analyze("file->f_op = table[8].fops;")
        self.assertTrue(items["live_ops"]["registration_paths"])
        items, _ = analyze("dev = &table[8]; file->f_op = dev->unrelated;")
        self.assertFalse(items["live_ops"]["registration_paths"])

    def test_implicit_indices_follow_designator(self):
        parsed = parse_file("d.c", b'struct e {int n;} a[] = { [3]={1}, {2}, [9]={3}, {4} };')
        self.assertEqual([o["array_index"] for o in parsed["objects"]], ["3", "4", "9", "10"])

    def test_nested_scalar_initializer_is_not_an_array(self):
        parsed = parse_file("d.c", b'struct e outer = { .inner={.fops=&ops} };')
        self.assertEqual([o["name"] for o in parsed["objects"]], ["outer"])
        self.assertNotIn("array_index", parsed["objects"][0])

    def test_unused_qualifier_does_not_replace_operation_table_name(self):
        for qualifier in ("__maybe_unused", "__always_unused"):
            parsed = parse_file("d.c", f'static const struct file_operations {qualifier} mem_fops = {{ .read=read_mem }};'.encode())
            self.assertEqual([o["name"] for o in parsed["objects"]], ["mem_fops"])

    def test_duplicate_slot_initializer_does_not_connect_old_value(self):
        base = BASE.replace('[8] = { "live", &live_ops },', '[8] = { "live", &live_ops }, [8] = { "replacement", &other_ops },')
        items, _ = analyze("dev = &table[8]; file->f_op = dev->fops;", base=base)
        self.assertEqual(items["live_ops"]["registration_state"], "KNOWN_PATHS_BLOCKED")
        self.assertEqual(items["other_ops"]["registration_state"], "CONDITIONAL")

    def test_many_registration_call_sites_keep_first_32_rooted_routes(self):
        base = BASE.replace('static int setup(void) { return register_chrdev(1, "demo", &parent_ops); }',
                            'static int reg(void) { return register_chrdev(1, "demo", &parent_ops); }\n'
                            'static int setup(void) {\n' + '\n'.join('reg();' for _ in range(40)) + '\nreturn 0; }')
        items, _ = analyze('dev = &table[8]; file->f_op = dev->fops;', base=base)
        paths = items['live_ops']['registration_paths']
        self.assertEqual(len(paths), 32)
        self.assertTrue(all(p['root_resolved'] for p in paths))
        lines = [p['call_path'][-1]['line'] for p in paths]
        self.assertEqual(lines, list(range(lines[0], lines[0] + 32)))


ROOT = Path(os.environ.get("GKI_COMMON_ROOT", Path(__file__).resolve().parents[2] / "environ/android-kernel-gki/common"))


@unittest.skipUnless((ROOT / "drivers/char/mem.c").is_file(), "GKI common source is not installed")
class RealMemdevTests(unittest.TestCase):
    def test_random_ioctl_is_reached_through_minor_eight(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("mem.c", "random.c"):
                (root / name).write_bytes((ROOT / "drivers/char" / name).read_bytes())
            (root / "Makefile").write_text("obj-y += mem.o random.o\n")
            (root / "config").write_text("CONFIG_MMU=y\n")
            result = Analyzer(index_tree(root), import_build(root, root / "config", None, [], "test", capture_git=False)).run()
        item = next(i for i in result["interfaces"] if i["object"] == "random_fops" and i["operation"] == "unlocked_ioctl")
        self.assertEqual(item["registration_state"], "CONDITIONAL")
        paths = [p for p in item["registration_paths"] if p["api"] == "register_chrdev"]
        self.assertTrue(paths)
        self.assertTrue(any(link.get("array_selection", {}).get("element_index") == "8" for p in paths for link in p["links"]))
        disabled = next(i for i in result["interfaces"] if i["object"] == "mem_fops" and i["operation"] == "read")
        self.assertFalse(any(p["state"] in {"PATH_FOUND", "CONDITIONAL"} for p in disabled["registration_paths"]))


if __name__ == "__main__":
    unittest.main()

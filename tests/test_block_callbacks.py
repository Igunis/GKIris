import tempfile
import unittest
from pathlib import Path

from gki_surface.analysis import Analyzer
from gki_surface.build import import_build
from gki_surface.source import index_tree


class BlockCallbackTests(unittest.TestCase):
    def test_persistent_reservation_ops_follow_disk_registration(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "disk.c").write_text("""
struct pr_ops { int (*pr_register)(void); };
struct block_device_operations { const struct pr_ops *pr_ops; };
struct gendisk { const struct block_device_operations *fops; };
static int register_key(void) { return 0; }
static const struct pr_ops reservation_ops = { .pr_register = register_key };
static const struct block_device_operations disk_ops = { .pr_ops = &reservation_ops };
static struct gendisk disk = { .fops = &disk_ops };
static int setup(void) { return add_disk(&disk); }
module_init(setup);
""")
            (root / "Makefile").write_text("obj-y += disk.o\n")
            (root / "config").write_text("")
            index = index_tree(root)
            build = import_build(root, root / "config", None, [], "fixture", capture_git=False)
            result = Analyzer(index, build).run()
        item = next(i for i in result["interfaces"] if i["object"] == "reservation_ops"
                    and i["operation"] == "pr_register")
        self.assertEqual(item["handler"], "register_key")
        self.assertEqual(item["family"], "block")
        self.assertTrue(any(p["api"] == "add_disk" and p["root_resolved"]
                            for p in item["registration_paths"]))


if __name__ == "__main__":
    unittest.main()

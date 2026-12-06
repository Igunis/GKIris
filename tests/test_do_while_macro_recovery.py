"""A while-like kernel macro must not hide later interface declarations."""

import hashlib
import tempfile
import unittest
from pathlib import Path

from gki_surface.analysis import Analyzer
from gki_surface.build import import_build
from gki_surface.source import index_tree, lexical_code, normalize_do_while_macros, parse_file


SOURCE = b"""\
#define for_each_vma_range(vmi, vma, end) while (next_vma(vmi, vma, end))
static void scan_vmas(void)
{
    do {
        visit();
    } for_each_vma_range(vmi, vma, end);
}
static long handle_ioctl(void *file) { return 0; }
static const struct file_operations sample_fops = {
    .unlocked_ioctl = handle_ioctl,
};
static struct miscdevice sample_device = { .fops = &sample_fops };
static int register_sample(void) { return misc_register(&sample_device); }
module_init(register_sample);
"""


class DoWhileMacroRecovery(unittest.TestCase):
    def test_later_callback_and_registration_survive_macro_do_loop(self):
        parsed = parse_file("driver.c", SOURCE)
        fops = next(obj for obj in parsed["objects"] if obj["name"] == "sample_fops")
        self.assertEqual([(field["field"], field["value"]) for field in fops["fields"]],
                         [("unlocked_ioctl", "handle_ioctl")])
        self.assertTrue(any(fn["name"] == "register_sample" for fn in parsed["functions"]))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "driver.c").write_bytes(SOURCE)
            (root / "Makefile").write_text("obj-y += driver.o\n")
            (root / "final.config").write_text("CONFIG_MODULES=y\n")
            index = index_tree(root)
            build = import_build(root, root / "final.config", None, [], "arm64", capture_git=False)
            analysis = Analyzer(index, build).run()
        candidate = next(item for item in analysis["interfaces"]
                         if item["object"] == "sample_fops" and item["operation"] == "unlocked_ioctl")
        self.assertEqual(candidate["handler"], "handle_ioctl")
        self.assertEqual(candidate["registration_state"], "CONDITIONAL")
        self.assertEqual(candidate["source"]["line"], 10)
        self.assertEqual(candidate["source"]["sha256"], hashlib.sha256(SOURCE).hexdigest())

    def test_only_do_suffix_is_normalized(self):
        other = b"if (ready) { visit(); } for_each_vma_range(vmi, vma, end);\n"
        self.assertEqual(normalize_do_while_macros(other, lexical_code(other), [False]), other)
        comment = b"/* do { visit(); } for_each_vma_range(vmi, vma, end); */\n"
        self.assertEqual(normalize_do_while_macros(comment, lexical_code(comment), [False]), comment)


if __name__ == "__main__":
    unittest.main()

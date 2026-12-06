import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from gki_surface.module_elf import ModuleElf


@unittest.skipUnless(os.environ.get("GKI_TEST_CLANG"), "Set GKI_TEST_CLANG for AArch64 ELF integration")
class ModuleElfTests(unittest.TestCase):
    def test_object_relocation_references_exact_handler(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "module.c"
            output = root / "module.o"
            source.write_text("""
struct operations { long (*open)(void); long (*close)(void); };
__attribute__((used)) static long selected(void) { return 1; }
__attribute__((used)) static long other(void) { return 2; }
const struct operations ops = { .open = selected, .close = 0 };
""")
            subprocess.run([os.environ["GKI_TEST_CLANG"], "--target=aarch64-linux-gnu",
                            "-O0", "-c", str(source), "-o", str(output)], check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            elf = ModuleElf(output)
            references = elf.object_handler_references("ops", "selected")
            self.assertEqual([row["object_offset"] for row in references], [0])
            self.assertEqual(references[0]["relocation_type"], "R_AARCH64_ABS64")
            self.assertEqual(elf.object_handler_references("ops", "other"), [])
            self.assertIsNone(elf.object_handler_references("missing", "selected"))

import os
import unittest
from pathlib import Path

from gki_surface.btf_layout import BtfLayouts


@unittest.skipUnless(os.environ.get("GKI_TEST_VMLINUX"),
                     "Set GKI_TEST_VMLINUX for same-build BTF integration")
class BtfLayoutTests(unittest.TestCase):
    def test_real_block_device_operations_layout(self):
        layouts = BtfLayouts(Path(os.environ["GKI_TEST_VMLINUX"]))
        self.assertEqual(layouts.member_offset("block_device_operations", "submit_bio", 168), 0)
        self.assertEqual(layouts.member_offset("block_device_operations", "poll_bio", 168), 8)
        self.assertEqual(layouts.member_offset("block_device_operations", "open", 168), 16)
        self.assertIsNone(layouts.member_offset("block_device_operations", "open", 0))
        self.assertIsNone(layouts.member_offset("block_device_operations", "missing_field", 168))

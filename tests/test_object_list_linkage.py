import tempfile
import unittest
from pathlib import Path

from gki_surface.linkage import _object_list_membership
from gki_surface.model import digest


class ObjectListLinkageTests(unittest.TestCase):
    def test_requires_matching_object_path_and_unchanged_metadata(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            mod = root / "snvm_spi.mod"
            order = root / "modules.order"
            mod.write_text("../exynos/snvm/snvm_spi_core.o\n")
            order.write_text("../exynos/snvm/snvm_spi.o\n")
            artifacts = {key: {"path": str(path), "kind": "file", "status": "HASHED",
                               "sha256": digest(path)} for key, path in (("mod", mod), ("order", order))}
            module = {"id": "module", "path": "snvm_spi.ko", "artifact_scope": str(root),
                      "package": None, "binary_artifacts": ["ko"]}
            lists = [{"module_path": "snvm_spi.ko", "artifact_scope": str(root),
                      "package": None, "artifact_id": "mod",
                      "members": ["../exynos/snvm/snvm_spi_core.o"]}]
            orders = [{"path": "../exynos/snvm/snvm_spi.o", "artifact_scope": str(root),
                       "package": None, "artifact_id": "order"}]
            command = {"directory": str(root / "out/common"),
                       "output": "../exynos/snvm/snvm_spi_core.o",
                       "source_sha256": "source"}
            linked = _object_list_membership(command, module, orders, lists, artifacts)
            self.assertEqual(linked["state"], "MODULE_MEMBER_COMPILE_CONTEXT")
            self.assertEqual(linked["final_symbol_linkage"], "UNKNOWN")
            self.assertIsNone(_object_list_membership({**command, "output": "../exynos/other.o"},
                                                       module, orders, lists, artifacts))
            mod.write_text("../exynos/snvm/changed.o\n")
            self.assertIsNone(_object_list_membership(command, module, orders, lists, artifacts))


if __name__ == "__main__":
    unittest.main()

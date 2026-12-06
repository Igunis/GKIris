import hashlib
import json
import os
import unittest
from pathlib import Path

from evaluation import MANUAL_REVIEW_DIR, PROJECT_ROOT
from gki_surface.public_surface import commands_for, endpoints_for
from gki_surface.source import parse_file


SOURCE = Path(os.environ.get(
    "GKI16_ROOT", PROJECT_ROOT.parent / "kernel_sources/gki16-6.12"
))
GOLD = json.loads((MANUAL_REVIEW_DIR / "gki16_surface_aggregator.json").read_text())


@unittest.skipUnless(SOURCE.is_dir(), "GKI16_ROOT source is not available")
class RealPublicSurfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parsed = []
        for relative, expected in GOLD["files"].items():
            path = SOURCE / relative
            if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise AssertionError(f"reviewed GKI source changed: {relative}")
            parsed.append(parse_file(relative, path.read_bytes()))
        cls.source, cls.uapi = parsed
        cls.index = {key: cls.source.get(key, []) + cls.uapi.get(key, [])
                     for key in set(cls.source) | set(cls.uapi)}

    def test_wrapper_helper_ioctl_commands(self):
        functions = [row for row in self.source["functions"] if row["name"] == GOLD["handler"]]
        rows = commands_for(functions, self.index)
        actual = {row["name"]: row["encoding"]["direction"] for row in rows}
        self.assertEqual(actual, GOLD["commands"])
        self.assertEqual({row["dispatch_handler"] for row in rows}, {GOLD["dispatch_handler"]})
        self.assertTrue(all(row["selector_state"] == "PROPAGATED_HANDLER_PARAMETER" for row in rows))

    def test_misc_nodename_before_registration(self):
        call = next(row for row in self.source["calls"] if row["callee"] == "misc_register")
        function = next(row for row in self.source["functions"] if row["id"] == call["owner"])
        registration = {"api": call["callee"], "path": call["path"], "line": call["line"],
            "state": "CONDITIONAL", "guard": call["guard"], "arguments": call["args"],
            "runtime_conditions": [], "origin_object": {"selectors": []},
            "owner_function": {"id": function["id"], "name": function["name"]}}
        candidate = {"object_id": "ssam_controller_fops", "selectors": [],
                     "registration_paths": [registration]}
        endpoint = endpoints_for(candidate, self.source)[0]
        self.assertEqual((endpoint["path"], endpoint["resolution"]),
                         (GOLD["device_path"], "EXACT"))


if __name__ == "__main__":
    unittest.main()

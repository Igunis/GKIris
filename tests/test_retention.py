import tempfile
import unittest
from pathlib import Path

from gki_surface.model import write_json
from gki_surface.retention import apply_cleanup, plan_cleanup


class RetentionTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "output"
        self.root.mkdir()

    def test_plan_does_not_delete_and_apply_deletes_only_named_target(self):
        target = self.root / "old" / "nested"
        target.mkdir(parents=True)
        (target / "large.bin").write_bytes(b"x" * 17)
        keep = self.root / "keep.txt"
        keep.write_text("keep")
        plan = plan_cleanup(self.root, [Path("old")])
        self.assertTrue(target.exists())
        self.assertEqual(plan["summary"]["bytes"], 17)
        plan_path = self.root / "plan.json"
        write_json(plan_path, plan)
        result = apply_cleanup(plan_path)
        self.assertEqual(result["summary"], plan["summary"])
        self.assertFalse((self.root / "old").exists())
        self.assertEqual(keep.read_text(), "keep")

    def test_changed_target_is_rejected(self):
        target = self.root / "old"
        target.mkdir()
        (target / "one").write_text("one")
        plan_path = self.root / "plan.json"
        write_json(plan_path, plan_cleanup(self.root, [target]))
        (target / "two").write_text("two")
        with self.assertRaisesRegex(ValueError, "changed"):
            apply_cleanup(plan_path)
        self.assertTrue(target.exists())

    def test_tampered_plan_cannot_repeat_a_target(self):
        target = self.root / "old"
        target.mkdir()
        (target / "one").write_text("one")
        plan = plan_cleanup(self.root, [target])
        plan["targets"].append(dict(plan["targets"][0]))
        plan_path = self.root / "plan.json"
        write_json(plan_path, plan)
        with self.assertRaisesRegex(ValueError, "repeats"):
            apply_cleanup(plan_path)
        self.assertTrue(target.exists())

    def test_root_escape_overlap_and_root_itself_are_rejected(self):
        child = self.root / "child"
        nested = child / "nested"
        nested.mkdir(parents=True)
        with self.assertRaises(ValueError):
            plan_cleanup(self.root, [self.root])
        with self.assertRaises(ValueError):
            plan_cleanup(self.root, [self.root.parent])
        with self.assertRaisesRegex(ValueError, "overlap"):
            plan_cleanup(self.root, [child, nested])
        with self.assertRaisesRegex(ValueError, "outside"):
            plan_cleanup(self.root, [child], plan_path=child / "plan.json")

    def test_symlink_is_removed_without_following_it(self):
        outside = self.root.parent / "outside"
        outside.mkdir()
        (outside / "valuable").write_text("present")
        link = self.root / "link"
        link.symlink_to(outside, target_is_directory=True)
        plan_path = self.root / "plan.json"
        write_json(plan_path, plan_cleanup(self.root, [link]))
        apply_cleanup(plan_path)
        self.assertFalse(link.exists())
        self.assertEqual((outside / "valuable").read_text(), "present")


if __name__ == "__main__":
    unittest.main()

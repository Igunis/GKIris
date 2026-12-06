"""Negative controls that keep lexical, CPP and registration claims apart."""

import unittest
from pathlib import Path

from baselines.config_filter import filter_matches
from baselines.lexical import scan


ROOT = Path(__file__).with_name("fixtures")


class ChallengeFixtureTests(unittest.TestCase):
    def test_b0_sees_dead_and_orphan_fields(self):
        result = scan(ROOT, [Path("challenge.c")])
        self.assertEqual(len(result["matches"]), 9)
        by_object = {item["object_guess"]: item for item in result["matches"]}
        self.assertIn("orphan_fops", by_object)
        self.assertIn("literal_dead_fops", by_object)
        self.assertEqual(by_object["live_fops"]["value_kind"], "NULL_SLOT")

    def test_b1_only_removes_decidable_cpp_branches(self):
        result = filter_matches(ROOT, ROOT / "final.config", [Path("challenge.c")])
        self.assertEqual({item["object_guess"] for item in result["excluded_by_simple_cpp"]},
                         {"literal_dead_fops", "disabled_fops", "module_base_fops"})
        self.assertEqual(result["unknown_cpp_matches"], 2)
        self.assertEqual({item["object_guess"] for item in result["matches"]
                          if item["cpp_state"] == "UNKNOWN"}, {"expression_fops", "bare_fops"})
        self.assertTrue(any(item["object_guess"] == "orphan_fops" for item in result["matches"]))


if __name__ == "__main__":
    unittest.main()

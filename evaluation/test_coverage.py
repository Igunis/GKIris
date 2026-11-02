"""Review-set minimums must not be satisfied by pilot or duplicate cases."""

import unittest

from evaluation.coverage import review_coverage


class CoverageTests(unittest.TestCase):
    def test_pilot_does_not_fill_minimum(self):
        result = review_coverage([{"id": "one", "family": "syscall", "split": "pilot",
                                   "source_path_status": "SYSCALL_ENTRY_FOUND"}])
        self.assertEqual(result["groups"]["syscall"]["cases"], 0)
        self.assertEqual(result["groups"]["syscall"]["missing_for_minimum"], 5)
        self.assertFalse(result["ready_for_minimum_review"])

    def test_family_aliases_and_holdout_gap(self):
        result = review_coverage([{"id": "one", "family": "anonymous_fd", "split": "development",
                                   "source_path_status": "CREATION_PATH_FOUND"}])
        group = result["groups"]["file_device_fd"]
        self.assertEqual((group["cases"], group["missing_holdout"]), (1, 1))

    def test_duplicate_case_rejected(self):
        case = {"id": "one", "family": "syscall", "split": "development",
                "source_path_status": "SYSCALL_ENTRY_FOUND"}
        with self.assertRaisesRegex(ValueError, "duplicate case id"):
            review_coverage([case, case])


if __name__ == "__main__":
    unittest.main()

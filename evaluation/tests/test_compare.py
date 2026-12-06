"""Coverage and abstention accounting for the independent comparison tool."""

import unittest

from evaluation.compare import compare


def case(case_id: str, split: str = "development") -> dict:
    return {"id": case_id, "split": split, "family": "syscall", "source_presence": "PRESENT",
            "handler_link": "SOURCE_EVIDENCED", "build_status": "PENDING_VERIFIED_BUILD",
            "source_path_status": "REGISTRATION_PATH_FOUND"}


class CompareTests(unittest.TestCase):
    def test_abstentions_and_pending_gold_do_not_inflate_accuracy(self):
        cases = [case("one"), case("two")]
        predictions = [{"id": "one", "source_presence": "PRESENT",
                        "handler_link": "UNKNOWN", "source_path_status": "NO_PATH"}]
        result = compare(cases, predictions, "development")
        source = result["axes"]["source_presence"]
        self.assertEqual((source["labeled"], source["decided"], source["correct"]), (2, 1, 1))
        self.assertEqual(source["decision_coverage"], 0.5)
        self.assertEqual(result["axes"]["handler_link"]["accuracy_among_decisions"], None)
        self.assertEqual(result["axes"]["build_status"]["unscored_gold"], 2)
        self.assertEqual(result["axes"]["source_path_status"]["incorrect"], 1)
        self.assertEqual(result["by_family"]["syscall"]["source_presence"]["abstained"], 1)

    def test_split_isolation(self):
        result = compare([case("dev"), case("hidden", "holdout")],
                         [{"id": "hidden", "source_presence": "PRESENT"}], "development")
        self.assertEqual(result["sample_size"], 1)
        self.assertEqual(result["predicted_cases"], 0)

    def test_duplicate_prediction_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate prediction"):
            compare([case("one")], [{"id": "one"}, {"id": "one"}], "development")


if __name__ == "__main__":
    unittest.main()

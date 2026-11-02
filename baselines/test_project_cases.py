"""Exact baseline matching and unscored build-path axes."""

import unittest

from baselines.project_cases import project


class ProjectCasesTests(unittest.TestCase):
    def test_b1_excluded_candidate_remains_source_candidate(self):
        baseline = {"schema": "simple-config-baseline/2", "matches": [],
                    "excluded_by_simple_cpp": [{"path": "a.c", "field": "read",
                        "handler": "read_a", "object_guess": "fops", "value_kind": "IDENTIFIER_CANDIDATE",
                        "cpp_state": "INACTIVE"}]}
        cases = [{"id": "one", "analysis_locator": {"path": "a.c", "operation": "read",
                  "handler": "read_a", "object": "fops"}}]
        prediction = project(baseline, cases)["predictions"][0]
        self.assertEqual(prediction["source_presence"], "PRESENT")
        self.assertEqual(prediction["simple_cpp_state"], "INACTIVE")
        self.assertEqual(prediction["build_status"], "UNKNOWN")

    def test_wrong_object_does_not_match(self):
        baseline = {"schema": "lexical-baseline/2", "matches": [{"path": "a.c",
            "field": "read", "handler": "read_a", "object_guess": "other"}]}
        cases = [{"id": "one", "analysis_locator": {"path": "a.c", "operation": "read",
                  "handler": "read_a", "object": "fops"}}]
        self.assertEqual(project(baseline, cases)["predictions"][0]["source_presence"], "NOT_FOUND")


if __name__ == "__main__":
    unittest.main()

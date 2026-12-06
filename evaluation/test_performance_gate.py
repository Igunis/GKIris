import unittest

from evaluation.performance_gate import run_gate


class PerformanceGateTests(unittest.TestCase):
    def test_cache_and_incremental_store_gate(self):
        result = run_gate()
        self.assertTrue(result["passed"], result)


if __name__ == "__main__":
    unittest.main()

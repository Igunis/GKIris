"""Checks for the conservative, intentionally incomplete B1 baseline."""

import tempfile
import unittest
from pathlib import Path

from baselines.config_filter import filter_matches, line_states, read_config


class ConfigFilterTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.config = self.root / ".config"
        self.config.write_text("CONFIG_ON=y\nCONFIG_MOD=m\n# CONFIG_OFF is not set\n", encoding="utf-8")

    def test_simple_guards_and_unknowns(self):
        source = self.root / "guards.c"
        source.write_text(
            "struct file_operations fops = {\n"
            "#ifdef CONFIG_OFF\n.read = dead,\n#else\n.read = live_else,\n#endif\n"
            "#ifdef CONFIG_ON\n.write = live,\n#endif\n"
            "#ifdef CONFIG_MOD\n.read = module_base_dead,\n#endif\n"
            "#ifdef CONFIG_MOD_MODULE\n.read = module_live,\n#endif\n"
            "#if IS_ENABLED(CONFIG_MOD)\n.read = unknown_expr,\n#endif\n"
            "#ifdef CONFIG_MISSING\n.read = unknown_missing,\n#endif\n"
            "};\n",
            encoding="utf-8",
        )
        result = filter_matches(self.root, self.config, [Path("guards.c")])
        self.assertEqual({m["handler"] for m in result["excluded_by_simple_cpp"]},
                         {"dead", "module_base_dead"})
        self.assertEqual({m["handler"] for m in result["matches"]},
                         {"live_else", "live", "module_live", "unknown_expr", "unknown_missing"})
        self.assertEqual(result["unknown_cpp_matches"], 2)

    def test_nested_false_dominates_unknown(self):
        source = self.root / "nested.c"
        source.write_text("#ifdef CONFIG_OFF\n#if COMPLEX(X)\n.read = impossible,\n#endif\n#endif\n",
                          encoding="utf-8")
        states = line_states(source, read_config(self.config))
        self.assertEqual(states[2]["state"], "INACTIVE")

    def test_bare_config_expression_is_not_assumed_true(self):
        source = self.root / "bare.c"
        source.write_text("#if CONFIG_ON\n.read = maybe,\n#endif\n", encoding="utf-8")
        result = filter_matches(self.root, self.config, [Path("bare.c")])
        self.assertEqual(result["matches"][0]["cpp_state"], "UNKNOWN")

    def test_elif_unknown_keeps_both_possible_branches(self):
        source = self.root / "elif.c"
        source.write_text("#if COMPLEX(X)\n.read = first,\n#elif defined(CONFIG_ON)\n.read = second,\n#else\n.read = dead,\n#endif\n",
                          encoding="utf-8")
        result = filter_matches(self.root, self.config, [Path("elif.c")])
        self.assertEqual({m["handler"] for m in result["matches"]}, {"first", "second"})
        self.assertEqual([m["handler"] for m in result["excluded_by_simple_cpp"]], ["dead"])


if __name__ == "__main__":
    unittest.main()

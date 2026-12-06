import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gki_surface.analysis import Analyzer
from gki_surface.build import ast_command, extract_ast, import_build
from gki_surface.config import Config, preprocessor_guards
from gki_surface.kbuild import Kbuild
from gki_surface.source import index_tree, parse_file

ROOT = Path(__file__).parent / "fixtures/mini"


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.config = Config({"CONFIG_Y": "y", "CONFIG_M": "m", "CONFIG_N": "n", "CONFIG_ZERO": "0"})

    def test_tristate(self):
        for expression, module, expected in [
            ("IS_ENABLED(CONFIG_Y)", False, True), ("IS_ENABLED(CONFIG_M)", False, True),
            ("IS_REACHABLE(CONFIG_M)", False, False), ("IS_REACHABLE(CONFIG_M)", True, True),
            ("IS_REACHABLE(CONFIG_M)", None, None), ("IS_BUILTIN(CONFIG_M)", False, False),
            ("IS_MODULE(CONFIG_M)", False, True), ("defined(CONFIG_M)", False, False),
            ("defined(CONFIG_M_MODULE)", False, True), ("defined(CONFIG_ZERO)", False, True),
            ("CONFIG_ZERO", False, False), ("defined(CONFIG_MISSING)", False, False),
            ("CONFIG_UNKNOWN || opaque()", False, None), ("0 && opaque", False, False),
            ("1 || opaque", False, True), ("!CONFIG_N && (2 + 3 == 5)", False, True)]:
            with self.subTest(expression=expression, module=module):
                self.assertEqual(self.config.evaluate(expression, module), expected)

    def test_incomplete_config(self):
        self.assertIsNone(Config({}, complete=False).evaluate("CONFIG_MISSING"))

    def test_include_guard_is_not_feature_guard(self):
        guards = preprocessor_guards("#ifndef TEST_HEADER_H\n#define TEST_HEADER_H\n#ifdef CONFIG_N\na\n#else\nb\n#endif\n#endif\n")
        self.assertTrue(self.config.evaluate(guards[5]))
        self.assertFalse(self.config.evaluate(guards[3]))

    def test_inactive_branches(self):
        guards = preprocessor_guards("#ifdef CONFIG_Y\na\n#elif defined(CONFIG_M)\nb\n#else\nc\n#endif\n")
        self.assertTrue(self.config.evaluate(guards[1]))
        self.assertFalse(self.config.evaluate(guards[3]))
        self.assertFalse(self.config.evaluate(guards[5]))

    def test_no_python_eval(self):
        self.assertIsNone(self.config.evaluate("__import__('os').system('false')"))


class InventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = index_tree(ROOT)
        cls.build = import_build(ROOT, ROOT / "final.config", None, [], "fixture", capture_git=False)
        cls.result = Analyzer(cls.index, cls.build).run()

    def find(self, obj, operation="unlocked_ioctl"):
        return next(i for i in self.result["interfaces"] if i["object"] == obj and i["operation"] == operation)

    def test_all_families(self):
        expected = {"file", "block", "socket", "socket_family", "procfs", "seq", "sysfs", "configfs", "sysctl", "netlink", "filesystem"}
        self.assertTrue(expected <= set(self.result["summary"]["families"]), self.result["summary"])

    def test_disabled_file_retained(self):
        item = self.find("disabled_fops")
        self.assertEqual(item["build"]["state"], "EXCLUDED")
        self.assertEqual(item["registration_state"], "INTERFACE_EXCLUDED")

    def test_misc_chain(self):
        item = self.find("demo_fops")
        self.assertTrue(any(p["api"] == "misc_register" for p in item["registration_paths"]), item)
        self.assertEqual(item["registration_state"], "CONDITIONAL")
        endpoint = next(row for row in item["public_endpoints"] if row["kind"] == "device_node")
        self.assertEqual((endpoint["path"], endpoint["resolution"]), ("/dev/demo", "EXACT"))

    def test_public_endpoint_resolution_is_explicit(self):
        proc = self.find("demo_proc", "proc_ioctl")
        endpoint = next(row for row in proc["public_endpoints"] if row["kind"] == "procfs_entry")
        self.assertEqual((endpoint["path"], endpoint["resolution"]), ("/proc/demo", "EXACT"))
        self.assertTrue(any(row["kind"] == "debugfs_entry" and
                            row.get("path") == "/sys/kernel/debug/demo"
                            for row in self.find("demo_fops")["public_endpoints"]))
        self.assertTrue(self.result["public_endpoints"])

    def test_ioctl_commands_join_case_and_uapi_definition(self):
        item = self.find("demo_fops")
        commands = {row["name"]: row for row in item["ioctl_commands"]}
        self.assertEqual(set(commands), {"DEMO_GET", "DEMO_SET"})
        self.assertEqual(commands["DEMO_GET"]["encoding"]["direction"], "READ")
        self.assertEqual(commands["DEMO_SET"]["encoding"]["data_type"], "struct demo_arg")
        self.assertEqual(commands["DEMO_SET"]["selector_state"], "HANDLER_PARAMETER")
        self.assertEqual(self.result["summary"]["ioctl_commands"], 2)

    def test_compat_inactive_retained(self):
        variants = [i for i in self.result["interfaces"] if i["object"] == "demo_fops" and i["operation"] == "compat_ioctl"]
        self.assertEqual(len(variants), 2)
        self.assertEqual({i["binding_state"] for i in variants}, {"EXCLUDED_BY_CONFIG", "NULL"})

    def test_orphan_is_unknown_not_absent(self):
        self.assertEqual(self.find("orphan_fops")["registration_state"], "UNKNOWN")

    def test_error_with_effect_not_stub(self):
        self.assertEqual(self.find("demo_fops")["stub_state"], "NOT_TRIVIAL_STUB")
        self.assertEqual(self.find("orphan_fops")["stub_state"], "SOURCE_TRIVIAL_STUB")

    def test_sysctl_stub_registration(self):
        item = self.find("controls[0]", "proc_handler")
        self.assertEqual(item["registration_state"], "KNOWN_PATHS_BLOCKED", item)
        self.assertTrue(any(p["state"] == "STUB_REGISTRATION" for p in item["registration_paths"]))

    def test_dynamic_disk_assignment(self):
        self.assertTrue(self.find("disk_ops", "ioctl")["registration_paths"])

    def test_deterministic(self):
        self.assertEqual(self.result, Analyzer(self.index, self.build).run())

    def test_kbuild_m_context(self):
        config = Config({"CONFIG_DEMO": "m"})
        state = Kbuild(ROOT).explain("interfaces.c", config)
        self.assertEqual(state["module"], True)

    def test_unknown_make_condition_is_not_enabled(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "Makefile").write_text("ifeq ($(something),yes)\nobj-y += test.o\nendif\n")
            self.assertEqual(Kbuild(root).explain("test.c", Config({}))["state"], "UNKNOWN")

    def test_proc_ioctl_not_name_only(self):
        self.assertEqual(self.find("demo_proc", "proc_ioctl")["family"], "procfs")

    def test_unrelated_ioctl_ignored(self):
        result = parse_file("test.c", b"struct unrelated { void *ioctl; }; struct unrelated x = {.ioctl = wrong};")
        self.assertEqual(result["objects"][0]["struct"], "unrelated")

    def test_bootstrap_call_survives_whole_tree_filter(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "init").mkdir()
            (root / "init/main.c").write_text("void start_kernel(void) { proc_root_init(); }\n")
            index = index_tree(root)
            self.assertEqual(index["files"][0]["status"], "PARSED")
            self.assertTrue(any(r["kind"] == "bootstrap" and r["function"] == "proc_root_init"
                                for r in index["roots"]))


class CompilerTests(unittest.TestCase):
    def test_no_commands_is_not_success(self):
        with tempfile.TemporaryDirectory() as name:
            with self.assertRaises(ValueError):
                extract_ast({"commands": []}, Path(name))

    def test_typed_dispatch_preserves_object_uncertainty(self):
        from gki_surface.semantic import call_facts
        body = {"kind": "CallExpr", "inner": [{"kind": "ImplicitCastExpr", "inner": [
            {"kind": "MemberExpr", "name": "ioctl", "inner": [
                {"kind": "ImplicitCastExpr", "type": {"qualType": "const struct proto_ops *"}, "inner": []}]}]}]}
        facts = call_facts(body)
        self.assertEqual(facts[0]["struct"], "proto_ops")
        self.assertEqual(facts[0]["field"], "ioctl")
        self.assertIsNone(facts[0]["object_expression"])

    def test_sanitize(self):
        args = ast_command({"arguments": ["clang", "-c", "a.c", "-o", "a.o", "-MF", "a.d", "-DMODULE", "-MD"]})
        self.assertNotIn("a.o", args)
        self.assertNotIn("a.d", args)
        self.assertIn("-DMODULE", args)
        self.assertIn("-fsyntax-only", args)

    def test_reject_injection(self):
        for arguments in (["sh", "-c", "touch stolen"], ["clang", "@untrusted.rsp"], ["clang", "-Xclang", "-load", "plugin.so"]):
            with self.subTest(arguments=arguments):
                with self.assertRaises(ValueError):
                    ast_command({"arguments": arguments})

    @unittest.skipUnless(os.environ.get("GKI_TEST_CLANG"), "Set GKI_TEST_CLANG to run real Clang integration")
    def test_real_clang(self):
        with tempfile.TemporaryDirectory() as name:
            output = Path(name)
            compdb = output / "compile_commands.json"
            compiler = os.environ["GKI_TEST_CLANG"]
            compdb.write_text(json.dumps([{"directory": str(ROOT.resolve()), "file": "interfaces.c",
                "arguments": [compiler, "-c", "interfaces.c", "-o", "interfaces.o"]}]))
            build = import_build(ROOT, ROOT / "final.config", compdb, [], "fixture", capture_git=False)
            ast = extract_ast(build, output / "ast")
            self.assertEqual(ast["entries"][0]["status"], "OK", ast["entries"])
            result = Analyzer(index_tree(ROOT), build, ast).run()
            item = next(i for i in result["interfaces"] if i["object"] == "demo_fops" and i["operation"] == "unlocked_ioctl")
            self.assertEqual(item["binding_state"], "CLANG_CONFIRMED", item)
            inactive = next(i for i in result["interfaces"] if i["object"] == "demo_fops" and i["operation"] == "compat_ioctl" and "EXTRA" in i["guard"] and not i["guard"].startswith("(!"))
            self.assertEqual(inactive["binding_state"], "EXCLUDED_BY_CONFIG")

    @unittest.skipUnless(os.environ.get("GKI_TEST_CLANG"), "Set GKI_TEST_CLANG to run real Clang integration")
    def test_real_clang_typed_indirect_call(self):
        from gki_surface.semantic import summarize_ast
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            source = root / "typed.c"
            ast = root / "typed.ast.json"
            source.write_text("struct proto_ops { long (*ioctl)(void); }; long run(struct proto_ops *ops) { return ops->ioctl(); }\n")
            with ast.open("w") as output:
                subprocess.run([os.environ["GKI_TEST_CLANG"], "-x", "c", "-fsyntax-only", "-Xclang", "-ast-dump=json", str(source)],
                               stdout=output, check=True)
            _, functions = summarize_ast(ast, root, "typed.c")
            calls = next(f["calls"] for f in functions if f["name"] == "run")
            self.assertTrue(any(c["kind"] == "TYPED_INDIRECT" and c["struct"] == "proto_ops" and
                                c["field"] == "ioctl" for c in calls), calls)


class CliTests(unittest.TestCase):
    def test_index_falls_back_when_process_pool_is_unavailable(self):
        expected = index_tree(ROOT, workers=1)
        with patch('gki_surface.source.ProcessPoolExecutor') as executor:
            executor.return_value.submit.side_effect = PermissionError(1, 'Operation not permitted')
            actual = index_tree(ROOT, workers=2)
        self.assertEqual(actual, expected)
        executor.return_value.shutdown.assert_called_once_with(cancel_futures=True)

    def test_index_cache_replays_identical_inventory(self):
        with tempfile.TemporaryDirectory() as name:
            cache = Path(name) / "cache.sqlite3"
            first_stats, second_stats = {}, {}
            first = index_tree(ROOT, workers=2, cache_path=cache, stats=first_stats)
            second = index_tree(ROOT, workers=2, cache_path=cache, stats=second_stats)
            self.assertEqual(first, second)
            self.assertGreater(first_stats["misses"], 0)
            self.assertEqual(second_stats["hits"], first_stats["misses"])
            self.assertEqual(second_stats["misses"], 0)

    def test_user_workflow(self):
        with tempfile.TemporaryDirectory() as name:
            out = Path(name)
            index, build, analysis, report = (out / n for n in ("index.json", "build.json", "analysis.json", "report.md"))
            for args in [
                ["index", "--source", str(ROOT), "--output", str(index), "--workers", "2", "--cache", str(out / "cache.sqlite3")],
                ["build-import", "--source", str(ROOT), "--config", str(ROOT / "final.config"), "--output", str(build)],
                ["analyze", "--index", str(index), "--build", str(build), "--output", str(analysis)],
                ["report", "--analysis", str(analysis), "--output", str(report)]]:
                completed = subprocess.run([sys.executable, "-m", "gki_surface.cli", *args],
                                           text=True, capture_output=True, timeout=45)
                self.assertEqual(completed.returncode, 0, (args, completed.stderr))
            self.assertIn("커널 인터페이스 분석 결과", report.read_text())
            result = json.loads(analysis.read_text())
            item = next(i for i in result["interfaces"] if i["handler"] == "live_ioctl")
            explanation = subprocess.run([sys.executable, "-m", "gki_surface.cli", "explain", "--analysis", str(analysis), "--id", item["id"]],
                                         text=True, capture_output=True, timeout=20)
            self.assertEqual(explanation.returncode, 0)
            self.assertEqual(json.loads(explanation.stdout)[0]["id"], item["id"])


if __name__ == "__main__":
    unittest.main()

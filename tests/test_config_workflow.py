"""Config-only generation, board selection, and end-to-end analysis."""

import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gki_surface.config_workflow import generate_config, list_configs, resolve_config
from gki_surface.candidate_status import config_state
from gki_surface.config import Config


class ConfigWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.write("Kconfig", 'mainmenu "fixture"\n')
        self.write("arch/arm64/configs/gki_defconfig", "CONFIG_FEATURE=n\n")
        self.write("arch/arm64/configs/vendor/board_GKI.config", "CONFIG_FEATURE=y\nCONFIG_DROPPED=y\n")
        self.write("arch/arm64/configs/vendor/board_consolidate.config", "CONFIG_EXTRA=y\n")
        self.write("arch/arm64/configs/vendor/soc_GKI.config", "CONFIG_SOC=y\n")
        self.write("arch/arm64/configs/vendor/device_GKI.config", "CONFIG_DEVICE=y\n")
        self.write("build.config.msm.device", ". ${ROOT_DIR}/msm-kernel/build.config.msm.soc\n")
        self.write("arch/arm64/configs/consolidate.fragment", "CONFIG_DEBUG=y\n")
        self.write("arch/arm64/configs/other_defconfig", "CONFIG_OTHER=y\n")
        self.write("Makefile", """gki_defconfig other_defconfig:
\tmkdir -p $(O)
\tcp arch/$(ARCH)/configs/$@ $(O)/.config
olddefconfig:
\tsed -i '/^CONFIG_DROPPED=y$$/d' $(O)/.config
""")

    def write(self, name, content):
        path = self.source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def test_board_gki_and_consolidate_plan(self):
        listed = list_configs(self.source)
        self.assertEqual(listed["boards"]["board"], ["consolidate", "gki"])
        self.assertIn("gki_defconfig", listed["defconfigs"])
        gki = resolve_config(self.source, board="BOARD")
        self.assertEqual(gki["target"], "gki_defconfig")
        self.assertEqual([Path(p).name for p in gki["fragments"]], ["board_GKI.config"])
        consolidated = resolve_config(self.source, board="board", variant="consolidate")
        self.assertEqual([Path(p).name for p in consolidated["fragments"]],
                         ["board_GKI.config", "consolidate.fragment", "board_consolidate.config"])
        self.assertEqual(resolve_config(self.source, defconfig="other_defconfig")["target"], "other_defconfig")
        self.assertEqual(resolve_config(self.source, board="other")["target"], "other_defconfig")
        inherited = resolve_config(self.source, board="device")
        self.assertEqual(inherited["board_layers"], ["soc", "device"])
        self.assertEqual([Path(p).name for p in inherited["fragments"]],
                         ["soc_GKI.config", "device_GKI.config"])
        with self.assertRaisesRegex(ValueError, "No gki configuration"):
            resolve_config(self.source, board="missing")
        with self.assertRaisesRegex(ValueError, "requires --board"):
            resolve_config(self.source, variant="consolidate")
        with self.assertRaisesRegex(ValueError, "Defconfig not found"):
            resolve_config(self.source, defconfig="../other_defconfig")

    def test_generation_resolves_fragment_and_records_adjustments(self):
        plan = resolve_config(self.source, board="board")
        result = generate_config(plan, self.root / "run")
        self.assertEqual(result["kind"], "final")
        self.assertEqual(result["requested_options"], 2)
        self.assertEqual(result["adjusted_options"],
                         {"CONFIG_DROPPED": {"requested": "y", "effective": None}})
        self.assertIn("CONFIG_FEATURE=y", Path(result["config"]).read_text())
        self.assertEqual(json.loads((self.root / "run/config-generation.json").read_text())["config_sha256"],
                         result["config_sha256"])

    def test_failed_kconfig_requires_explicit_fragment_fallback(self):
        plan = resolve_config(self.source, board="board")
        self.write("Makefile", "gki_defconfig:\n\t@false\n")
        with self.assertRaisesRegex(ValueError, "failed"):
            generate_config(plan, self.root / "failed")
        result = generate_config(plan, self.root / "fallback", allow_fragment_fallback=True)
        self.assertEqual(result["kind"], "fragment")
        self.assertIn("CONFIG_FEATURE=y", Path(result["config"]).read_text())
        with self.assertRaisesRegex(ValueError, "outside the source tree"):
            generate_config(plan, self.source / "output")

    def test_no_make_keeps_missing_symbols_unknown(self):
        plan = resolve_config(self.source, board="board")
        self.write("Makefile", "gki_defconfig:\n\t@false\n")
        result = generate_config(plan, self.root / "no-make", no_make=True)
        self.assertEqual(result["kind"], "fragment")
        self.assertEqual(result["method"], "fragment_merge")
        self.assertIn("CONFIG_FEATURE=y", Path(result["config"]).read_text())
        self.assertIsNone(Config.load(Path(result["config"]), complete=False).value("CONFIG_ABSENT"))

    def test_full_cli_uses_board_config_to_classify_callback(self):
        self.write("driver.c", """struct file_operations { long (*read)(void *); };
static long live(void *p) { return 1; }
#if defined(CONFIG_FEATURE)
static const struct file_operations fops = { .read = live };
#endif
""")
        output = self.root / "analysis"
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
        command = [sys.executable, "-m", "gki_surface.cli", "config-analyze",
                   "--source", str(self.source), "--board", "board", "--output-dir", str(output)]
        completed = subprocess.run(command, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        build = json.loads((output / "build.json").read_text())
        analysis = json.loads((output / "analysis.json").read_text())
        self.assertIn("설정 종류: `final`", (output / "report.md").read_text())
        self.assertEqual(build["config"]["kind"], "final")
        self.assertEqual(build["build_status"], "BUILD_NOT_VERIFIED")
        candidate = next(x for x in analysis["interfaces"] if x["handler"] == "live")
        self.assertEqual(candidate["binding_state"], "SOURCE_CANDIDATE")
        self.assertEqual(candidate["source"]["path"], "driver.c")
        with (output / "candidate-status.csv").open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), len(analysis["interfaces"]))
        self.assertEqual(next(row for row in rows if row["handler"] == "live")["source_path"], "driver.c")
        self.assertEqual({row["config_kind"] for row in rows}, {"final"})
        self.assertTrue(all(row["candidate_config_state"] == config_state(item)
                            for row, item in zip(rows, analysis["interfaces"])))
        self.assertEqual({row["candidate_id"] for row in rows}, {item["id"] for item in analysis["interfaces"]})

    def test_full_cli_no_make_marks_fragment(self):
        self.write("driver.c", """struct file_operations { long (*read)(void *); };
static long live(void *p) { return 1; }
static const struct file_operations fops = { .read = live };
""")
        self.write("Makefile", "gki_defconfig:\n\t@false\n")
        output = self.root / "no-make-analysis"
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
        completed = subprocess.run([sys.executable, "-m", "gki_surface.cli", "config-analyze",
                                    "--source", str(self.source), "--board", "board", "--no-make",
                                    "--output-dir", str(output)], env=env,
                                   capture_output=True, text=True, timeout=60)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        analysis = json.loads((output / "analysis.json").read_text())
        self.assertEqual(analysis["config_kind"], "fragment")
        self.assertIn("설정 종류: `fragment`", (output / "report.md").read_text())
        with (output / "candidate-status.csv").open(newline="") as stream:
            self.assertEqual({row["config_kind"] for row in csv.DictReader(stream)}, {"fragment"})

    def test_full_cli_combines_external_component_with_fragment_evidence(self):
        self.write("driver.c", """struct file_operations { long (*read)(void *); };
static long live(void *p) { return 1; }
static const struct file_operations fops = { .read = live };
""")
        modules = self.root / "modules"
        modules.mkdir()
        (modules / "Makefile").write_text("obj-y += vendor.o\n")
        (modules / "vendor.c").write_text("""struct file_operations { long (*write)(void *); };
static long vendor_write(void *p) { return 2; }
static const struct file_operations vendor_fops = { .write = vendor_write };
""")
        output = self.root / "combined"
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
        command = [sys.executable, "-m", "gki_surface.cli", "config-analyze",
                   "--source", str(self.source), "--board", "board", "--component", "modules", str(modules),
                   "--output-dir", str(output)]
        completed = subprocess.run(command, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        analysis = json.loads((output / "analysis.json").read_text())
        module_build = json.loads((output / "modules-build.json").read_text())
        self.assertEqual(module_build["config"]["kind"], "fragment")
        self.assertEqual({x["source"]["component"] for x in analysis["interfaces"]}, {"base", "modules"})
        self.assertEqual(analysis["build_status"], "MULTI_COMPONENT_EVIDENCE")
        self.assertEqual(analysis["component_config_kind"], {"base": "final", "modules": "fragment"})
        self.assertIn("`modules=fragment`", (output / "report.md").read_text())
        self.assertTrue((output / "report.md").is_file())
        with (output / "candidate-status.csv").open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual({row["config_kind"] for row in rows if row["source_path"].startswith("base/")}, {"final"})
        self.assertEqual({row["config_kind"] for row in rows if row["source_path"].startswith("modules/")}, {"fragment"})

    def test_candidate_config_state_uses_file_and_callback_evidence(self):
        def candidate(build="SELECTED", binding="SOURCE_CANDIDATE", reasons=()):
            return {"build": {"state": build}, "binding_state": binding, "reasons": list(reasons)}

        self.assertEqual(config_state(candidate()), "SELECTED")
        self.assertEqual(config_state(candidate("COMPILED")), "SOURCE_COMPILED")
        self.assertEqual(config_state(candidate("SELECTED", "EXCLUDED_BY_CONFIG")), "EXCLUDED_BY_CONFIG")
        self.assertEqual(config_state(candidate("EXCLUDED")), "EXCLUDED_BY_CONFIG")
        self.assertEqual(config_state(candidate("SELECTED", "NULL")), "NO_HANDLER")
        self.assertEqual(config_state(candidate("UNKNOWN")), "UNKNOWN")
        self.assertEqual(config_state(candidate("SELECTED", reasons=["GUARD_UNRESOLVED"])), "UNKNOWN")
        self.assertEqual(config_state(candidate("EXCLUDED", "SOURCE_SNAPSHOT_MISMATCH")), "UNKNOWN")


if __name__ == "__main__":
    unittest.main()

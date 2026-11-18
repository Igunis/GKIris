import json
import tempfile
import unittest
from pathlib import Path

from gki_surface.linkage import link_inventory
from gki_surface.model import SCHEMA, digest, write_json


class LinkageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "common"
        self.source.mkdir()
        self.build_path = self.root / "build.json"
        self.inventory_path = self.root / "inventory.json"
        self.analysis_path = self.root / "analysis.json"

    def documents(self, source_file, makefile, *, module_path, modname, object_output,
                  extra_modules=(), source_hash=None):
        source = self.source / source_file
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text("struct file_operations ops = { .read = handler };\n")
        make = self.source / makefile[0]
        make.parent.mkdir(parents=True, exist_ok=True)
        make.write_text(makefile[1])
        sha = source_hash or digest(source)
        write_json(self.build_path, {"schema": SCHEMA, "kind": "build",
            "source_root": str(self.source), "config": {"sha256": "config",
            "values": {"CONFIG_DEMO": "m"}, "kind": "final"}, "target": "fixture",
            "commands": [{"id": "command", "file": source_file, "source_sha256": sha,
                          "output": object_output, "module": True,
                          "arguments": ["clang", "-DMODULE", f'-DKBUILD_MODNAME="{modname}"']}],
            "artifacts": []})
        module = {"id": "module", "kind": "module", "path": module_path,
                  "build_states": ["MODULE_ORDER_MANIFEST", "BINARY_PROVIDED"],
                  "binary_artifacts": ["binary"]}
        write_json(self.inventory_path, {"schema": SCHEMA, "kind": "inventory",
            "source_root": str(self.source), "config_sha256": "config", "target": "fixture",
            "summary": {"valid": True}, "artifacts": [{"id": "binary", "status": "HASHED"}],
            "components": [module, *extra_modules]})
        write_json(self.analysis_path, {"schema": SCHEMA, "kind": "analysis",
            "source_root": str(self.source), "config_sha256": "config", "source_digest": "tree",
            "interfaces": [{"id": "interface", "object": "ops", "operation": "read",
                            "handler": "handler", "source": {"path": source_file, "sha256": digest(source)},
                            "binding_state": "SOURCE_CANDIDATE", "registration_state": "UNKNOWN"}]})

    def test_composite_module_links_with_kbuild_and_binary_evidence(self):
        self.documents("drivers/net/can/dev/skb.c",
                       ("drivers/net/can/dev/Makefile",
                        "obj-$(CONFIG_DEMO) += can-dev.o\ncan-dev-y += skb.o\n"),
                       module_path="drivers/net/can/dev/can-dev.ko", modname="can_dev",
                       object_output="drivers/net/can/dev/skb.o")
        result = link_inventory(self.build_path, self.inventory_path, self.analysis_path)
        self.assertEqual(result["summary"]["module_membership_confirmed"], 1)
        member = result["translation_units"][0]
        self.assertEqual(member["module_id"], "module")
        self.assertEqual([row["line"] for row in member["kbuild_evidence"]], [1, 2])
        self.assertEqual(result["interface_links"][0]["module_id"], "module")
        self.assertEqual(result["interface_links"][0]["final_symbol_linkage"], "UNKNOWN")

    def test_missing_kbuild_membership_stays_unknown(self):
        self.documents("drivers/net/can/dev/skb.c",
                       ("drivers/net/can/dev/Makefile", "obj-$(CONFIG_DEMO) += can-dev.o\n"),
                       module_path="drivers/net/can/dev/can-dev.ko", modname="can_dev",
                       object_output="drivers/net/can/dev/skb.o")
        result = link_inventory(self.build_path, self.inventory_path, self.analysis_path)
        self.assertEqual(result["summary"]["module_membership_unknown"], 1)
        self.assertNotIn("module_id", result["translation_units"][0])
        self.assertIsNone(result["interface_links"][0]["module_id"])

    def test_ambiguous_module_artifacts_stay_unknown(self):
        second = {"id": "other", "kind": "module", "path": "elsewhere/can-dev.ko",
                  "build_states": ["MODULE_ORDER_MANIFEST", "BINARY_PROVIDED"],
                  "binary_artifacts": ["binary"]}
        self.documents("drivers/net/can/dev/skb.c",
                       ("drivers/net/can/dev/Makefile",
                        "obj-$(CONFIG_DEMO) += can-dev.o\ncan-dev-y += skb.o\n"),
                       module_path="drivers/net/can/dev/can-dev.ko", modname="can_dev",
                       object_output="drivers/net/can/dev/skb.o", extra_modules=(second,))
        result = link_inventory(self.build_path, self.inventory_path, self.analysis_path)
        self.assertEqual(result["translation_units"][0]["reason"], "MODULE_ARTIFACT_NOT_UNIQUE")

    def test_attested_builtin_handler_requires_current_system_map_hash(self):
        self.documents("drivers/demo.c", ("drivers/Makefile", "obj-y += demo.o\n"),
                       module_path="drivers/demo.ko", modname="demo",
                       object_output="drivers/demo.o")
        config, compdb, system_map = (self.root / name for name in
                                      (".config", "compile_commands.json", "System.map"))
        config.write_text("CONFIG_DEMO=y\n")
        compdb.write_text("[]\n")
        system_map.write_text("ffffffc008000100 t handler\n")
        build = json.loads(self.build_path.read_text())
        build["commands"][0]["module"] = False
        build["config"].update({"path": str(config), "sha256": digest(config)})
        build["compile_database"] = {"path": str(compdb), "sha256": digest(compdb)}
        build["artifacts"] = [{"path": str(system_map), "sha256": digest(system_map),
                               "exists": True}]
        write_json(self.build_path, build)
        inventory = json.loads(self.inventory_path.read_text())
        inventory["config_sha256"] = digest(config)
        inventory["artifacts"].append({"id": "map", "path": str(system_map),
                                       "sha256": digest(system_map), "status": "HASHED"})
        write_json(self.inventory_path, inventory)
        analysis = json.loads(self.analysis_path.read_text())
        analysis["config_sha256"] = digest(config)
        write_json(self.analysis_path, analysis)
        evidence_path = self.root / "build-evidence.json"
        write_json(evidence_path, {"format": "gki-surface/ast-merge-build-evidence",
            "version": 1, "source_root": str(self.source), "target": "fixture",
            "invocation": {"exit_code": 0},
            "config": {"path": str(config), "sha256": digest(config)},
            "compile_database": {"path": str(compdb), "sha256": digest(compdb)},
            "artifacts": [{"path": str(system_map), "sha256": digest(system_map)}]})
        linked = link_inventory(self.build_path, self.inventory_path, self.analysis_path,
                                evidence_path)
        self.assertEqual(linked["interface_links"][0]["build_status"], "BUILTIN_LINKED")
        self.assertEqual(linked["summary"]["builtin_handler_symbols_in_attested_build"], 1)
        system_map.write_text("ffffffc008000100 t other\n")
        with self.assertRaisesRegex(ValueError, "System.map hash"):
            link_inventory(self.build_path, self.inventory_path, self.analysis_path,
                           evidence_path)

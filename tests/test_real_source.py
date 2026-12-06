"""Manually reviewed source anchors for the pinned android14-6.1 common tree."""
import hashlib
import os
import unittest
from pathlib import Path

from gki_surface.source import parse_file
from gki_surface.analysis import Analyzer
from gki_surface.config import Config
from gki_surface.kbuild import Kbuild


ROOT = Path(os.environ.get(
    "GKI_COMMON_ROOT",
    Path(__file__).resolve().parents[2] / "environ/android-kernel-gki/common",
)).resolve()


@unittest.skipUnless(ROOT.is_dir(), "GKI common source is not installed")
class ReviewedGkiExamples(unittest.TestCase):
    def parsed(self, relative):
        return parse_file(relative, (ROOT / relative).read_bytes())

    def test_binder_misc_and_ioctl(self):
        parsed = self.parsed("drivers/android/binder.c")
        fops = next(o for o in parsed["objects"] if o["name"] == "binder_fops")
        self.assertEqual(fops["struct"], "file_operations")
        self.assertEqual(next(f["value"] for f in fops["fields"] if f["field"] == "unlocked_ioctl"), "binder_ioctl")
        self.assertTrue(any(c["callee"] == "misc_register" and "miscdev" in c["args"][0] for c in parsed["calls"]))
        self.assertTrue(any(r.get("function") == "binder_init" for r in parsed["roots"]))

    def test_eventfd_created_from_syscall(self):
        parsed = self.parsed("fs/eventfd.c")
        self.assertTrue(any(c["callee"] == "anon_inode_getfile" and "eventfd_fops" in c["args"][1] for c in parsed["calls"]))
        self.assertTrue(any(r.get("function") == "sys_eventfd2" for r in parsed["roots"]))

    def test_syscall_macro_owns_body_calls(self):
        parsed = self.parsed("fs/open.c")
        functions = {f["name"]: f for f in parsed["functions"]}
        self.assertIn("sys_open", functions)
        self.assertIn("compat_sys_open", functions)
        self.assertTrue(any(c["callee"] == "do_sys_open" and c["owner"] == functions["sys_open"]["id"]
                            for c in parsed["calls"]))

    def test_block_native_and_compat(self):
        parsed = self.parsed("block/fops.c")
        obj = next(o for o in parsed["objects"] if o["name"] == "def_blk_fops")
        fields = {f["field"]: f["value"] for f in obj["fields"]}
        self.assertEqual(fields["unlocked_ioctl"], "blkdev_ioctl")
        self.assertEqual(fields["compat_ioctl"], "compat_blkdev_ioctl")

    def test_special_block_inode_creates_conditional_vfs_fops_path(self):
        files = ("fs/inode.c", "block/fops.c", "fs/no-block.c")
        parsed = {name: self.parsed(name) for name in files}
        index = {"source_root": str(ROOT), "source_digest": "reviewed-special-inode-subset",
                 "objects": [obj for name in files for obj in parsed[name]["objects"]],
                 "functions": [fn for name in files for fn in parsed[name]["functions"]],
                 "calls": [call for name in files for call in parsed[name]["calls"]],
                 "roots": [root for name in files for root in parsed[name]["roots"]],
                 "assignments": [a for name in files for a in parsed[name]["assignments"]],
                 "includes": [], "files": [{"path": name,
                     "sha256": hashlib.sha256((ROOT / name).read_bytes()).hexdigest(),
                     "status": "PARSED"} for name in files],
                 "diagnostics": [], "limitations": []}
        build = {"source_root": str(ROOT), "config": {"values": {"CONFIG_BLOCK": "y"},
                 "kind": "final", "sha256": "review-final"},
                 "commands": [{"id": name, "file": name,
                               "source_sha256": hashlib.sha256((ROOT / name).read_bytes()).hexdigest(),
                               "output": name[:-2] + ".o", "module": False}
                              for name in files[:2]],
                 "build_status": "ARTIFACTS_PROVIDED"}
        result = Analyzer(index, build).run()
        for operation in ("read_iter", "unlocked_ioctl"):
            item = next(i for i in result["interfaces"] if i["object"] == "def_blk_fops"
                        and i["source"]["path"] == "block/fops.c" and i["operation"] == operation)
            paths = [p for p in item["registration_paths"] if p["api"] == "init_special_inode"]
            self.assertEqual(item["registration_state"], "CONDITIONAL")
            self.assertEqual(len(paths), 1)
            self.assertTrue(paths[0]["source_entry_resolved"])
            self.assertFalse(paths[0]["root_resolved"])
            self.assertIn("S_ISBLK(mode)", paths[0]["guard"])
            self.assertIn("INODE_OPENED", paths[0]["runtime_conditions"])
        alternate = next(i for i in result["interfaces"] if i["object"] == "def_blk_fops"
                         and i["source"]["path"] == "fs/no-block.c" and i["operation"] == "open")
        self.assertFalse(any(p["api"] == "init_special_inode" for p in alternate["registration_paths"]))

        no_block = {**build, "config": {"values": {"CONFIG_BLOCK": "n"},
                                        "kind": "final", "sha256": "review-no-block"},
                    "commands": [build["commands"][0],
                                 {"id": "fs/no-block.c", "file": "fs/no-block.c",
                                  "source_sha256": hashlib.sha256((ROOT / "fs/no-block.c").read_bytes()).hexdigest(),
                                  "output": "fs/no-block.o", "module": False}]}
        excluded_result = Analyzer(index, no_block).run()
        fallback = next(i for i in excluded_result["interfaces"] if i["object"] == "def_blk_fops"
                        and i["source"]["path"] == "fs/no-block.c" and i["operation"] == "open")
        self.assertTrue(any(p["api"] == "init_special_inode" for p in fallback["registration_paths"]))
        normal = next(i for i in excluded_result["interfaces"] if i["object"] == "def_blk_fops"
                      and i["source"]["path"] == "block/fops.c" and i["operation"] == "read_iter")
        self.assertFalse(any(p["api"] == "init_special_inode" for p in normal["registration_paths"]))

    def test_ramdisk_submit_bio_is_a_block_interface(self):
        relative = "drivers/block/brd.c"
        data = (ROOT / relative).read_bytes()
        parsed = parse_file(relative, data)
        index = {"source_root": str(ROOT), "source_digest": "reviewed-block-subset",
                 "objects": parsed["objects"], "functions": parsed["functions"],
                 "calls": parsed["calls"], "roots": parsed["roots"],
                 "assignments": parsed["assignments"], "includes": [],
                 "files": [{"path": relative, "sha256": hashlib.sha256(data).hexdigest(),
                            "status": "PARSED"}], "diagnostics": [], "limitations": []}
        build = {"source_root": str(ROOT), "config": {"values": {"CONFIG_BLK_DEV_RAM": "y"},
                 "kind": "fragment", "sha256": "review-fragment"}, "commands": [],
                 "build_status": "BUILD_NOT_VERIFIED"}
        result = Analyzer(index, build).run()
        item = next(i for i in result["interfaces"] if i["object"] == "brd_fops"
                    and i["operation"] == "submit_bio")
        self.assertEqual(item["handler"], "brd_submit_bio")
        self.assertEqual(item["family"], "block")
        self.assertTrue(any(p["api"] == "add_disk" and p["root_resolved"]
                            for p in item["registration_paths"]))

    def test_usb_accessory_instance_registration_path(self):
        relative = "drivers/usb/gadget/function/f_accessory.c"
        data = (ROOT / relative).read_bytes()
        parsed = parse_file(relative, data)
        self.assertTrue(any(r["kind"] == "usb_function_instance" and
                            r["function"] == "acc_alloc_inst" for r in parsed["roots"]))
        index = {"source_root": str(ROOT), "source_digest": "reviewed-accessory-subset",
                 "objects": parsed["objects"], "functions": parsed["functions"],
                 "calls": parsed["calls"], "roots": parsed["roots"],
                 "assignments": parsed["assignments"], "includes": [],
                 "files": [{"path": relative, "sha256": hashlib.sha256(data).hexdigest(),
                            "status": "PARSED"}], "diagnostics": [], "limitations": []}
        build = {"source_root": str(ROOT), "config": {"values": {"CONFIG_USB_F_ACC": "y"},
                 "kind": "fragment", "sha256": "review-fragment"}, "commands": [],
                 "build_status": "BUILD_NOT_VERIFIED"}
        result = Analyzer(index, build).run()
        item = next(i for i in result["interfaces"] if i["object"] == "acc_fops"
                    and i["operation"] == "unlocked_ioctl")
        self.assertEqual(item["handler"], "acc_ioctl")
        paths = [p for p in item["registration_paths"] if p["api"] == "misc_register"
                 and p["root_resolved"]]
        self.assertTrue(paths)
        self.assertIn("USB_FUNCTION_INSTANCE_REQUESTED", paths[0]["runtime_conditions"])

    def test_audit_netlink_callbacks_follow_pernet_registration(self):
        relative = "kernel/audit.c"
        data = (ROOT / relative).read_bytes()
        parsed = parse_file(relative, data)
        pernet = next(o for o in parsed["objects"] if o["struct"] == "pernet_operations"
                      and any(f["field"] == "init" and f["value"] == "audit_net_init"
                              for f in o["fields"]))
        self.assertEqual(pernet["name"], "audit_net_ops")
        index = {"source_root": str(ROOT), "source_digest": "reviewed-audit-subset",
                 "objects": parsed["objects"], "functions": parsed["functions"],
                 "calls": parsed["calls"], "roots": parsed["roots"],
                 "assignments": parsed["assignments"], "includes": [],
                 "files": [{"path": relative, "sha256": hashlib.sha256(data).hexdigest(),
                            "status": "PARSED"}], "diagnostics": [], "limitations": []}
        build = {"source_root": str(ROOT), "config": {"values": {"CONFIG_AUDIT": "y", "CONFIG_NET": "y"},
                 "kind": "fragment", "sha256": "review-fragment"}, "commands": [],
                 "build_status": "BUILD_NOT_VERIFIED"}
        result = Analyzer(index, build).run()
        expected = {"input": "audit_receive", "bind": "audit_multicast_bind",
                    "unbind": "audit_multicast_unbind"}
        for operation, handler in expected.items():
            item = next(i for i in result["interfaces"] if i["object"] == "cfg"
                        and i["operation"] == operation and i["handler"] == handler)
            self.assertTrue(any(p["api"] == "netlink_kernel_create" and p["root_resolved"]
                                for p in item["registration_paths"]))

    def test_kernel_sysctl_base_follows_bootstrap_registration(self):
        selected = ["init/main.c", "fs/proc/root.c", "fs/proc/proc_sysctl.c", "kernel/sysctl.c",
                    "fs/proc/internal.h", "include/linux/proc_fs.h", "include/linux/sysctl.h"]
        index = {"source_root": str(ROOT), "source_digest": "reviewed-sysctl-subset",
                 "objects": [], "functions": [], "calls": [], "roots": [], "assignments": [],
                 "includes": [], "files": [], "diagnostics": [], "limitations": []}
        for relative in selected:
            data = (ROOT / relative).read_bytes()
            parsed = parse_file(relative, data)
            for key in ("objects", "functions", "calls", "roots", "assignments", "diagnostics"):
                index[key].extend(parsed[key])
            index["files"].append({"path": relative, "sha256": hashlib.sha256(data).hexdigest(),
                                   "status": "PARSED"})
        self.assertTrue(any(r["kind"] == "bootstrap" and r["function"] == "proc_root_init"
                            for r in index["roots"]))
        self.assertTrue(any(o["name"] == "kernel_base_table" and o["fields"][0]["value"] == "kern_table"
                            for o in index["objects"]))
        build = {"source_root": str(ROOT), "config": {"values": {"CONFIG_SYSCTL": "y",
                 "CONFIG_PROC_SYSCTL": "y", "CONFIG_MAGIC_SYSRQ": "y", "CONFIG_PROC_FS": "y"},
                 "kind": "fragment", "sha256": "review-fragment"}, "commands": [],
                 "build_status": "BUILD_NOT_VERIFIED"}
        result = Analyzer(index, build).run()
        for handler in ("proc_taint", "sysrq_sysctl_handler", "sysctl_max_threads"):
            item = next(i for i in result["interfaces"] if i["handler"] == handler
                        and i["operation"] == "proc_handler")
            self.assertTrue(any(p["api"] == "__register_sysctl_base" and p["root_resolved"]
                                and "BOOT_INIT_SEQUENCE" in p["runtime_conditions"]
                                for p in item["registration_paths"]))

    def test_proc_single_show(self):
        parsed = self.parsed("fs/proc/cmdline.c")
        obj = next(o for o in parsed["objects"] if o["origin"] == "modeled_registration")
        self.assertEqual(obj["fields"][0]["value"], "cmdline_proc_show")
        self.assertTrue(any(c.get("modeled_object_id") == obj["id"] for c in parsed["calls"]))

    def test_netlink_ops_table(self):
        parsed = self.parsed("net/netlink/genetlink.c")
        items = [o for o in parsed["objects"] if o["base_name"] == "genl_ctrl_ops"]
        self.assertEqual(len(items), 2)
        self.assertTrue(any(f["field"] == "doit" and f["value"] == "ctrl_getfamily"
                            for item in items for f in item["fields"]))
        family = next(o for o in parsed["objects"] if o["name"] == "genl_ctrl" and o["struct"] == "genl_family")
        self.assertTrue(any(f["field"] == "ops" and f["value"] == "genl_ctrl_ops" for f in family["fields"]))

    def test_socket_creation_to_file_ops(self):
        parsed = self.parsed("net/socket.c")
        self.assertTrue(any(o["name"] == "socket_file_ops" and o["struct"] == "file_operations"
                            for o in parsed["objects"]))
        self.assertTrue(any(c["callee"] == "alloc_file_pseudo" and
                            "socket_file_ops" in c["args"][4] for c in parsed["calls"]))

    def test_sysctl_registration(self):
        parsed = self.parsed("kernel/panic.c")
        self.assertTrue(any(o["base_name"] == "kern_panic_table" and o["struct"] == "ctl_table"
                            for o in parsed["objects"]))
        self.assertTrue(any(c["callee"] == "register_sysctl_init" for c in parsed["calls"]))

    def test_real_excluded_source(self):
        parsed = self.parsed("drivers/char/nvram.c")
        self.assertTrue(any(o["name"] == "nvram_misc_fops" for o in parsed["objects"]))
        state = Kbuild(ROOT).explain("drivers/char/nvram.c", Config({"CONFIG_NVRAM": "n"}, complete=False))
        self.assertEqual(state["state"], "EXCLUDED")
        self.assertIn("CONFIG_NVRAM", state["guard"])

    def test_end_to_end_reviewed_paths(self):
        selected = ["drivers/android/binder.c", "fs/eventfd.c", "fs/proc/cmdline.c"]
        index = {"source_root": str(ROOT.resolve()), "source_digest": "reviewed-subset",
                 "objects": [], "functions": [], "calls": [], "roots": [], "assignments": [],
                 "includes": [], "files": [], "diagnostics": [], "limitations": []}
        for relative in selected:
            data = (ROOT / relative).read_bytes()
            parsed = parse_file(relative, data)
            for key in ("objects", "functions", "calls", "roots", "assignments", "diagnostics"):
                index[key].extend(parsed[key])
            index["files"].append({"path": relative, "sha256": hashlib.sha256(data).hexdigest(), "status": "PARSED"})
        build = {"source_root": str(ROOT.resolve()), "config": {"values": {
            "CONFIG_ANDROID_BINDER_IPC": "y", "CONFIG_EVENTFD": "y", "CONFIG_PROC_FS": "y"},
            "kind": "fragment", "sha256": "review-fragment"}, "commands": [], "build_status": "BUILD_NOT_VERIFIED"}
        result = Analyzer(index, build).run()
        for obj, handler, api in [
            ("binder_fops", "binder_ioctl", "misc_register"),
            ("eventfd_fops", "eventfd_read", "anon_inode_getfile"),
            (None, "cmdline_proc_show", "proc_create_single")]:
            item = next(i for i in result["interfaces"] if i["handler"] == handler and
                        (obj is None or i["object"] == obj))
            self.assertTrue(any(p["api"] == api and p["root_resolved"] for p in item["registration_paths"]),
                            (handler, item["registration_paths"]))

    def test_reviewed_netlink_and_configfs_paths(self):
        selected = ["net/netlink/genetlink.c", "drivers/usb/gadget/configfs.c"]
        index = {"source_root": str(ROOT.resolve()), "source_digest": "reviewed-subset",
                 "objects": [], "functions": [], "calls": [], "roots": [], "assignments": [],
                 "includes": [], "files": [], "diagnostics": [], "limitations": []}
        for relative in selected:
            data = (ROOT / relative).read_bytes()
            parsed = parse_file(relative, data)
            for key in ("objects", "functions", "calls", "roots", "assignments", "diagnostics"):
                index[key].extend(parsed[key])
            index["files"].append({"path": relative, "sha256": hashlib.sha256(data).hexdigest(), "status": "PARSED"})
        build = {"source_root": str(ROOT.resolve()), "config": {"values": {
            "CONFIG_USB_CONFIGFS": "y", "CONFIG_CONFIGFS_FS": "y", "CONFIG_NET": "y"},
            "kind": "fragment", "sha256": "review-fragment"}, "commands": [], "build_status": "BUILD_NOT_VERIFIED"}
        result = Analyzer(index, build).run()
        for handler, api in [("ctrl_getfamily", "genl_register_family"),
                             ("gadgets_make", "configfs_register_subsystem")]:
            item = next(i for i in result["interfaces"] if i["handler"] == handler)
            self.assertTrue(any(p["api"] == api and p["root_resolved"] for p in item["registration_paths"]),
                            (handler, item["registration_paths"]))

    def test_reviewed_socket_and_sysfs_paths(self):
        selected = ["net/socket.c", "net/ipv4/af_inet.c", "drivers/base/core.c"]
        index = {"source_root": str(ROOT.resolve()), "source_digest": "reviewed-subset",
                 "objects": [], "functions": [], "calls": [], "roots": [], "assignments": [],
                 "includes": [], "files": [], "diagnostics": [], "limitations": []}
        for relative in selected:
            data = (ROOT / relative).read_bytes()
            parsed = parse_file(relative, data)
            for key in ("objects", "functions", "calls", "roots", "assignments", "diagnostics"):
                index[key].extend(parsed[key])
            index["files"].append({"path": relative, "sha256": hashlib.sha256(data).hexdigest(), "status": "PARSED"})
        build = {"source_root": str(ROOT.resolve()), "config": {"values": {
            "CONFIG_NET": "y", "CONFIG_INET": "y", "CONFIG_SYSFS": "y"},
            "kind": "fragment", "sha256": "review-fragment"}, "commands": [], "build_status": "BUILD_NOT_VERIFIED"}
        result = Analyzer(index, build).run()
        for obj, operation, api in [("socket_file_ops", "unlocked_ioctl", "alloc_file_pseudo"),
                                    ("inet_stream_ops", "connect", "inet_register_protosw"),
                                    ("dev_attr_uevent", "show", "device_create_file")]:
            item = next(i for i in result["interfaces"] if i["object"] == obj and i["operation"] == operation)
            self.assertTrue(any(p["api"] == api for p in item["registration_paths"]),
                            (obj, item["registration_paths"]))

    def test_reviewed_block_and_protocol_paths(self):
        selected = ["drivers/block/loop.c", "net/ipv4/af_inet.c", "net/ipv4/tcp_ipv4.c"]
        index = {"source_root": str(ROOT.resolve()), "source_digest": "reviewed-subset",
                 "objects": [], "functions": [], "calls": [], "roots": [], "assignments": [],
                 "includes": [], "files": [], "diagnostics": [], "limitations": []}
        for relative in selected:
            data = (ROOT / relative).read_bytes()
            parsed = parse_file(relative, data)
            for key in ("objects", "functions", "calls", "roots", "assignments", "diagnostics"):
                index[key].extend(parsed[key])
            index["files"].append({"path": relative, "sha256": hashlib.sha256(data).hexdigest(), "status": "PARSED"})
        build = {"source_root": str(ROOT.resolve()), "config": {"values": {
            "CONFIG_BLK_DEV_LOOP": "m", "CONFIG_BLOCK": "y", "CONFIG_NET": "y", "CONFIG_INET": "y"},
            "kind": "fragment", "sha256": "review-fragment"}, "commands": [], "build_status": "BUILD_NOT_VERIFIED"}
        result = Analyzer(index, build).run()
        for obj, operation, api in [("lo_fops", "ioctl", "add_disk"),
                                    ("tcp_prot", "sendmsg", "proto_register")]:
            item = next(i for i in result["interfaces"] if i["object"] == obj and i["operation"] == operation)
            self.assertTrue(any(p["api"] == api and p["root_resolved"] for p in item["registration_paths"]),
                            (obj, item["registration_paths"]))

    def test_real_module_misc_registration(self):
        relative = "drivers/input/misc/uinput.c"
        data = (ROOT / relative).read_bytes()
        parsed = parse_file(relative, data)
        index = {"source_root": str(ROOT.resolve()), "source_digest": "reviewed-subset",
                 "objects": parsed["objects"], "functions": parsed["functions"],
                 "calls": parsed["calls"], "roots": parsed["roots"],
                 "assignments": parsed["assignments"], "includes": [],
                 "files": [{"path": relative, "sha256": hashlib.sha256(data).hexdigest(), "status": "PARSED"}],
                 "diagnostics": parsed["diagnostics"], "limitations": []}
        build = {"source_root": str(ROOT.resolve()), "config": {"values": {"CONFIG_INPUT_UINPUT": "m"},
                 "kind": "fragment", "sha256": "review-fragment"}, "commands": [], "build_status": "BUILD_NOT_VERIFIED"}
        result = Analyzer(index, build).run()
        item = next(i for i in result["interfaces"] if i["object"] == "uinput_fops" and i["operation"] == "unlocked_ioctl")
        self.assertTrue(any(p["api"] == "misc_register" and p["root_resolved"] for p in item["registration_paths"]))


if __name__ == "__main__":
    unittest.main()

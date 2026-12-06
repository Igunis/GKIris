import unittest
import tempfile
from pathlib import Path

from gki_surface.public_surface import commands_for, endpoints_for
from gki_surface.source import index_tree, parse_file


class IoctlDispatchTests(unittest.TestCase):
    def test_command_parameter_is_followed_through_direct_helper(self):
        parsed = parse_file("driver.c", b"""
#define DEMO_CMD _IOWR('D', 7, struct demo_arg)
static long dispatch(void *ctx, unsigned int request, unsigned long arg) {
    switch (request) { case DEMO_CMD: return 0; default: return -1; }
}
static long ioctl_entry(void *file, unsigned int cmd, unsigned long arg) {
    return dispatch(file, cmd, arg);
}
""")
        handler = [row for row in parsed["functions"] if row["name"] == "ioctl_entry"]
        commands = commands_for(handler, parsed)
        self.assertEqual(len(commands), 1)
        self.assertEqual(commands[0]["name"], "DEMO_CMD")
        self.assertEqual(commands[0]["dispatch_handler"], "dispatch")
        self.assertEqual(commands[0]["selector_state"], "PROPAGATED_HANDLER_PARAMETER")
        self.assertEqual(commands[0]["via"][0]["function"], "dispatch")

    def test_unrelated_helper_switch_is_not_joined(self):
        parsed = parse_file("driver.c", b"""
static int helper(int mode) { switch (mode) { case 9: return 1; } return 0; }
static long ioctl_entry(void *file, unsigned int cmd, unsigned long arg) {
    return helper(3);
}
""")
        handler = [row for row in parsed["functions"] if row["name"] == "ioctl_entry"]
        self.assertEqual(commands_for(handler, parsed), [])

    def test_ioctl_macro_alias_chain_is_preserved(self):
        parsed = parse_file("driver.c", b"""
#define DEMO_BASE _IOR('D', 8, unsigned long)
#define DEMO_ALIAS DEMO_BASE
static long ioctl_entry(void *file, unsigned int cmd, unsigned long arg) {
    switch (cmd) { case DEMO_ALIAS: return 0; default: return -1; }
}
""")
        handler = [row for row in parsed["functions"] if row["name"] == "ioctl_entry"]
        command = commands_for(handler, parsed)[0]
        self.assertEqual(command["encoding"]["direction"], "READ")
        self.assertEqual([row["name"] for row in command["definition_chain"]],
                         ["DEMO_ALIAS", "DEMO_BASE"])

    def test_misc_nodename_assignment_produces_nested_device_path(self):
        candidate = {"object_id": "fops", "selectors": [], "registration_paths": [{
            "api": "misc_register", "path": "driver.c", "line": 20, "state": "CONDITIONAL",
            "guard": "1", "arguments": ["&ctx->misc"], "runtime_conditions": [],
            "origin_object": {"selectors": []},
            "owner_function": {"id": "probe", "name": "probe"}}]}
        index = {"assignments": [
            {"owner": "probe", "path": "driver.c", "line": 10, "offset": 10,
             "left": "ctx->misc.name", "right": '"fallback"', "guard": "1"},
            {"owner": "probe", "path": "driver.c", "line": 11, "offset": 11,
             "left": "ctx->misc.nodename", "right": '"surface/aggregator"', "guard": "1"}]}
        endpoint = endpoints_for(candidate, index)[0]
        self.assertEqual(endpoint["path"], "/dev/surface/aggregator")
        self.assertEqual(endpoint["resolution"], "EXACT")
        self.assertEqual(endpoint["name_evidence"]["member"], "nodename")

    def test_ioctl_only_header_does_not_expand_unrelated_source_inventory(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "uapi.h").write_text("""
struct unrelated_large_table { int field; };
static struct unrelated_large_table tables[] = { { .field = 1 } };
#define DEMO_CMD _IOW('D', 9, struct unrelated_large_table)
""")
            index = index_tree(root)
        self.assertEqual(index["objects"], [])
        self.assertEqual([row["name"] for row in index["ioctl_definitions"]], ["DEMO_CMD"])
        self.assertEqual(index["files"][0]["status"], "PARSED")


if __name__ == "__main__":
    unittest.main()

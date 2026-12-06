"""Clang may omit a file when a top-level declaration returns from a header."""
import json
import tempfile
import unittest
from pathlib import Path

from gki_surface.semantic import summarize_ast


class SemanticLocationTests(unittest.TestCase):
    def test_main_translation_unit_after_header_without_file_field(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            header_text = "struct file_operations { void (*unlocked_ioctl)(void); };\nstatic struct file_operations prior;\n"
            source_text = '#include "prior.h"\n' + '/* padding */ ' * 20 + \
                'static struct file_operations target = { .unlocked_ioctl = handler };\n'
            header = root / "prior.h"
            header.write_text(header_text)
            (root / "unit.c").write_text(source_text)
            ast = root / "ast.json"
            ast.write_text(json.dumps({"inner": [
                {"kind": "RecordDecl", "name": "file_operations", "loc": {"file": str(header)},
                 "inner": [{"kind": "FieldDecl", "name": "unlocked_ioctl"}]},
                {"kind": "VarDecl", "name": "prior",
                 "loc": {"file": str(header), "offset": header_text.index("prior"), "line": 2},
                 "type": {"qualType": "struct file_operations"},
                 "inner": [{"kind": "InitListExpr", "inner": [{"kind": "ImplicitValueInitExpr"}]}]},
                {"kind": "VarDecl", "name": "target",
                 "loc": {"offset": source_text.index("target"), "line": 2},
                 "type": {"qualType": "struct file_operations"},
                 "inner": [{"kind": "InitListExpr", "inner": [{"kind": "DeclRefExpr",
                            "referencedDecl": {"name": "handler"}}]}]}
            ]}))
            facts, _ = summarize_ast(ast, root, "unit.c")
            self.assertEqual([(row["name"], row["path"]) for row in facts],
                             [("prior", "prior.h"), ("target", "unit.c")])
            self.assertEqual(facts[1]["bindings"], {"unlocked_ioctl": "handler"})


if __name__ == "__main__":
    unittest.main()

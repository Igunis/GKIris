"""Keep forced-header provenance checks linear without unrelated path lookups."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gki_surface.ast_merge import clang_forced_header_paths


class ForcedHeaderTraceScalingTests(unittest.TestCase):
    def test_ordinary_include_markers_do_not_add_filesystem_resolutions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            source = root / 'unit.c'
            header = root / 'forced.h'
            trace = root / 'trace.txt'
            prefix = (f'# 1 "{source}"\n# 1 "<built-in>" 1\n'
                      '#include "forced.h" /* clang -E -dI */\n'
                      f'# 1 "{header}" 1\n# 1 "<built-in>" 2\n'
                      f'# 1 "{source}" 2\n')
            original_resolve = Path.resolve
            counts = []
            for size in (16, 512):
                calls = []
                def resolve(path, *args, **kwargs):
                    calls.append(path)
                    return original_resolve(path, *args, **kwargs)
                trace.write_text(prefix + (f'# 1 "{root}/ordinary.h" 1\n'
                                          f'# 2 "{source}" 2\n') * size)
                with patch.object(Path, 'resolve', resolve):
                    result = list(clang_forced_header_paths(trace, root, source))
                self.assertEqual(result, [(('-include', 'forced.h'), header)])
                counts.append(len(calls))
            self.assertEqual(counts[0], counts[1])
            self.assertLessEqual(counts[1], 4)

    def test_tail_is_still_validated_after_primary_source_return(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            source = root / 'unit.c'
            trace = root / 'trace.txt'
            prefix = f'# 1 "{source}"\n# 1 "<built-in>" 1\n# 1 "{source}" 2\n'
            for tail in ('# 1 "bad\\q.h" 1\n',
                         '# 1 "<built-in>" 2\n#include "late.h" /* clang -E -dI */\n'):
                with self.subTest(tail=tail):
                    trace.write_text(prefix + tail)
                    with self.assertRaises(ValueError):
                        list(clang_forced_header_paths(trace, root, source))

import contextlib
import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gki_surface.cli import main
from gki_surface.build import import_build
from gki_surface.inventory import inventory, module_path
from gki_surface.model import SCHEMA, digest, read_json, write_json


class InventoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.build = {"schema": SCHEMA, "kind": "build", "source_root": str(self.root),
                      "config": {"sha256": "config"}, "target": "test", "artifacts": [],
                      "commands": [{"id": "cmd", "file": "driver.c", "module": True,
                                    "source_sha256": "source", "output": "driver.o"}]}

    def artifact(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def archive(self, name, members):
        path = self.root / name
        with tarfile.open(path, "w:gz") as output:
            for name, data in members:
                row = tarfile.TarInfo(name)
                row.size = len(data)
                output.addfile(row, io.BytesIO(data))
        return path

    def test_module_evidence_does_not_imply_deployment_or_interface(self):
        self.artifact('drivers/foo.ko', b'binary')
        self.artifact('modules.order', b'drivers/foo.ko\n')
        self.artifact('modules.builtin', b'drivers/builtin.ko\n')
        result = inventory(self.build, [self.root], origin='GKI')
        modules = {c['path']: c for c in result['components'] if c['kind'] == 'module'}
        self.assertEqual(modules['drivers/foo.ko']['build_states'], ['BINARY_PROVIDED', 'MODULE_ORDER_MANIFEST'])
        self.assertEqual(modules['drivers/builtin.ko']['binary_artifacts'], [])
        self.assertEqual(result['summary']['translation_units'], 1)
        self.assertEqual(result['summary']['modules'], 2)
        for component in result['components']:
            self.assertEqual(component['load_state'], 'UNKNOWN')
            self.assertEqual(component['deployment_state'], 'UNKNOWN')
            self.assertEqual(component['interface_state'], 'NOT_EVALUATED')
        self.assertTrue(result['summary']['valid'])
        self.assertIsNone(result['summary']['build_snapshot_matches'])

    def test_archive_lists_and_compressed_modules_match_without_extraction(self):
        path = self.archive('modules.tar.gz', [('lib/modules/6.1/modules.order', b'kernel/drivers/a.ko\n'),
            ('lib/modules/6.1/kernel/drivers/a.ko.xz', b'compressed module'),
            ('lib/modules/6.1/modules.builtin', b'kernel/drivers/b.ko\n')])
        result = inventory(self.build, [self.root])
        modules = [c for c in result['components'] if c['kind'] == 'module']
        item = next(c for c in modules if c['path'] == 'drivers/a.ko')
        self.assertEqual(item['kernel_release'], '6.1')
        self.assertEqual(item['package'], str(path))
        self.assertEqual(item['build_states'], ['BINARY_PROVIDED', 'MODULE_ORDER_MANIFEST'])
        self.assertFalse((self.root / 'lib').exists())
        self.assertEqual(len(result['artifacts']), 4)

    def test_object_order_is_recorded_without_inventing_a_module(self):
        self.artifact('modules.order', b'drivers/foo.o\ndrivers/bar.ko\n')
        result = inventory(self.build, [self.root])
        self.assertTrue(result['summary']['valid'])
        self.assertEqual(result['summary']['object_order_entries'], 1)
        self.assertEqual(result['object_order_entries'][0]['path'], 'drivers/foo.o')
        self.assertEqual([item['path'] for item in result['components'] if item['kind'] == 'module'],
                         ['drivers/bar.ko'])

    def test_build_relative_object_order_keeps_unresolved_cwd(self):
        self.artifact('modules.order', b'../exynos/drivers/foo.o\n')
        result = inventory(self.build, [self.root])
        self.assertTrue(result['summary']['valid'])
        self.assertEqual(result['object_order_entries'][0]['path'], '../exynos/drivers/foo.o')
        self.assertEqual(result['object_order_entries'][0]['path_resolution'], 'BUILD_CWD_REQUIRED')
        self.assertEqual(result['summary']['modules'], 0)

    def test_module_object_list_is_evidence_without_binary_inference(self):
        self.artifact('snvm_spi.mod', b'../exynos/snvm_spi_core.o\n')
        result = inventory(self.build, [self.root])
        self.assertTrue(result['summary']['valid'])
        self.assertEqual(result['summary']['modules'], 0)
        self.assertEqual(result['module_object_lists'][0]['module_path'], 'snvm_spi.ko')
        self.assertEqual(result['module_object_lists'][0]['members'], ['../exynos/snvm_spi_core.o'])

    def test_packages_and_releases_are_not_merged(self):
        self.archive('a.tar.gz', [('lib/modules/6.1/modules.builtin', b'kernel/drivers/a.ko\n'),
                                  ('lib/modules/6.2/modules.order', b'kernel/drivers/a.ko\n')])
        self.archive('b.tar.gz', [('lib/modules/6.1/modules.order', b'kernel/drivers/a.ko\n')])
        result = inventory(self.build, [self.root])
        self.assertEqual(result['summary']['modules'], 3)
        self.assertEqual(result['diagnostics'], [])

    def test_conflicting_and_invalid_metadata_are_reported(self):
        self.artifact('modules.order', b'drivers/a.ko\n../escape.ko\nnot-a-module\n')
        self.artifact('modules.builtin', b'drivers/a.ko\n')
        result = inventory(self.build, [self.root])
        self.assertEqual([d['reason'] for d in result['diagnostics']].count('INVALID_MODULE_METADATA'), 2)
        self.assertIn('CONFLICTING_MODULE_METADATA', [d['reason'] for d in result['diagnostics']])
        self.assertFalse(result['summary']['valid'])

    def test_stale_build_artifact_is_reported(self):
        path = self.artifact('vmlinux', b'original')
        self.build['artifacts'] = [{'path': str(path), 'sha256': digest(path), 'size': path.stat().st_size, 'exists': True}]
        self.assertTrue(inventory(self.build)['summary']['build_snapshot_matches'])
        path.write_bytes(b'changed')
        result = inventory(self.build)
        self.assertFalse(result['summary']['build_snapshot_matches'])
        self.assertEqual(result['artifacts'][0]['build_snapshot_state'], 'MISMATCH')
        self.assertEqual(result['diagnostics'][0]['reason'], 'BUILD_ARTIFACT_MISMATCH')

    def test_artifact_roles_preserve_same_named_files_in_different_packages(self):
        config = self.artifact('.config', b'')
        kernel = self.artifact('kernel-dist/snvm_spi.ko', b'kernel')
        standalone = self.artifact('snvm-dist/snvm_spi.ko', b'standalone')
        build = import_build(self.root, config, None, [], 'fixture', capture_git=False,
                             artifact_roles=[('kernel-dist', kernel), ('snvm-dist', standalone)])
        result = inventory(build)
        roles = {row['path']: row['artifact_role'] for row in result['artifacts']}
        self.assertEqual(roles[str(kernel)], 'kernel-dist')
        self.assertEqual(roles[str(standalone)], 'snvm-dist')
        self.assertNotEqual(result['artifacts'][0]['sha256'], result['artifacts'][1]['sha256'])

    def test_symlink_files_directories_and_archive_links_are_listed_not_followed(self):
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / 'hidden.ko').write_bytes(b'not supplied')
        provided = self.root / 'provided'
        provided.mkdir()
        (provided / 'linkdir').symlink_to(outside, target_is_directory=True)
        (provided / 'link.ko').symlink_to(outside / 'hidden.ko')
        with tarfile.open(provided / 'links.tar', 'w') as archive:
            row = tarfile.TarInfo('escape.ko')
            row.type = tarfile.SYMTYPE
            row.linkname = str(outside / 'hidden.ko')
            archive.addfile(row)
        result = inventory(self.build, [provided])
        self.assertEqual(result['summary']['modules'], 0)
        self.assertEqual([a['status'] for a in result['artifacts']].count('NOT_FOLLOWED'), 2)
        self.assertEqual([a['status'] for a in result['artifacts']].count('NOT_READ'), 1)

    def test_missing_and_damaged_artifacts_mark_incomplete(self):
        self.build['artifacts'] = [{'path': str(self.root / 'missing')}]
        self.artifact('broken.tar.gz', b'not a tar archive')
        result = inventory(self.build, [self.root])
        self.assertFalse(result['summary']['artifact_read_complete'])
        self.assertEqual({d['reason'] for d in result['diagnostics']}, {'ARTIFACT_UNAVAILABLE', 'ARTIFACT_READ_ERROR'})

    def test_oversized_metadata_is_not_read(self):
        self.artifact('modules.order', b'drivers/a.ko\n')
        with patch('gki_surface.inventory.METADATA_LIMIT', 5):
            result = inventory(self.build, [self.root])
        self.assertFalse(result['summary']['artifact_read_complete'])
        self.assertEqual(result['summary']['modules'], 0)

    def test_oversized_local_module_object_list_is_not_read(self):
        self.artifact('driver.mod', b'driver.o\n')
        with patch('gki_surface.inventory.METADATA_LIMIT', 5):
            result = inventory(self.build, [self.root])
        self.assertFalse(result['summary']['artifact_read_complete'])
        self.assertEqual(result['summary']['module_object_lists'], 0)

    def test_unsafe_paths_rejected(self):
        for name in ('../bad.ko', '/bad.ko', 'drivers/../../bad.ko'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                module_path(name)
        self.assertEqual(module_path('./lib/modules/6.1/kernel/drivers/a.ko.zst'), 'drivers/a.ko')

    def test_cli_preserves_report_and_returns_nonzero_for_incomplete_input(self):
        self.build['artifacts'] = [{'path': str(self.root / 'missing')}]
        build_path, output = self.root / 'build.json', self.root / 'inventory.json'
        write_json(build_path, self.build)
        with contextlib.redirect_stdout(io.StringIO()):
            code = main(['inventory', '--build', str(build_path), '--output', str(output)])
        self.assertEqual(code, 2)
        self.assertFalse(read_json(output, 'inventory')['summary']['valid'])


if __name__ == '__main__':
    unittest.main()

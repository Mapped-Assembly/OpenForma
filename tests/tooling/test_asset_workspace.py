"""Regression tests for stable asset identities and non-destructive revisions."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from forma_core import asset_workspace as workspace


class AssetWorkspaceTests(unittest.TestCase):
    """Check allocation through both packaged and portable entry points."""

    def test_default_root_and_portable_copy(self) -> None:
        """Installed and standalone helpers share the exact same policy."""
        self.assertEqual(Path('/forma-workspace'), workspace.DEFAULT_WORKSPACE)
        root = Path(__file__).resolve().parents[2]
        self.assertEqual(Path(workspace.__file__).read_bytes(),
                         (root / '.agents/skills/forma-hardware/scripts/create_project.py').read_bytes())

    def test_versions_preserve_identity_and_original_bytes(self) -> None:
        """Numeric ordering continues beyond v9 and retains existing evidence."""
        with TemporaryDirectory() as root:
            v0 = workspace.create_asset_directory(root, asset_id='robot-arm')
            self.assertEqual(Path(root) / 'assets' / 'robot-arm' / 'v0', v0)
            source = v0 / 'scene.json'
            source.write_text('{"original": true}')
            for number in range(1, 12):
                target = workspace.next_asset_version('robot-arm', root)
                self.assertEqual(v0.parent / f'v{number}', target)
                self.assertEqual([], list(target.iterdir()))
            self.assertEqual('{"original": true}', source.read_text())
            with self.assertRaises(FileExistsError):
                workspace.create_asset_directory(root, asset_id='robot-arm')

    def test_concurrent_iterations_have_unique_paths(self) -> None:
        """Two agents cannot reserve the same version."""
        with TemporaryDirectory() as root:
            workspace.create_asset_directory(root, asset_id='shared')
            with ThreadPoolExecutor(max_workers=8) as pool:
                versions = list(pool.map(lambda _: workspace.next_asset_version('shared', root), range(24)))
            self.assertEqual({f'v{i}' for i in range(1, 25)}, {p.name for p in versions})

    def test_invalid_ids_missing_projects_and_symlinks_fail(self) -> None:
        """Reject path escapes and implicit legacy migrations."""
        with TemporaryDirectory() as root:
            for identity in ('', '..', '../escape', '/absolute', 'a/b', 'a\\b'):
                with self.assertRaises(ValueError):
                    workspace.create_asset_directory(root, asset_id=identity)
            with self.assertRaises(ValueError):
                workspace.next_asset_version('missing', root)
            (Path(root) / 'assets' / 'legacy').mkdir()
            with self.assertRaises(ValueError):
                workspace.next_asset_version('legacy', root)
            (Path(root) / 'assets' / 'linked').symlink_to(Path(root) / 'assets' / 'legacy', target_is_directory=True)
            with self.assertRaises(ValueError):
                workspace.create_asset_directory(root, asset_id='linked')
            v0 = workspace.create_asset_directory(root, asset_id='safe')
            (v0.parent / 'v1').symlink_to(v0, target_is_directory=True)
            with self.assertRaises(ValueError):
                workspace.next_asset_version('safe', root)

    def test_assets_have_independent_version_sequences(self) -> None:
        """Iterating one asset cannot advance another asset's version."""
        with TemporaryDirectory() as root:
            first = workspace.create_asset_directory(root, asset_id='arm')
            second = workspace.create_asset_directory(root, asset_id='tray')
            self.assertEqual('v0', first.name)
            self.assertEqual('v0', second.name)
            self.assertEqual(first.parent / 'v1', workspace.next_asset_version('arm', root))
            self.assertEqual(second.parent / 'v1', workspace.next_asset_version('tray', root))

    def test_assets_namespace_cannot_redirect_to_another_directory(self) -> None:
        """The fixed assets segment cannot be replaced with a symbolic link."""
        with TemporaryDirectory() as root, TemporaryDirectory() as outside:
            (Path(root) / 'assets').symlink_to(outside, target_is_directory=True)
            with self.assertRaises(ValueError):
                workspace.create_asset_directory(root, asset_id='arm')
            self.assertEqual([], list(Path(outside).iterdir()))

    def test_permission_failure_does_not_fall_back(self) -> None:
        """Report unwritable storage instead of moving artifacts elsewhere."""
        with patch.object(Path, 'mkdir', side_effect=PermissionError('denied')):
            with self.assertRaises(PermissionError):
                workspace.create_asset_directory()

    def test_cli_requires_identity_for_iteration(self) -> None:
        """A revision request cannot silently create another project."""
        with self.assertRaises(SystemExit) as result:
            workspace.main(['--next'])
        self.assertEqual(2, result.exception.code)


if __name__ == '__main__':
    unittest.main()

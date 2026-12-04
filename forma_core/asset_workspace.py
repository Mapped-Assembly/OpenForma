"""Allocate versioned assets without overwriting earlier work.

Reuses the allocator established on codex/project-asset-versions. Local authoring
uses these reservations; failed runs retain their number and never overwrite a version.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
from uuid import uuid4

DEFAULT_WORKSPACE = Path('/forma-workspace')
_ASSET_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z')
_VERSION = re.compile(r'v(0|[1-9][0-9]*)\Z')


def _asset_path(workspace: str | Path | None, asset_id: str) -> Path:
    """Resolve a safe asset directory under the configured workspace."""
    if not _ASSET_ID.fullmatch(asset_id):
        raise ValueError('asset_id must contain only letters, digits, hyphens or underscores (1–128 characters).')
    root = Path(workspace) if workspace is not None else DEFAULT_WORKSPACE
    root = root.expanduser().resolve()
    root = root / 'assets'
    if root.is_symlink():
        raise ValueError('The assets directory must not be a symbolic link.')
    root.mkdir(parents=True, exist_ok=True)
    asset = root / asset_id
    if asset.is_symlink():
        raise ValueError('Asset directories must not be symbolic links.')
    return asset


def create_asset_directory(
    workspace: str | Path | None = None, *, asset_id: str | None = None,
) -> Path:
    """Initialize a new asset at v0; reject reuse of an existing identity."""
    asset = _asset_path(workspace, asset_id if asset_id is not None else str(uuid4()))
    asset.mkdir(exist_ok=False)
    version = asset / 'v0'
    version.mkdir()
    return version


def next_asset_version(asset_id: str, workspace: str | Path | None = None) -> Path:
    """Atomically reserve the next empty version, retaining all previous assets.

    The caller authors or copies its required inputs into the returned directory.
    Failed runs retain their allocated number; numbers are never overwritten.
    """
    asset = _asset_path(workspace, asset_id)
    if not asset.is_dir():
        raise ValueError(f'Unknown asset: {asset_id}; initialize it first.')
    while True:
        numbers: list[int] = []
        for entry in asset.iterdir():
            match = _VERSION.fullmatch(entry.name)
            if match:
                if entry.is_symlink() or not entry.is_dir():
                    raise ValueError(f'Invalid version directory: {entry}')
                numbers.append(int(match.group(1)))
        if 0 not in numbers:
            raise ValueError(f'Asset {asset_id} has no v0; migration must be explicit.')
        version = asset / f'v{max(numbers) + 1}'
        try:
            version.mkdir()
        except FileExistsError:
            continue
        return version


def main(argv: list[str] | None = None) -> int:
    """Print the allocated directory for a new asset or an explicit iteration."""
    parser = argparse.ArgumentParser(description='Allocate /forma-workspace/assets/<asset-id>/vN assets')
    parser.add_argument('--workspace', help='Workspace root override; assets/ is appended (default /forma-workspace)')
    parser.add_argument('--asset-id', help='New identity, or existing identity with --next')
    parser.add_argument('--next', action='store_true', help='Allocate the next version of an existing asset')
    args = parser.parse_args(argv)
    if args.next and not args.asset_id:
        parser.error('--next requires --asset-id')
    try:
        path = (next_asset_version(args.asset_id, args.workspace) if args.next
                else create_asset_directory(args.workspace, asset_id=args.asset_id))
    except (OSError, ValueError) as exc:
        parser.exit(2, f'{parser.prog}: {exc}\n')
    print(path)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())


"""Describe and publish immutable workspace assets before the matching PyPI package."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from urllib.request import urlopen


def digest(path: Path) -> str:
    """Hash an artifact without reading the entire native bundle into memory."""
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def manifest(archive: Path, version: str) -> dict[str, str | int]:
    """Bind one public package version to its exact tested archive."""
    return {'schema': 1, 'protocol': '1', 'platform': 'linux-x86_64', 'python': '3.12',
            'openforma_version': version, 'sha256': digest(archive),
            'url': f'https://github.com/Mapped-Assembly/OpenForma/releases/download/openforma-v{version}/{archive.name}'}


def publish(paths: list[Path], tag: str) -> None:
    """Upload absent assets, accept identical retries, and refuse replacement of published bytes."""
    assets = json.loads(subprocess.check_output(['gh', 'release', 'view', tag, '--json', 'assets'], text=True))['assets']
    names = {asset['name'] for asset in assets}
    for path in paths:
        if path.name in names:
            with tempfile.TemporaryDirectory() as temporary:
                subprocess.run(['gh', 'release', 'download', tag, '--pattern', path.name, '--dir', temporary], check=True)
                if digest(Path(temporary) / path.name) != digest(path):
                    raise ValueError('Published asset differs; use a new release version: ' + path.name)
        else:
            subprocess.run(['gh', 'release', 'upload', tag, str(path)], check=True)
    # Check the public manifest URL before unblocking PyPI publication.
    with urlopen(f'https://github.com/Mapped-Assembly/OpenForma/releases/download/{tag}/workspace.json', timeout=60) as response:
        public = response.read()
    if public != next(path for path in paths if path.name == 'workspace.json').read_bytes():
        raise ValueError('Public workspace manifest differs from the tested release')


def main() -> None:
    """Create a checksum manifest during validation or publish already-tested release artifacts."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    target = args.archive.parent / 'workspace.json'
    if args.publish:
        if json.loads(target.read_text()) != manifest(args.archive, args.version):
            raise ValueError('Downloaded artifacts do not match the tested manifest')
        publish([args.archive, target], 'openforma-v' + args.version)
    else:
        target.write_text(json.dumps(manifest(args.archive, args.version), indent=2) + '\n')


if __name__ == '__main__':
    main()

"""Download immutable workspace components without changing the caller's Python environment."""
from __future__ import annotations

from .workspace_platform import lock_file, executable
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import sys
import tarfile
import tempfile
from typing import Any
from urllib.parse import urlsplit
from urllib.request import urlopen

from ._version import __version__

PLATFORM = 'windows-x86_64' if os.name == 'nt' else 'linux-x86_64'
MANIFEST_NAME = 'workspace-windows-x86_64.json' if os.name == 'nt' else 'workspace.json'
DEFAULT_MANIFEST = f'https://github.com/Mapped-Assembly/OpenForma/releases/download/openforma-v{__version__}/{MANIFEST_NAME}'


def fetch(url: str) -> Any:
    """Open HTTPS distribution resources or explicitly selected local test files."""
    if urlsplit(url).scheme not in {'https', 'file'}:
        raise ValueError('Component URLs must use HTTPS (or file:// for a local distribution)')
    response = urlopen(url, timeout=60)
    if urlsplit(response.url).scheme not in {'https', 'file'}:
        response.close()
        raise ValueError('Insecure component redirect')
    return response


def validate(value: Any) -> dict[str, Any]:
    """Require an exact archive checksum and supported binary/environment contract."""
    if not isinstance(value, dict) or value.get('schema') != 1 or value.get('protocol') != '1':
        raise ValueError('Unsupported component manifest')
    if value.get('platform') != PLATFORM or platform.system() not in {'Linux', 'Windows'} or platform.machine().lower() not in {'x86_64', 'amd64'}:
        raise ValueError('Workspace components require Linux/WSL2 or Windows x86_64')
    if value.get('python') != f'{sys.version_info.major}.{sys.version_info.minor}':
        raise ValueError('Use Python ' + str(value.get('python')) + ' for this workspace distribution')
    if not re.fullmatch('[0-9a-f]{64}', str(value.get('sha256', ''))) or not isinstance(value.get('url'), str):
        raise ValueError('Component manifest requires an archive URL and SHA-256 checksum')
    return value


def atomic_json(path: Path, value: dict[str, Any]) -> None:
    """Replace completed metadata atomically, leaving existing pins intact on failure."""
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2) + '\n')
    temporary.replace(path)


def install(workspace: Path, manifest_url: str | None = None) -> Path:
    """Select once per workspace, verify/extract once per checksum, then reuse offline."""
    metadata = workspace / '.forma'
    metadata.mkdir(parents=True, exist_ok=True)
    cache = Path(os.environ.get('FORMA_COMPONENT_CACHE', Path.home() / '.cache/forma/components')).resolve()
    cache.mkdir(parents=True, exist_ok=True)
    with (metadata / 'components.lock').open('a+') as lock:
        lock_file(lock)
        pin = metadata / 'components.json'
        if pin.exists():
            selected = validate(json.loads(pin.read_text()))
            if manifest_url and manifest_url != selected.get('manifest_url'):
                raise ValueError('Workspace components are pinned; use a new workspace to select another distribution')
        else:
            source = manifest_url or DEFAULT_MANIFEST
            with fetch(source) as response:
                selected = validate(json.loads(response.read(1024 * 1024)))
            selected = {**selected, 'manifest_url': source}
        destination = cache / selected['sha256']
        # Different workspaces share one content-addressed install safely.
        with (cache / (selected['sha256'] + '.lock')).open('a+') as cache_lock:
            lock_file(cache_lock)
            receipt = destination / 'verified.json'
            if destination.exists():
                if not receipt.is_file() or json.loads(receipt.read_text()) != selected['sha256']:
                    raise ValueError('Incomplete component cache; preserve it for inspection and select a new cache directory')
            else:
                with tempfile.TemporaryDirectory(prefix='.download-', dir=cache) as temporary:
                    staging = Path(temporary)
                    archive = staging / 'components.tar.gz'
                    digest = hashlib.sha256()
                    print('Downloading Forma workspace components...', file=sys.stderr)
                    with fetch(selected['url']) as response, archive.open('wb') as output:
                        while chunk := response.read(1024 * 1024):
                            digest.update(chunk)
                            output.write(chunk)
                    if digest.hexdigest() != selected['sha256']:
                        raise ValueError('Component archive checksum mismatch; nothing was installed')
                    unpacked = staging / 'unpacked'
                    with tarfile.open(archive, 'r:gz') as package:
                        for member in package.getmembers():
                            parts = Path(member.name).parts
                            if not parts or parts[0] != 'forma-demo' or '..' in parts or any(':' in part or '\\' in part for part in parts) or not (member.isfile() or member.isdir()):
                                raise ValueError('Unsafe component archive member: ' + member.name)
                        package.extractall(unpacked, filter='data')
                    bundle = unpacked / 'forma-demo'
                    bundled = json.loads((bundle / 'manifest.json').read_text())
                    if bundled.get('protocol') != '1' or bundled.get('workspace_launcher', {}).get('python') != selected['python']:
                        raise ValueError('Archive does not match component manifest')
                    for name in ('run-forma.py', 'bin/' + executable('forma-service'), 'ui/index.html'):
                        if not (bundle / name).is_file():
                            raise ValueError('Incomplete component archive: ' + name)
                    (bundle / 'verified.json').write_text(json.dumps(selected['sha256']))
                    shutil.move(str(bundle), destination)
            if not pin.exists():
                atomic_json(pin, selected)
        return destination

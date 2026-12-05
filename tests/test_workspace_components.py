"""Distribution integrity, offline pinning and unsafe-archive regression checks."""
from __future__ import annotations
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from forma_core.components import install, DEFAULT_MANIFEST, PLATFORM, MANIFEST_NAME
from forma_core._version import __version__


class ComponentTests(unittest.TestCase):
    """Use real archive bytes and local download streams without native dependencies."""

    def setUp(self) -> None:
        """Create isolated distribution/cache/workspace locations."""
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.env = patch.dict(os.environ, {'FORMA_COMPONENT_CACHE': str(self.root/'cache')})
        self.env.start()
        self.machine = patch('platform.machine', return_value='x86_64')
        self.machine.start()

    def tearDown(self) -> None:
        """Discard isolated metadata and restore the caller environment."""
        self.machine.stop()
        self.env.stop()
        self.temp.cleanup()

    def manifest(self, unsafe: bool = False, bad_hash: bool = False) -> Path:
        """Build a complete minimal archive, optionally containing an escape attempt."""
        archive = self.root/'bundle.tar.gz'
        version = f'{sys.version_info.major}.{sys.version_info.minor}'
        files = {'manifest.json': json.dumps({'protocol':'1','workspace_launcher':{'python':version}}),
                 'run-forma.py':'', ('bin/forma-service.exe' if os.name=='nt' else 'bin/forma-service'):'', 'ui/index.html':''}
        if unsafe:
            files['../../escaped'] = 'bad'
        with tarfile.open(archive,'w:gz') as package:
            for name, value in files.items():
                data=value.encode();info=tarfile.TarInfo('forma-demo/'+name);info.size=len(data)
                package.addfile(info,io.BytesIO(data))
        manifest=self.root/'workspace.json'
        manifest.write_text(json.dumps({'schema':1,'protocol':'1','platform':PLATFORM,'python':version,
            'url':archive.as_uri(),'sha256':'0'*64 if bad_hash else hashlib.sha256(archive.read_bytes()).hexdigest()}))
        return manifest

    def test_default_manifest_matches_this_package_release(self) -> None:
        """Each package version resolves components from its own OpenForma release."""
        self.assertEqual(DEFAULT_MANIFEST, f'https://github.com/Mapped-Assembly/OpenForma/releases/download/openforma-v{__version__}/{MANIFEST_NAME}')

    def test_install_then_reuse_offline_and_reject_reselection(self) -> None:
        """Pinned successful installation survives unavailable distribution resources."""
        manifest=self.manifest();workspace=self.root/'project with spaces'
        bundle=install(workspace,manifest.as_uri())
        manifest.unlink();(self.root/'bundle.tar.gz').unlink()
        self.assertEqual(install(workspace),bundle)
        self.assertTrue((bundle/'ui/index.html').exists())
        with self.assertRaisesRegex(ValueError,'pinned'):
            install(workspace,'https://example.org/other.json')

    def test_checksum_failure_does_not_pin_or_activate(self) -> None:
        """Failed download validation never creates an active selection."""
        workspace=self.root/'project'
        with self.assertRaisesRegex(ValueError,'checksum'):
            install(workspace,self.manifest(bad_hash=True).as_uri())
        self.assertFalse((workspace/'.forma/components.json').exists())
        self.assertEqual(list((self.root/'cache').glob('.download-*')),[])

    def test_traversal_rejected_without_extraction(self) -> None:
        """Even an archive with a matching checksum cannot escape its extraction root."""
        with self.assertRaisesRegex(ValueError,'Unsafe'):
            install(self.root/'project',self.manifest(unsafe=True).as_uri())
        self.assertFalse((self.root/'escaped').exists())


if __name__ == '__main__':
    unittest.main()

"""Packaged, passive motion discovery and agent instructions for Forma workspaces."""
from __future__ import annotations

from importlib.resources import files
import json
import platform
from pathlib import Path
from typing import Any

MARKER = '<!-- forma-native-motion-guidance -->'


def motion_instructions() -> str:
    """Read the agent guidance shipped in the wheel, without a source checkout."""
    return files('forma_core').joinpath('workspace-motion.md').read_text(encoding='utf-8')


def install_agent_guidance(workspace: Path) -> Path:
    """Add discoverable guidance once, preserving any existing user instructions."""
    workspace.mkdir(parents=True, exist_ok=True)
    path = workspace / 'AGENTS.md'
    existing = path.read_text(encoding='utf-8') if path.exists() else ''
    if MARKER not in existing:
        with path.open('a', encoding='utf-8') as stream:
            stream.write('\n\n' + MARKER + '\n' + motion_instructions() + '\n')
    return path


def discover_motion(workspace: Path, bundle: Path | None) -> dict[str, Any]:
    """Describe this installed configuration; never probe, start or claim a runtime."""
    manifest: dict[str, Any] = {}
    if bundle and (bundle / 'manifest.json').is_file():
        manifest = json.loads((bundle / 'manifest.json').read_text(encoding='utf-8'))
    required = ('run-agent-demo.py', 'scripts/agent-demo.mjs', 'samples/articulated-agent/machine.json',
                'samples/articulated-agent/workflow.json')
    available = bool(bundle and manifest.get('agent_demo') and all((bundle / name).is_file() for name in required))
    status = 'unsupported_platform' if platform.system() != 'Linux' else 'available' if available else 'missing_components'
    command = ['forma', 'motion-example', '--workspace', str(workspace), '--once', '--no-browser']
    return {
        'version': 1,
        'native_motion': {'owner': 'OpenForma MachineRuntime', 'supported': True,
                          'workspace_attachment': 'not_configured',
                          'reason': 'The generic workspace launcher is passive and does not attach a machine package.'},
        'scene_commands': {'purpose': 'authored layout and publication', 'articulated_animation': False},
        'example': {'status': status, 'scope': 'isolated virtual example; does not modify the current scene',
                    'command': command if status == 'available' else None,
                    'next_step': ('Run the example command explicitly.' if status == 'available' else
                                  'Use the Linux x86_64 bundle in Linux/WSL2; the installed motion example is not supported on native Windows.' if status == 'unsupported_platform' else
                                  'Upgrade OpenForma to a release containing motion support, then run forma start --workspace NEW_PATH. Existing workspaces retain their component pin; this older or incomplete bundle cannot run the example. Do not substitute per-link scene edits.'),
                    'machine_package': str(bundle / required[2]) if status == 'available' and bundle else None,
                    'workflow': str(bundle / required[3]) if status == 'available' and bundle else None},
        'custom_attachment': {'status': 'not_configured', 'automatic_attachment_supported': False,
                              'required': ['declarative machine package', 'native control host', 'explicit CAD joint bindings', 'passive runtime observer', 'owner adapter for detach/rebind']},
        'evidence': {'feedback': 'simulated for the example, never measured',
                     'required': ['native action receipt', 'observed axis feedback', 'telemetry-driven CAD-body motion', 'unchanged authored transforms during execution'],
                     'contact_physics_proven': False},
        'instructions': motion_instructions(),
    }

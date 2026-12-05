"""Public workspace commands with pinned component installation and agent onboarding."""
from __future__ import annotations

import argparse
from collections.abc import Sequence
import json
import os
from pathlib import Path
import subprocess
import sys
from .workspace_platform import environment_python, executable, handoff


def main(argv: Sequence[str] | None = None) -> None:
    """Install or open a workspace, inspect it, or connect its existing MCP adapter."""
    parser = argparse.ArgumentParser(prog='forma', description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('start', 'status', 'install', 'mcp', 'agent-config', 'stop', 'motion-guide', 'motion-example'):
        command = commands.add_parser(name)
        command.add_argument('--workspace', type=Path, required=True)
        command.add_argument('--bundle', type=Path)
        if name in ('start', 'install'):
            command.add_argument('--manifest', help='HTTPS component manifest; selection is pinned per workspace')
        if name in ('mcp', 'agent-config', 'stop'):
            command.add_argument('--write', action='store_true', help='Enable scene/asset writes; default is read-only')
        if name == 'motion-example':
            command.add_argument('--once', action='store_true')
            command.add_argument('--no-browser', action='store_true')
        if name == 'start':
            command.add_argument('--port', type=int, default=0)
            command.add_argument('--ui-port', type=int, default=0)
            command.add_argument('--no-browser', action='store_true')
    args = parser.parse_args(argv)
    workspace = args.workspace.resolve()
    try:
        from .workspace_motion import install_agent_guidance, discover_motion
        if args.command in ('start', 'install', 'agent-config'):
            install_agent_guidance(workspace)
        if args.command == 'agent-config':
            command = [str(Path(sys.executable).absolute()), '-m', 'forma_core.workspace_cli', 'mcp', '--workspace', str(workspace)]
            if args.bundle:
                command += ['--bundle', str(args.bundle.resolve())]
            if args.write:
                command.append('--write')
            print(json.dumps({'mcp': {'servers': {'forma': {'type': 'local', 'command': command, 'protocol': 'legacy'}}}}, indent=2))
            return
        bundle = args.bundle or (Path(os.environ['FORMA_BUNDLE']) if os.environ.get('FORMA_BUNDLE') else None)
        if bundle is None and (Path(sys.prefix).parent / 'manifest.json').is_file():
            bundle = Path(sys.prefix).parent
        if args.command == 'install' or bundle is None:
            if args.command in ('start', 'install'):
                from .components import install
                bundle = install(workspace, args.manifest)
            else:
                # Status/MCP must not download or start services as a side effect.
                if args.command in ('motion-guide', 'motion-example') and not (workspace / '.forma/components.json').exists():
                    if args.command == 'motion-example':
                        raise ValueError('Workspace components are not installed; run forma start --workspace PATH, then forma motion-guide --workspace PATH')
                    print(json.dumps(discover_motion(workspace, None), indent=2))
                    return
                pin = json.loads((workspace / '.forma/components.json').read_text())
                cache = Path(os.environ.get('FORMA_COMPONENT_CACHE', Path.home() / '.cache/forma/components'))
                bundle = cache / pin['sha256']
        bundle = bundle.resolve()
        if args.command == 'motion-guide':
            print(json.dumps(discover_motion(workspace, bundle), indent=2))
            return
        if args.command == 'motion-example':
            guidance = discover_motion(workspace, bundle)
            if guidance['example']['status'] != 'available':
                raise ValueError(guidance['example']['next_step'])
            command = [sys.executable, str(bundle / 'run-agent-demo.py'), '--data-dir', str(workspace / '.forma/motion-examples')]
            if args.once:
                command.append('--once')
            if args.no_browser:
                command.append('--no-browser')
            handoff(command)
            return
        installed_python = environment_python(bundle / '.forma-venv')
        if args.command == 'install':
            subprocess.run([sys.executable, str(bundle / 'run-forma.py'), 'status', '--workspace', str(workspace)], check=True)
            print(json.dumps({'status': 'installed', 'bundle': str(bundle)}))
            return
        if Path(sys.prefix).resolve() != (bundle / '.forma-venv').resolve():
            forwarded = [args.command, '--workspace', str(workspace)]
            if args.command == 'start':
                forwarded += ['--port', str(args.port), '--ui-port', str(args.ui_port)]
                if args.no_browser:
                    forwarded.append('--no-browser')
            if args.command == 'mcp' and args.write:
                forwarded.append('--write')
            if args.command != 'start' and not installed_python.is_file():
                raise ValueError('Components are not installed; run forma install or forma start first')
            handoff([sys.executable, str(bundle / 'run-forma.py'), *forwarded])
        from forma_client.workspace import start_workspace, workspace_status, stop_workspace
        if args.command == 'status':
            print(json.dumps(workspace_status(workspace)), flush=True)
        elif args.command == 'stop':
            print(json.dumps(stop_workspace(workspace)), flush=True)
        elif args.command == 'mcp':
            state = workspace_status(workspace)
            if state.get('status') != 'ready':
                raise ValueError('Workspace is not ready; run forma start first')
            env = {**os.environ, 'OI_RUST_ENDPOINT': state['endpoint'], 'OI_RUST_WORKSPACE_ID': state['identity']['workspace_id'],
                   'OI_RUST_SCENE_ID': state['scene_id'], 'OI_RUST_WRITES_ENABLED': str(args.write).lower(),
                   'OI_RUST_MOTION_GUIDE': json.dumps(discover_motion(workspace, bundle))}
            handoff([str(bundle / 'bin' / executable('node')), str(bundle / 'mcp/workspace.cjs')], env)
        else:
            start_workspace(workspace, bundle, port=args.port, ui_port=args.ui_port, open_browser=not args.no_browser)
    except (ValueError, RuntimeError, OSError, KeyError, ImportError, subprocess.SubprocessError) as error:
        parser.exit(1, f'forma: {error}\n')


if __name__ == '__main__':
    main()

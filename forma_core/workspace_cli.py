"""Public workspace entry point; lifecycle implementation lives with the Rust client."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
from collections.abc import Sequence
import sys
import subprocess


def main(argv: Sequence[str] | None = None) -> None:
    """Start or inspect an installed workspace without creating or operating a machine."""
    parser = argparse.ArgumentParser(prog='forma', description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    start = commands.add_parser('start', help='Open an empty or saved persistent workspace')
    status = commands.add_parser('status', help='Read the selected workspace service status')
    for command in (start, status):
        command.add_argument('--workspace', type=Path, required=True)
        command.add_argument('--bundle', type=Path, help='Installed component bundle (or FORMA_BUNDLE)')
    start.add_argument('--port', type=int, default=0)
    start.add_argument('--ui-port', type=int, default=0)
    start.add_argument('--no-browser', action='store_true')
    args = parser.parse_args(argv)
    try:
        from forma_client.workspace import start_workspace, workspace_status
    except ImportError:
        parser.error('Workspace support is not installed. Install the reviewed workspace bundle; automatic component installation is not yet available.')
    try:
        if args.command == 'status':
            import json
            print(json.dumps(workspace_status(args.workspace.resolve())), flush=True)
            return
        bundle = args.bundle or (Path(os.environ['FORMA_BUNDLE']) if os.environ.get('FORMA_BUNDLE') else None)
        if bundle is None and (Path(sys.prefix).parent / 'manifest.json').is_file():
            bundle = Path(sys.prefix).parent
        if bundle is None:
            parser.error('Select an installed bundle with --bundle PATH or FORMA_BUNDLE; automatic component installation is the next milestone.')
        start_workspace(args.workspace.resolve(), bundle.resolve(), port=args.port, ui_port=args.ui_port, open_browser=not args.no_browser)
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f'forma: {error}\n')


if __name__ == '__main__':
    main()

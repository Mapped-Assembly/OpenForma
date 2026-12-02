"""Command-line launcher for the optional installed control-v2 HTTP host."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from collections.abc import Sequence


def port_number(value: str) -> int:
    """Validate a TCP port; zero asks the OS to choose an available port."""
    number = int(value)
    if not 0 <= number <= 65535:
        raise argparse.ArgumentTypeError('port must be between 0 and 65535')
    return number


def main(argv: Sequence[str] | None = None) -> None:
    """Launch explicitly supplied machine packages without repository-local resources."""
    parser = argparse.ArgumentParser(description='Serve OpenForma control-v2 machines locally.')
    parser.add_argument('--machine-package', type=Path, action='append', required=True,
                        help='Validated machine package JSON; repeat for multiple machines.')
    parser.add_argument('--host', default='127.0.0.1', help='Bind address (default: loopback).')
    parser.add_argument('--port', type=port_number, default=8766, help='TCP port; 0 selects an available port.')
    parser.add_argument('--task-directory', type=Path,
                        help='Optional persistent task journal; otherwise temporary for this host lifetime.')
    args = parser.parse_args(argv)
    try:
        import uvicorn
        from .host import create_app
    except ImportError as error:
        parser.error(f'Install the optional host dependencies with pip install "openforma[control]": {error}')
    app = create_app(package_paths=args.machine_package, task_directory=args.task_directory)
    config = uvicorn.Config(app, host=args.host, port=args.port, log_level='warning')
    listener = config.bind_socket()
    try:
        address = listener.getsockname()
        host = f'[{address[0]}]' if ':' in address[0] else address[0]
        # A configured wildcard address is a bind endpoint, not a remote public URL.
        print(json.dumps({'endpoint': f'http://{host}:{address[1]}', 'protocol_version': 2}), flush=True)
        uvicorn.Server(config).run(sockets=[listener])
    finally:
        listener.close()


if __name__ == '__main__':
    main()

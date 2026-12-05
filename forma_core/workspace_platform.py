"""Small standard-library platform primitives for installed workspace processes."""
from __future__ import annotations
import errno
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import IO, NoReturn


def lock_file(stream: IO, *, blocking: bool = True) -> None:
    """Hold an exclusive OS lock until the file closes; never rely on stale PID files."""
    if os.name != 'nt':
        import fcntl
        fcntl.flock(stream, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        return
    import msvcrt
    while True:
        try:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            if not blocking:
                raise BlockingIOError('Workspace lock is held') from error
            time.sleep(.1)


def environment_python(root: Path) -> Path:
    """Resolve the interpreter inside a native virtual environment."""
    return root / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def executable(name: str) -> str:
    """Select the native executable filename."""
    return name + ('.exe' if os.name == 'nt' else '')


def handoff(command: list[str], env: dict[str, str] | None = None) -> NoReturn:
    """Replace POSIX processes or wait/reap Windows children with inherited stdio."""
    if os.name != 'nt':
        os.execvpe(command[0], command, env or os.environ)
    child = subprocess.Popen(command, env=env)
    while True:
        try:
            raise SystemExit(child.wait())
        except KeyboardInterrupt:
            # The console delivers Ctrl-C to both; let the workspace checkpoint and exit.
            continue

"""Allocate project-scoped asset revisions without overwriting earlier work.

This standard-library module is also shipped verbatim as the portable agent
skill's create_project.py. Keep the copies identical (checked by tests).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
from uuid import uuid4

DEFAULT_WORKSPACE = Path('/forma-workspace')
_PROJECT_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z')
_VERSION = re.compile(r'v(0|[1-9][0-9]*)\Z')


def _project_path(workspace: str | Path | None, project_id: str) -> Path:
    """Resolve a safe project directory under the configured workspace."""
    if not _PROJECT_ID.fullmatch(project_id):
        raise ValueError('project_id must contain only letters, digits, hyphens or underscores (1–128 characters).')
    root = Path(workspace) if workspace is not None else DEFAULT_WORKSPACE
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    project = root / project_id
    if project.is_symlink():
        raise ValueError('Project directories must not be symbolic links.')
    return project


def create_project_directory(
    workspace: str | Path | None = None, *, project_id: str | None = None,
) -> Path:
    """Initialize a new project at v0; reject reuse of an existing identity."""
    project = _project_path(workspace, project_id if project_id is not None else str(uuid4()))
    project.mkdir(exist_ok=False)
    version = project / 'v0'
    version.mkdir()
    return version


def next_project_version(project_id: str, workspace: str | Path | None = None) -> Path:
    """Atomically reserve the next empty version, retaining all previous assets.

    The caller authors or copies its required inputs into the returned directory.
    Failed runs retain their allocated number; numbers are never overwritten.
    """
    project = _project_path(workspace, project_id)
    if not project.is_dir():
        raise ValueError(f'Unknown project: {project_id}; initialize it first.')
    while True:
        numbers: list[int] = []
        for entry in project.iterdir():
            match = _VERSION.fullmatch(entry.name)
            if match:
                if entry.is_symlink() or not entry.is_dir():
                    raise ValueError(f'Invalid version directory: {entry}')
                numbers.append(int(match.group(1)))
        if 0 not in numbers:
            raise ValueError(f'Project {project_id} has no v0; migration must be explicit.')
        version = project / f'v{max(numbers) + 1}'
        try:
            version.mkdir()
        except FileExistsError:
            continue
        return version


def main(argv: list[str] | None = None) -> int:
    """Print the allocated directory for a new project or an explicit iteration."""
    parser = argparse.ArgumentParser(description='Allocate /forma-workspace/<project-id>/vN assets')
    parser.add_argument('--workspace', help='Explicit workspace override; default /forma-workspace')
    parser.add_argument('--project-id', help='New identity, or existing identity with --next')
    parser.add_argument('--next', action='store_true', help='Allocate the next version of an existing project')
    args = parser.parse_args(argv)
    if args.next and not args.project_id:
        parser.error('--next requires --project-id')
    try:
        path = (next_project_version(args.project_id, args.workspace) if args.next
                else create_project_directory(args.workspace, project_id=args.project_id))
    except (OSError, ValueError) as exc:
        parser.exit(2, f'{parser.prog}: {exc}\n')
    print(path)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

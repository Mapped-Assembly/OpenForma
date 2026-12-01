"""Replay contract discovery on unchanged packages from the #76 snapshot."""
from __future__ import annotations

import json
import platform
from pathlib import Path

from forma_core.control.capabilities import discover_package


def evaluate(root: Path) -> dict[str, object]:
    """Record declared/candidate counts and reject unsupported task operations."""
    rows = []
    for path in sorted((root / 'inputs').glob('*.json')):
        report = discover_package(path)
        negative = discover_package(path, required_handlers=('grasp', 'seal', 'transfer-material'))
        declared = [c for c in report.capabilities if c.registered]
        derived = [c for c in report.capabilities if not c.registered]
        assert report.status == 'complete'
        assert negative.status == 'blocked'
        assert len(negative.findings) == 3
        assert all(f.code == 'handler_unsupported' for f in negative.findings)
        assert not report.execution_verified
        rows.append(dict(input=path.name, input_sha256=report.input_sha256,
            package_sha256=report.package_sha256, discovery_sha256=report.discovery_sha256,
            status=report.status, declared_actions=len(declared), candidate_actions=len(derived),
            relationships=[r for c in derived for r in c.relationships],
            rejected_handlers=[f.component_refs[0] for f in negative.findings],
            adapter_verified=report.adapter_verified, execution_verified=report.execution_verified))
    return dict(baseline='aa38a460bc0e011a60a663cfb5354281d5611c31',
        python=platform.python_version(), scope='contract-discovery', machines=rows,
        limits='No native execution, timing/token reduction, task completion or hardware claim.')


if __name__ == '__main__':
    directory = Path(__file__).resolve().parent
    (directory / 'results.json').write_text(json.dumps(evaluate(directory), indent=2)+'\n')

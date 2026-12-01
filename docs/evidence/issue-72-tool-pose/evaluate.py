"""Reproduce native tool planning and pose-gated execution evidence."""
from __future__ import annotations

import json
from pathlib import Path

from tests.control.test_tool_planning import execute, fixture
from forma_core.control.tool_planning import plan_tool_pose


def evaluate(root: Path) -> None:
    """Save both topologies and the negative final-pose receipt without new controls."""
    for name,strict in [('stage',False),('strict-tool-goal',True)]:
        folder=root/name;folder.mkdir(exist_ok=True)
        result=execute(folder,strict_final=strict)
        (folder/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    folder=root/'serial-arm';folder.mkdir(exist_ok=True)
    configuration,request=fixture(folder,serial=True)
    report=plan_tool_pose(configuration,request)
    assert report.status=='planned',report.model_dump()
    (folder/'request.json').write_text(request.model_dump_json(indent=2)+'\n')
    (folder/'plan.json').write_text(report.model_dump_json(indent=2)+'\n')


if __name__=='__main__':
    evaluate(Path(__file__).resolve().parent)

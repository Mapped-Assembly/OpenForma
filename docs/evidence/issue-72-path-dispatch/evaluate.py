"""Reproduce one-command native dispatch using the existing pinned XY fixture."""
from __future__ import annotations

import json
from pathlib import Path

from tests.control.test_path_execution import Harness


def evaluate(root: Path) -> None:
    """Preserve declarations and actual feedback evidence without per-waypoint actions."""
    inputs=root/'inputs';inputs.mkdir(exist_ok=True)
    h=Harness(inputs, search=True)
    package=h.runtime.action_execution.package
    (inputs/'package.json').write_text(package.model_dump_json(indent=2)+'\n')
    (inputs/'request.json').write_text(h.request.model_dump_json(indent=2)+'\n')
    (root/'plan.json').write_text(h.report.model_dump_json(indent=2)+'\n')
    before=package.sha256
    accepted=h.start()
    trace=[]
    for index in range(2000):
        h.advance(1)
        receipt=h.runtime.path_execution.snapshot()
        if index%10==0 or receipt['status']!='running':
            trace.append(dict(time_s=float(h.adapter.data.time),
                positions={a: f.simulated for a,f in h.runtime.feedback.axes.items()},
                completed_waypoints=receipt['completed_waypoints']))
        if receipt['status']!='running':break
    assert receipt['status']=='completed',receipt
    assert before==package.sha256
    assert list(h.runtime.action_execution.actions)==['position']
    (root/'execution.json').write_text(json.dumps(dict(accepted_path_run_id=accepted['path_run_id'],
        registered_actions=list(h.runtime.action_execution.actions),package_unchanged=before==package.sha256,
        receipt=receipt,trace=trace),indent=2)+'\n')


if __name__=='__main__':
    evaluate(Path(__file__).resolve().parent)

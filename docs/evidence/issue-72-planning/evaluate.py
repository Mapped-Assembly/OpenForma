"""Compare straight and planned motion on the identical pinned native machine."""
from __future__ import annotations

import json
from pathlib import Path

from forma_core.control import MachineRuntime, ControlError
from forma_core.control.mujoco_joints import MujocoJointAdapter, load_mujoco_configuration
from forma_core.control.package import MachinePackage
from forma_core.control.planning import JointPlanRequest, plan_joint_path


def execute(configuration: Path, waypoints: list[dict[str,float]]) -> dict:
    """Explicitly author positions as actions and collect actual runtime feedback."""
    now=0.
    adapter=MujocoJointAdapter(load_mujoco_configuration(configuration),configuration.parent,clock=lambda:now)
    axes=adapter.definition().axes
    package=MachinePackage(definition=adapter.definition(),adapter=adapter.describe(),model_source='external',
        actions=[dict(action_id=f'waypoint-{i}',label=f'Waypoint {i}',handler='move',
            axes=[a.axis_id for a in axes],targets=p,rates={a.axis_id:min(15.,a.max_rate) for a in axes},
            completion=dict(source='simulated',tolerance=.1,dwell_s=.04,timeout_s=30.))
            for i,p in enumerate(waypoints)])
    runtime=MachineRuntime(adapter.definition(),adapter,package=package,clock=lambda:now)
    owner=runtime.claim('planning-evaluation');seq=0
    def send(op: str, **args: object) -> dict:
        """Use ordinary session, lease and sequence authority."""
        nonlocal seq
        seq+=1
        return runtime.command(dict(protocol_version=2,session_id=owner['session_id'],
            lease_id=runtime.lease(owner['session_id'])['lease_id'],seq=seq,op=op,**args))
    send('arm');records=[];trace=[];errors=[]
    for action in package.actions:
        run=send('action',action_id=action.action_id,parameters={})
        for i in range(2000):
            now+=.02
            try:
                send('heartbeat')
            except ControlError as error:
                errors.append(str(error))
            record=runtime.action_execution.snapshot(run['run_id'])
            if i%10==0 or record['status']!='running':
                trace.append(dict(time_s=float(adapter.data.time),
                    positions={a.axis_id:float(adapter.data.qpos[adapter._ids[a.axis_id][0]]/adapter._ids[a.axis_id][3]) for a in axes}))
            if record['status']!='running' or errors:break
        records.append(record)
        if record['status']!='completed' or errors:break
    adapter.close()
    return dict(completed=len(records)==len(package.actions) and all(r['status']=='completed' for r in records),
        configuration_sha256=adapter.config.sha256,package_sha256=package.sha256,
        final_runtime_state=runtime.state,actions=records,trace=trace,errors=errors)


def evaluate(root: Path) -> None:
    """Preserve a freshly searched path and matched simulated execution receipts."""
    configuration=root/'inputs/machine.json'
    request=JointPlanRequest.model_validate_json((root/'inputs/request.json').read_bytes())
    report=plan_joint_path(configuration,request)
    assert report.status=='planned', report.model_dump()
    (root/'plan.json').write_text(report.model_dump_json(indent=2)+'\n')
    direct=execute(configuration,[request.goal])
    planned=execute(configuration,report.waypoints[1:])
    assert not direct['completed'], 'Straight route unexpectedly passed'
    assert planned['completed'], 'Planned route did not complete'
    (root/'execution.json').write_text(json.dumps(dict(direct=direct,planned=planned),indent=2)+'\n')


if __name__=='__main__':
    evaluate(Path(__file__).resolve().parent)

"""Native planning must find detours without changing the execution authority."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest

pytest.importorskip('ompl')
pytest.importorskip('mujoco')

from forma_core.control import MachineRuntime
from forma_core.control.mujoco_joints import MujocoJointAdapter, MujocoJointConfiguration
from forma_core.control.package import MachinePackage
from forma_core.control.planning import JointPlanRequest, plan_joint_path


SCENE = '''<mujoco><option gravity="0 0 0" timestep=".002"/><worldbody>
<geom name="barrier" type="box" pos="0 0 0" size=".015 .035 .04" margin=".003"/>
<body name="carrier"><joint name="horizontal" type="slide" axis="1 0 0" range="-.1 .1" damping="1"/>
<joint name="vertical" type="slide" axis="0 1 0" range="-.1 .1" damping="1"/>
<geom name="payload" type="sphere" size=".008" mass=".1"/></body></worldbody>
<actuator><position name="motor_a" joint="horizontal" kp="500" kv="20"/>
<position name="motor_b" joint="vertical" kp="500" kv="20"/></actuator></mujoco>'''


def fixture(root: Path, scene: str = SCENE) -> tuple[Path, JointPlanRequest]:
    """Create an independently pinned XY fixture whose direct path is obstructed."""
    (root/'scene.xml').write_text(scene)
    raw = dict(definition=dict(machine_id='xy',name='XY',axes=[
        dict(axis_id=n,label=n,unit='mm',minimum=-100.,maximum=100.,neutral=v,max_rate=50.)
        for n,v in [('a',-70.),('b',0.)]]),model='scene.xml',
        artifacts=[dict(path='scene.xml',role='mujoco-scene',sha256=hashlib.sha256(scene.encode()).hexdigest())],
        bindings={n:dict(joint=j,actuator=m,control='position') for n,j,m in
                  [('a','horizontal','motor_a'),('b','vertical','motor_b')]},
        physical_limits=dict(check_gravity_at_neutral=True))
    config = MujocoJointConfiguration.model_validate(raw)
    path=root/'machine.json';path.write_text(config.model_dump_json())
    request=JointPlanRequest(configuration_sha256=config.sha256,start={'a':-70.,'b':0.},
        goal={'a':70.,'b':0.},resolution={'a':1.,'b':1.},timeout_s=.3)
    return path,request


def test_detour_is_native_and_read_only(tmp_path: Path) -> None:
    """Find a real obstacle detour while forbidding simulation or actuation calls."""
    path,request=fixture(tmp_path)
    before={p.name:p.read_bytes() for p in tmp_path.iterdir()}
    with patch('mujoco.mj_step',side_effect=AssertionError('physics must not step')), \
         patch.object(MujocoJointAdapter,'apply',side_effect=AssertionError('no commands')), \
         patch.object(MujocoJointAdapter,'read',side_effect=AssertionError('no feedback reads')):
        result=plan_joint_path(path,request)
    assert result.status=='planned', result.model_dump()
    assert result.waypoints[0]==request.start and result.waypoints[-1]==request.goal
    assert max(abs(p['b']) for p in result.waypoints)>.043*1000
    assert not result.execution_verified and not result.continuous_collision_verified
    assert before=={p.name:p.read_bytes() for p in tmp_path.iterdir()}
    # Independent dense query of the returned polyline using native collision data.
    import mujoco
    adapter=MujocoJointAdapter(MujocoJointConfiguration.model_validate_json(path.read_bytes()),tmp_path)
    data=mujoco.MjData(adapter.model)
    for start,goal in zip(result.waypoints,result.waypoints[1:]):
        steps=max(1,int(max(abs(goal[n]-start[n]) for n in ('a','b'))/.2)+1)
        for i in range(steps+1):
            data.qpos[:]=[(start[n]+(goal[n]-start[n])*i/steps)/1000 for n in ('a','b')]
            mujoco.mj_fwdPosition(adapter.model,data)
            assert all(c.dist>0 for c in data.contact)
    data.qpos[:]=0.;mujoco.mj_fwdPosition(adapter.model,data)
    assert any(c.dist<0 for c in data.contact), 'matched straight route must collide'


@pytest.mark.parametrize('case',['start_collision','goal_collision','limit','revision','axes','disabled','unbound','tamper','timeout'])
def test_blockers(tmp_path: Path,case: str) -> None:
    """Invalid and unsupported requests never acquire a successful path receipt."""
    scene=SCENE
    if case=='disabled': scene=scene.replace('<option gravity="0 0 0" timestep=".002"/>','<option gravity="0 0 0" timestep=".002"><flag contact="disable"/></option>')
    if case=='unbound': scene=scene.replace('</worldbody>','<body pos="0 0 1"><freejoint/><geom type="sphere" size=".01"/></body></worldbody>')
    if case=='timeout': scene=scene.replace('size=".015 .035 .04"','size=".015 .2 .04"')
    path,request=fixture(tmp_path,scene)
    if case=='start_collision':request.start={'a':0.,'b':0.}
    if case=='goal_collision':request.goal={'a':0.,'b':0.}
    if case=='limit':request.goal['a']=101.
    if case=='revision':request.configuration_sha256='0'*64
    if case=='axes':request.start['extra']=0.;request.goal['extra']=0.;request.resolution['extra']=1.
    if case=='tamper':(tmp_path/'scene.xml').write_text(scene+' ')
    result=plan_joint_path(path,request)
    assert result.status=='blocked' and not result.waypoints
    assert result.findings
    if case=='timeout': assert result.findings[0].classification=='unverified'
    if case in ('disabled','unbound'):assert result.findings[0].classification=='unsupported'


def test_declared_path_executes_through_existing_feedback_runtime(tmp_path: Path) -> None:
    """Adopt waypoints explicitly, retaining leases and native completion evidence."""
    path,request=fixture(tmp_path)
    result=plan_joint_path(path,request); assert result.status=='planned'
    now=0.
    adapter=MujocoJointAdapter(MujocoJointConfiguration.model_validate_json(path.read_bytes()),tmp_path,clock=lambda:now)
    package=MachinePackage(definition=adapter.definition(),adapter=adapter.describe(),model_source='external',
        actions=[dict(action_id=f'point-{i}',label=f'Point {i}',handler='move',axes=['a','b'],
            targets=p,rates={'a':15.,'b':15.},completion=dict(source='simulated',tolerance=.1,dwell_s=.04,timeout_s=30.))
            for i,p in enumerate(result.waypoints[1:])])
    runtime=MachineRuntime(adapter.definition(),adapter,package=package,clock=lambda:now)
    owner=runtime.claim('test');seq=0
    def send(op: str, **args: object) -> dict:
        """Dispatch through the existing session/lease/sequence checks."""
        nonlocal seq
        seq+=1
        return runtime.command(dict(protocol_version=2,session_id=owner['session_id'],
            lease_id=runtime.lease(owner['session_id'])['lease_id'],seq=seq,op=op,**args))
    send('arm')
    for action in package.actions:
        response=send('action',action_id=action.action_id,parameters={})
        for _ in range(2000):
            now+=.02;send('heartbeat')
            record=runtime.action_execution.snapshot(response['run_id'])
            if record['status']!='running':break
        assert record['status']=='completed',record
    feedback=adapter.read()
    assert all(abs(feedback.axes[n].simulated-request.goal[n])<.1 for n in request.goal)
    assert adapter.data.time>0 and runtime.state!='FAULT'


def test_cli_json_and_invalid_request(tmp_path: Path,capsys: pytest.CaptureFixture) -> None:
    """Planner logging cannot corrupt JSON; malformed requests produce blockers."""
    from forma_core.cli.main import main
    path,request=fixture(tmp_path);query=tmp_path/'request.json';query.write_text(request.model_dump_json())
    assert main(['machine','plan-joints',str(path),str(query)])==0
    assert json.loads(capsys.readouterr().out)['status']=='planned'
    query.write_text('{}')
    assert main(['machine','plan-joints',str(path),str(query)])==2
    assert json.loads(capsys.readouterr().out)['status']=='blocked'


def test_articulated_mixed_units_and_revision_binding(tmp_path: Path) -> None:
    """A serial hinge/slide chain shares the planner without XY-specific code."""
    scene='''<mujoco><option gravity="0 0 0"/><worldbody>
<geom name="environment" type="sphere" pos="0 .3 0" size=".02"/>
<body name="upper"><joint name="pivot" type="hinge" axis="0 0 1" range="-60 60"/>
<geom type="capsule" fromto="0 0 0 .06 0 0" size=".005" mass=".1"/>
<body name="tip" pos=".06 0 0"><joint name="extension" type="slide" axis="1 0 0" range="0 .04"/>
<geom type="sphere" size=".008" mass=".1"/></body></body></worldbody>
<actuator><position name="rotation" joint="pivot" kp="10"/>
<position name="linear" joint="extension" kp="100"/></actuator></mujoco>'''
    (tmp_path/'chain.xml').write_text(scene)
    config=MujocoJointConfiguration.model_validate(dict(model='chain.xml',
        definition=dict(machine_id='chain',name='Chain',axes=[
            dict(axis_id='turn',label='Turn',unit='degree',minimum=-50.,maximum=50.,neutral=-30.,max_rate=30.),
            dict(axis_id='reach',label='Reach',unit='mm',minimum=0.,maximum=30.,neutral=10.,max_rate=10.)]),
        artifacts=[dict(path='chain.xml',role='mujoco-scene',sha256=hashlib.sha256(scene.encode()).hexdigest())],
        bindings=dict(turn=dict(joint='pivot',actuator='rotation',control='position'),
                      reach=dict(joint='extension',actuator='linear',control='position'))))
    path=tmp_path/'chain.json';path.write_text(config.model_dump_json())
    request=JointPlanRequest(configuration_sha256=config.sha256,start={'turn':-30.,'reach':10.},
        goal={'turn':30.,'reach':25.},resolution={'turn':1.,'reach':.5})
    result=plan_joint_path(path,request)
    assert result.status=='planned',result.model_dump()
    assert result.units=={'turn':'degree','reach':'mm'}
    assert result.joint_bindings=={'turn':'pivot','reach':'extension'}
    assert result.waypoints[-1]==request.goal
    old=result.request_sha256
    request.goal['turn']=20.
    assert plan_joint_path(path,request).request_sha256!=old


def test_check_budget_and_resolution_are_explicit(tmp_path: Path) -> None:
    """Search limits never turn an unchecked or approximate path into a pass."""
    path,request=fixture(tmp_path)
    request.max_checks=100
    result=plan_joint_path(path,request)
    assert result.status=='blocked' and not result.waypoints
    assert result.checked_states<=101
    request.resolution={'a':1e-12,'b':1e-12}
    assert plan_joint_path(path,request).findings[0].code=='planning_resolution_budget'


def test_missing_backend_is_structured(tmp_path: Path) -> None:
    """Missing optional OMPL is unavailable, never a fallback straight-line plan."""
    import builtins
    path,request=fixture(tmp_path)
    original=builtins.__import__
    def missing(name: str, *args: object, **kwargs: object) -> object:
        """Simulate a deployment without the optional planner."""
        if name=='ompl':raise ImportError('Optional OMPL unavailable')
        return original(name,*args,**kwargs)
    with patch('builtins.__import__',side_effect=missing):
        result=plan_joint_path(path,request)
    assert result.status=='blocked' and result.findings[0].classification=='unavailable'


def test_changed_artifact_during_search_blocks_publication(tmp_path: Path) -> None:
    """Rechecking the source prevents publishing against revised native assets."""
    path,request=fixture(tmp_path)
    original=MujocoJointAdapter._verified_inputs
    calls=0
    def change(adapter: MujocoJointAdapter) -> tuple[str,dict[str,bytes]]:
        """Revise the pinned scene before the final artifact check."""
        nonlocal calls
        calls+=1
        if calls==2:(tmp_path/'scene.xml').write_text(SCENE+' ')
        return original(adapter)
    with patch.object(MujocoJointAdapter,'_verified_inputs',change):
        result=plan_joint_path(path,request)
    assert result.status=='blocked' and not result.waypoints
    assert 'hash mismatch' in result.findings[0].message


def test_mutated_request_is_revalidated(tmp_path: Path) -> None:
    """Nested model mutations cannot bypass finite positive resolution checks."""
    path,request=fixture(tmp_path)
    request.resolution['a']=0.
    result=plan_joint_path(path,request)
    assert result.status=='blocked' and result.checked_states==0

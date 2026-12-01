"""Generic pose solving and native completion across independent joint layouts."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from unittest.mock import patch

import pytest

pytest.importorskip('scipy')
pytest.importorskip('ompl')
pytest.importorskip('mujoco')

from forma_core.control import MachineRuntime, ControlError
from forma_core.control.mujoco_joints import MujocoJointAdapter, MujocoJointConfiguration
from forma_core.control.package import MachinePackage
from forma_core.control.tool_planning import ToolPlanRequest, plan_tool_pose


def fixture(root: Path, serial: bool = False) -> tuple[Path,ToolPlanRequest]:
    """Declare an XY-yaw stage or a separate three-revolute serial arm."""
    if not serial:
        body='''<geom name="barrier" type="box" size=".015 .035 .04" margin=".004"/>
<body name="stage"><joint name="x" type="slide" axis="1 0 0" range="-.1 .1"/>
<joint name="y" type="slide" axis="0 1 0" range="-.1 .1"/>
<joint name="yaw" type="hinge" axis="0 0 1" range="-90 90"/>
<geom name="carrier" type="sphere" size=".008" mass=".1"/><site name="tcp"/></body>'''
        axes=[('linear_u','x','mm',-100.,100.,-70.),('linear_v','y','mm',-100.,100.,0.),('rotation','yaw','degree',-80.,80.,0.)]
        target=[70.,0.,0.]
    else:
        body='''<geom name="environment" type="sphere" size=".02" pos="0 .4 0"/>
<body name="upper"><joint name="shoulder" type="hinge" axis="0 0 1" range="-90 90"/>
<geom type="capsule" fromto="0 0 0 .08 0 0" size=".004" mass=".1"/>
<body name="lower" pos=".08 0 0"><joint name="elbow" type="hinge" axis="0 0 1" range="-100 100"/>
<geom type="capsule" fromto="0 0 0 .06 0 0" size=".004" mass=".1"/>
<body name="hand" pos=".06 0 0"><joint name="wrist" type="hinge" axis="0 0 1" range="-100 100"/>
<geom type="capsule" fromto="0 0 0 .04 0 0" size=".004" mass=".05"/>
<site name="tcp" pos=".04 0 0"/></body></body></body>'''
        axes=[('a','shoulder','degree',-80.,80.,0.),('b','elbow','degree',-90.,90.,-20.),('c','wrist','degree',-90.,90.,20.)]
        target=[sum(l*math.cos(math.radians(a)) for l,a in [(80,20),(60,-10),(40,30)]),
                sum(l*math.sin(math.radians(a)) for l,a in [(80,20),(60,-10),(40,30)]),0.]
    gains={'mm':(500,20),'degree':(.2,.002)}
    actuators=''.join(f'<position name="drive_{i}" joint="{j}" kp="{gains[u][0]}" kv="{gains[u][1]}"/>' for i,(_,j,u,*_) in enumerate(axes))
    scene=f'<mujoco><option gravity="0 0 0" timestep=".001"/><worldbody>{body}</worldbody><actuator>{actuators}</actuator></mujoco>'
    (root/'scene.xml').write_text(scene)
    config=MujocoJointConfiguration.model_validate(dict(model='scene.xml',
        definition=dict(machine_id='tool-machine',name='Tool machine',axes=[dict(axis_id=n,label=n,unit=u,minimum=lo,maximum=hi,neutral=v,max_rate=30.) for n,j,u,lo,hi,v in axes]),
        artifacts=[dict(path='scene.xml',role='mujoco-scene',sha256=hashlib.sha256(scene.encode()).hexdigest())],
        bindings={n:dict(joint=j,actuator=f'drive_{i}',control='position') for i,(n,j,*_) in enumerate(axes)},
        physical_limits=dict(check_gravity_at_neutral=True)))
    path=root/'machine.json';path.write_text(config.model_dump_json())
    request=ToolPlanRequest(configuration_sha256=config.sha256,start={n:v for n,j,u,lo,hi,v in axes},
        resolution={n:1. for n,j,*_ in axes},target=dict(site='tcp',position_mm=target,
        quaternion_wxyz=[math.cos(math.radians(15)),0,0,math.sin(math.radians(15))],
        position_tolerance_mm=.1,orientation_tolerance_degree=.1))
    return path,request


@pytest.mark.parametrize('serial',[False,True])
def test_pose_and_path_across_topologies(tmp_path: Path,serial: bool) -> None:
    """Solve world translation and rotation without assuming axis or robot names."""
    path,request=fixture(tmp_path,serial)
    with patch('mujoco.mj_step',side_effect=AssertionError('IK must not step')), \
         patch.object(MujocoJointAdapter,'apply',side_effect=AssertionError('no commands')):
        report=plan_tool_pose(path,request)
    assert report.status=='planned',report.model_dump()
    assert report.pose['satisfied']
    assert report.joint_plan.status=='planned' and not report.execution_verified
    assert set(report.joint_request.goal)==set(request.start)


@pytest.mark.parametrize('case',['position','orientation','collision','site','revision','budget','quaternion'])
def test_tool_failures_remain_explicit(tmp_path: Path,case: str) -> None:
    """Unsolved geometry, unsupported sites and malformed goals do not yield paths."""
    path,request=fixture(tmp_path)
    request.seeds=1
    if case=='position':request.target.position_mm=[1000.,0.,0.]
    if case=='orientation':request.target.quaternion_wxyz=[0.,1.,0.,0.]
    if case=='collision':request.target.position_mm=[0.,0.,0.]
    if case=='site':request.target.site='unknown'
    if case=='revision':request.configuration_sha256='0'*64
    if case=='budget':request.max_evaluations=10
    if case=='quaternion':request.target.quaternion_wxyz=[0.,0.,0.,0.]
    report=plan_tool_pose(path,request)
    assert report.status=='blocked' and report.joint_plan is None,report.model_dump()
    assert report.findings
    if case=='collision':assert report.attempts[0]['path_findings'][0]['code']=='planning_endpoint_collision'


def execute(root: Path, *, strict_final: bool = False) -> dict:
    """Run pose -> IK -> joint path -> registered action -> native pose evidence."""
    path,request=fixture(root)
    report=plan_tool_pose(path,request);assert report.status=='planned',report.model_dump()
    now=0.;seq=0
    adapter=MujocoJointAdapter(MujocoJointConfiguration.model_validate_json(path.read_bytes()),root,clock=lambda:now)
    axes=adapter.definition().axes
    package=MachinePackage(definition=adapter.definition(),adapter=adapter.describe(),model_source='external',actions=[
        dict(action_id='position',label='Position',handler='move',axes=[a.axis_id for a in axes],
            parameters={a.axis_id:dict(unit=a.unit,minimum=a.minimum,maximum=a.maximum) for a in axes},
            parameter_axes={a.axis_id:a.axis_id for a in axes},rates={a.axis_id:10. for a in axes},
            completion=dict(source='simulated',tolerance=.01,dwell_s=.1,timeout_s=60.))])
    runtime=MachineRuntime(adapter.definition(),adapter,package=package,clock=lambda:now)
    owner=runtime.claim('test')
    def send(op: str, **args: object) -> dict:
        """Maintain explicit control authorization and feedback through the runtime."""
        nonlocal seq
        seq+=1
        return runtime.command(dict(protocol_version=2,session_id=owner['session_id'],
            lease_id=runtime.lease(owner['session_id'])['lease_id'],seq=seq,op=op,**args))
    send('arm')
    arguments=dict(action_id='position',request=report.joint_request.model_dump(mode='json'),
        report=report.joint_plan.model_dump(mode='json'),tracking_tolerance={a.axis_id:1. for a in axes},
        tool_target=request.target.model_dump(mode='json'))
    bad=dict(arguments);bad['tool_target']={**arguments['tool_target'],'position_mm':[75.,0.,0.]}
    with pytest.raises(ControlError,match='path_tool_goal_mismatch'):send('path',**bad)
    if strict_final:
        arguments['tool_target']={**arguments['tool_target'],
            'position_mm':report.pose['position_mm'], 'quaternion_wxyz':report.pose['quaternion_wxyz'],
            'position_tolerance_mm':1e-6,'orientation_tolerance_degree':1e-6}
    send('path',**arguments)
    for _ in range(4000):
        now+=.02;send('heartbeat')
        receipt=runtime.path_execution.snapshot()
        if receipt['status']!='running':break
    assert receipt['status']==('failed' if strict_final else 'completed'),receipt
    assert receipt['tool_evidence']['satisfied'] is (not strict_final)
    return dict(request=request.model_dump(mode='json'),plan=report.model_dump(mode='json'),receipt=receipt)


def test_native_pose_feedback_end_to_end(tmp_path: Path) -> None:
    """The final native tool pose, not just joint commands, gates completion."""
    result=execute(tmp_path)
    assert result['receipt']['tool_evidence']['feedback_sequence']>0


def test_tool_cli(tmp_path: Path,capsys: pytest.CaptureFixture) -> None:
    """Expose schema and combined path inputs through the existing machine CLI."""
    from forma_core.cli.main import main
    path,request=fixture(tmp_path);query=tmp_path/'request.json';query.write_text(request.model_dump_json())
    assert main(['machine','plan-tool',str(path),str(query)])==0
    assert json.loads(capsys.readouterr().out)['joint_plan']['status']=='planned'


def test_joint_completion_cannot_substitute_for_tool_feedback(tmp_path: Path) -> None:
    """Actual joint receipts can complete while a stricter native tool goal fails."""
    result=execute(tmp_path,strict_final=True)
    assert all(a['status']=='completed' for a in result['receipt']['actions'])
    assert result['receipt']['reason']=='path_tool_feedback_mismatch'


def test_quaternion_sign_is_equivalent(tmp_path: Path) -> None:
    """The two quaternion representations of one orientation have identical meaning."""
    path,request=fixture(tmp_path,serial=True)
    request.target.quaternion_wxyz=[-q for q in request.target.quaternion_wxyz]
    result=plan_tool_pose(path,request)
    assert result.status=='planned',result.model_dump()
    assert result.pose['orientation_error_degree']<=.1


def test_client_preserves_tool_obligation() -> None:
    """The client wrapper cannot silently degrade a tool request to joint completion."""
    from forma_core.control.client import ControlClient
    client=ControlClient('http://unused','machine')
    plan=dict(format='forma.tool-plan',status='planned',target={'site':'tcp'},joint_request={},joint_plan={})
    with patch.object(client,'path_and_wait',return_value={'status':'completed'}) as dispatch:
        assert client.tool_path_and_wait('position',plan,tracking_tolerance={'a':1.})['status']=='completed'
        assert dispatch.call_args.kwargs['tool_target']==plan['target']
        plan['status']='blocked'
        with pytest.raises(ValueError):client.tool_path_and_wait('position',plan,tracking_tolerance={'a':1.})
        assert dispatch.call_count==1

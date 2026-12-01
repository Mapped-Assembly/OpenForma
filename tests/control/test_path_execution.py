"""Planned routes retain native feedback, lease authority and revision boundaries."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

pytest.importorskip('mujoco')
pytest.importorskip('ompl')

from forma_core.control import MachineRuntime, ControlError
from forma_core.control.mujoco_joints import MujocoJointAdapter, load_mujoco_configuration
from forma_core.control.package import MachinePackage
from forma_core.control.planning import JointPlanReport, plan_joint_path, _finish
from tests.control.test_planning import fixture


class Harness:
    """Drive native time through existing externally heartbeated runtime commands."""
    def __init__(self, root: Path, *, search: bool = False) -> None:
        """Declare one reusable position action, not one action per waypoint."""
        path,self.request=fixture(root)
        if search:
            self.report=plan_joint_path(path,self.request)
        else:
            # Dispatcher tests use a recorded native-valid route; randomized
            # search is exercised separately by the planning integration suite.
            self.report=JointPlanReport.model_validate_json(
                (Path(__file__).parent/'fixtures/xy-planned-route.json').read_bytes())
            assert self.report.configuration_sha256==self.request.configuration_sha256
            self.report=_finish(self.report)
        assert self.report.status=='planned', self.report.model_dump(mode='json')
        self.now=0.;self.seq=0
        self.adapter=MujocoJointAdapter(load_mujoco_configuration(path),root,clock=lambda:self.now)
        package=MachinePackage(definition=self.adapter.definition(),adapter=self.adapter.describe(),model_source='external',
            actions=[dict(action_id='position',label='Position',handler='move',axes=['a','b'],
                parameters={n:dict(unit='mm',minimum=-100.,maximum=100.) for n in ('x','y')},
                parameter_axes={'x':'a','y':'b'},rates={'a':15.,'b':15.},
                completion=dict(source='simulated',tolerance=.1,dwell_s=.04,timeout_s=30.))])
        self.runtime=MachineRuntime(package.definition,self.adapter,package=package,clock=lambda:self.now)
        self.owner=self.runtime.claim('test')
        self.send('arm')

    def send(self, op: str, **values: object) -> dict:
        """Use the normal owner, lease and monotonically increasing sequence."""
        self.seq+=1
        return self.runtime.command(dict(protocol_version=2,session_id=self.owner['session_id'],
            lease_id=self.runtime.lease(self.owner['session_id'])['lease_id'],seq=self.seq,op=op,**values))

    def start(self) -> dict:
        """Submit one plan referencing the registered position action."""
        return self.send('path',action_id='position',request=self.request.model_dump(mode='json'),
            report=self.report.model_dump(mode='json'),tracking_tolerance={'a':1.,'b':1.})

    def advance(self, count: int) -> None:
        """Heartbeats remain external; the path runner never manufactures them."""
        for _ in range(count):
            self.now+=.02
            self.send('heartbeat')


def test_native_path_completes_without_new_actions(tmp_path: Path) -> None:
    """One path command runs the detour using only the preexisting action."""
    h=Harness(tmp_path);before=h.runtime.action_execution.package.sha256
    reply=h.start();assert reply['path_run_id']
    for _ in range(2000):
        h.advance(1)
        result=h.runtime.path_execution.snapshot()
        if result['status']!='running':break
    assert result['status']=='completed',result
    assert result['completed_waypoints']==len(h.report.waypoints)-1
    assert all(a['status']=='completed' and a['evidence']['positions'] for a in result['actions'])
    assert h.runtime.action_execution.package.sha256==before
    assert list(h.runtime.action_execution.actions)==['position']
    assert abs(h.adapter.read().axes['a'].simulated-70.)<.1


@pytest.mark.parametrize('cause',['start','report_tamper','revision','collision','model','tracking','unknown_action'])
def test_bad_paths_are_atomic(tmp_path: Path,cause: str) -> None:
    """Reject bad starts, fabricated paths or changed scenes before any motion."""
    h=Harness(tmp_path)
    if cause=='start':h.runtime.commanded['a']=-60.
    if cause=='report_tamper':h.report.waypoints[-1]['a']=65.
    if cause=='revision':h.adapter.config.maximum_advance_s=.01
    if cause=='collision':
        h.report.waypoints=[dict(h.request.start),dict(h.request.goal)]
        _finish(h.report) # Recomputing a hash cannot make a colliding path acceptable.
    if cause=='model':h.adapter.model.geom_pos[0,0]=.01
    if cause=='tracking':h.request.resolution['a']=0.
    if cause=='unknown_action':h.runtime.action_execution.actions.clear()
    before=dict(h.runtime.targets)
    with pytest.raises(ControlError):h.start()
    assert not h.runtime.plans and h.runtime.targets==before
    assert h.runtime.path_execution.snapshot() is None


@pytest.mark.parametrize('op',['hold','disarm','move','action','release','takeover'])
def test_interruptions_never_resume(tmp_path: Path,op: str) -> None:
    """Existing control operations invalidate the route before future dispatch."""
    h=Harness(tmp_path);h.start();h.advance(3)
    if op=='move':h.send(op,targets={'a':-65.})
    elif op=='action':h.send(op,action_id='position',parameters={'x':-65.,'y':0.})
    elif op=='release':h.runtime.release(h.owner['session_id'])
    elif op=='takeover':h.runtime.claim('other',takeover=True)
    else:h.send(op)
    result=h.runtime.path_execution.snapshot()
    assert result['status']=='interrupted',result
    run=h.runtime.path_execution.action_run
    for _ in range(5):h.now+=.02;h.runtime.tick()
    assert h.runtime.path_execution.action_run==run


@pytest.mark.parametrize('cause',['watchdog','model','package','deviation','fault'])
def test_active_failure_stops_dispatch(tmp_path: Path,cause: str) -> None:
    """Changes/faults stop the route without silently replanning or skipping points."""
    h=Harness(tmp_path);h.start();h.advance(2)
    if cause=='watchdog':h.now+=1.
    if cause=='model':h.adapter.model.geom_pos[0,1]=.02
    if cause=='package':h.runtime.action_execution.package.actions[0].rates['a']=14.
    if cause=='deviation':h.runtime.feedback.axes['a'].simulated=-40.
    if cause=='fault':h.adapter.read=lambda: (_ for _ in ()).throw(RuntimeError('native read failure'))
    h.runtime.tick()
    result=h.runtime.path_execution.snapshot()
    assert result['status']=='failed',result
    assert not h.runtime.plans
    run=h.runtime.path_execution.action_run
    h.now+=.02;h.runtime.tick()
    assert h.runtime.path_execution.action_run==run


def test_no_automatic_authority_or_heartbeat(tmp_path: Path) -> None:
    """Disarmed clients cannot dispatch and path progress cannot renew a watchdog."""
    h=Harness(tmp_path);h.send('disarm')
    with pytest.raises(ControlError,match='invalid_state'):h.start()
    h.send('arm');h.start()
    valid=h.runtime.last_valid
    h.now+=.01;h.runtime.tick()
    assert h.runtime.last_valid==valid
    h.now+=1.;h.runtime.tick()
    assert h.runtime.state=='LINK_LOST'


def test_native_feedback_is_required(tmp_path: Path) -> None:
    """Commanded arrival alone cannot advance a waypoint or complete the path."""
    h=Harness(tmp_path);h.start()
    with patch.object(h.runtime.action_execution,'observe'):
        h.advance(20)
    assert h.runtime.path_execution.snapshot()['completed_waypoints']==0


def test_service_exposes_path_command_and_receipt(tmp_path: Path) -> None:
    """The existing HTTP command surface accepts paths without a parallel control API."""
    from fastapi.testclient import TestClient
    from examples.control_studio.server import create_app
    from forma_core.control import MachineRegistry
    h=Harness(tmp_path);registry=MachineRegistry();registry.add(h.runtime)
    client=TestClient(create_app(registry))
    base='/api/control/v2/machines/xy'
    reply=client.post(base+'/command',json=dict(protocol_version=2,session_id=h.owner['session_id'],
        lease_id=h.runtime.lease(h.owner['session_id'])['lease_id'],seq=h.seq+1,op='path',action_id='position',
        request=h.request.model_dump(mode='json'),report=h.report.model_dump(mode='json'),tracking_tolerance={'a':1.,'b':1.}))
    assert reply.status_code==200,reply.text
    run=reply.json()['path_run_id']
    assert client.get(base+'/paths/'+run).json()['status']=='running'
    assert client.get(base+'/paths/missing').status_code==404
    assert client.get(base+'/state').json()['telemetry']['path']['run_id']==run


def test_wrong_lease_and_replay_are_rejected(tmp_path: Path) -> None:
    """A path cannot bypass the same lease and sequence checks as any move."""
    h=Harness(tmp_path)
    packet=dict(protocol_version=2,session_id=h.owner['session_id'],lease_id='invalid',seq=h.seq+1,
        op='path',action_id='position',request=h.request.model_dump(mode='json'),
        report=h.report.model_dump(mode='json'),tracking_tolerance={'a':1.,'b':1.})
    with pytest.raises(ControlError,match='expired_or_unknown_lease'):h.runtime.command(packet)
    packet['lease_id']=h.runtime.lease(h.owner['session_id'])['lease_id'];packet['seq']=h.seq
    with pytest.raises(ControlError,match='stale_sequence'):h.runtime.command(packet)
    assert not h.runtime.path_execution.active()


def test_waypoint_timeout_stops_route(tmp_path: Path) -> None:
    """The action's timeout remains authoritative for a multi-waypoint route."""
    h=Harness(tmp_path)
    rule=h.runtime.action_execution.package.actions[0].completion
    rule.dwell_s=0.;rule.timeout_s=.06
    h.start();h.advance(5)
    result=h.runtime.path_execution.snapshot()
    assert result['status']=='failed'
    assert result['actions'][0]['status']=='timed_out'
    assert result['completed_waypoints']==0 and not h.runtime.plans


def test_validation_cannot_renew_expired_authority(tmp_path: Path) -> None:
    """A slow path check must not conceal a watchdog or lease timeout."""
    h=Harness(tmp_path)
    prepare=h.runtime.path_execution.prepare
    def slow(*args: object) -> dict:
        """Consume backend time after validating the supplied path."""
        result=prepare(*args);h.now+=1.;return result
    with patch.object(h.runtime.path_execution,'prepare',side_effect=slow):
        with pytest.raises(ControlError,match='path_authority_expired'):h.start()
    assert not h.runtime.plans and not h.runtime.path_execution.active()

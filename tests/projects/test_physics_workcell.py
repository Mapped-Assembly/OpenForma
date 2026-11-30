"""Native execution fidelity, joint continuity, and failure-preserving workcells."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from forma_core.control.mujoco_joints import MujocoJointAdapter, MujocoJointConfiguration
from forma_core.processes.execution.tools import process_runtime_tool
from forma_core.processes.execution.workcell import VirtualWorkcell
from forma_core.processes.execution.physics import nearest_revolute_target, verify_execution_receipt

pytest.importorskip('mujoco')

SCENE = '''<mujoco><option gravity="0 0 0" timestep=".002"/>
<worldbody><body name="base"><geom type="box" pos="0 0 -.2" size=".2 .2 .02"/></body>
<body name="rotor"><joint name="turn" axis="0 0 1" range="-60 60" damping=".1"/>
<geom type="box" pos=".08 0 0" size=".08 .02 .02" mass="1"/></body></worldbody>
<actuator><motor name="drive" joint="turn" ctrllimited="true" ctrlrange="-2 2"/></actuator></mujoco>'''


def fixture(root: Path, scene: str = SCENE, effort: float = 2) -> dict[str, Any]:
    """Declare an unrelated one-axis cell through the public data-only contract."""
    (root/'scene.xml').write_text(scene)
    definition = dict(machine_id='rotor-cell', name='Rotor cell', axes=[dict(
        axis_id='angle', label='Angle', unit='degree', minimum=-45, maximum=45,
        neutral=0, max_rate=90, joint=dict(joint_id='turn', kind='revolute', axis=[0, 0, 1],
        origin_mm=[0, 0, 0], body_ids=['rotor']))])
    config = MujocoJointConfiguration.model_validate(dict(definition=definition, model='scene.xml',
        artifacts=[dict(path='scene.xml', role='mujoco-scene', sha256=hashlib.sha256(scene.encode()).hexdigest())],
        bindings={'angle': dict(joint='turn', actuator='drive', control='pd_torque', kp=10, kd=1, effort_limit=effort)}))
    adapter = MujocoJointAdapter(config, root)
    identity = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
    return dict(action='simulate', mode='virtual', run_id='native-test',
        plan=dict(process=dict(artifact_id='native-test', revision=1, domain='process', schema_version='1.1',
            operations=[dict(operation_id='turn', operation_type='robot_motion', ports=[])],
            steps=[dict(step_id='turn', operation_id='turn')], streams=[]), bindings=[dict(step_id='turn')]),
        submissions={'turn':dict(submission_id='turn', actor='virtual', acknowledged=True,
            evidence=[dict(source_id='scenario', basis='illustrative', title='Native fixture', rationale='Simulation only.')])},
        workcell=dict(machine=dict(definition=definition, model_source='external', adapter=adapter.describe().model_dump(mode='json'),
            actions=[dict(action_id='turn', label='Turn rotor', handler='move', targets={'angle':30}, axes=['angle'],
                rates={'angle':30}, completion=dict(source='simulated', tolerance=.3, dwell_s=.1, timeout_s=4))]),
            physics=dict(configuration=config.model_dump(mode='json'), bodies={'rotor':{'body':'rotor'}, 'base':{'body':'base'}}),
            geometry_sha256='0'*64,
            containers=[dict(container_id='registry',body_id='base',label='Registry',capacity_g=1,contents_g={},center_mm=[0,0,0],radius_mm=1,height_mm=1,color=[0,0,0])],
            phases=[dict(phase_id='turn',step_id='turn',label='Turn rotor',action_id='turn')],
            interactions=dict(entities=[dict(body_id='rotor',kind='actor',actions=['move'],initial_pose_mm=identity),
                dict(body_id='base',kind='fixed',initial_pose_mm=identity)]), frame_interval_s=.1, maximum_duration_s=8))


def test_default_rejects_silent_ideal_fallback() -> None:
    """Legacy declarations cannot silently become physics demonstrations."""
    path = Path(__file__).resolve().parents[2]/'examples/process_runtime/rigid-block-transfer/request.json'
    request = json.loads(path.read_text())
    del request['workcell']['execution_requirement']
    with pytest.raises(ValueError, match='no ideal fallback'):
        process_runtime_tool(request)


def test_native_feedback_and_receipts(tmp_path: Path) -> None:
    """A generic cell completes from stepped physics with coherent body poses."""
    request = fixture(tmp_path)
    result = process_runtime_tool(request, package_root=tmp_path)
    assert result['runtime']['status'] == 'completed'
    assert result['physics']['solver_steps'] > 100
    assert result['physics']['payload_pose_overwrites'] == 0
    assert result['frames'][0]['positions']['angle'] == 0
    assert result['frames'][-1]['positions']['angle'] == pytest.approx(30, abs=.3)
    matrix = result['frames'][-1]['interactions']['poses_mm']['rotor']
    assert matrix[0][0] == pytest.approx(.866, abs=.01)
    verify_execution_receipt(VirtualWorkcell.model_validate(request['workcell']), result)
    bad = deepcopy(result)
    bad['execution']['adapter_id'] = 'forma.ideal'
    with pytest.raises(ValueError, match='fidelity'):
        verify_execution_receipt(VirtualWorkcell.model_validate(request['workcell']), bad)


def test_requires_trusted_root_and_pinned_assets(tmp_path: Path) -> None:
    """Remote JSON cannot select arbitrary host directories or replace native input."""
    request = fixture(tmp_path)
    with pytest.raises(ValueError, match='trusted host'):
        process_runtime_tool(request)
    (tmp_path/'scene.xml').write_text(SCENE+' ')
    with pytest.raises(ValueError, match='hash mismatch'):
        process_runtime_tool(request, package_root=tmp_path)


def test_v1_angle_wrap_is_not_an_accepted_trajectory(tmp_path: Path) -> None:
    """Reject the actual V1 -112 to +209 jump before any physics dispatch."""
    request = fixture(tmp_path)
    w = request['workcell']
    axis = w['machine']['definition']['axes'][0]
    axis.update(minimum=-360, maximum=360, neutral=-112)
    w['physics']['configuration']['definition'] = deepcopy(w['machine']['definition'])
    config = MujocoJointConfiguration.model_validate(w['physics']['configuration'])
    w['machine']['adapter']['configuration_sha256'] = config.sha256
    w['machine']['actions'][0]['targets']['angle'] = 209
    with pytest.raises(ValueError, match='discontinuity'):
        VirtualWorkcell.model_validate(w)
    assert nearest_revolute_target(-112, 209, -170, 170) == -151
    with pytest.raises(ValueError, match='No equivalent'):
        nearest_revolute_target(0, 209, -90, 90)


def test_unbounded_model_is_not_accepted(tmp_path: Path) -> None:
    """An XML extension alone cannot satisfy bounded-joint evidence."""
    request = fixture(tmp_path, SCENE.replace('range="-60 60"', 'limited="false"'))
    with pytest.raises(ValueError, match='explicitly limited'):
        process_runtime_tool(request, package_root=tmp_path)


def test_low_effort_does_not_animate_success(tmp_path: Path) -> None:
    """Insufficient actuation times out instead of writing the requested qpos."""
    result = process_runtime_tool(fixture(tmp_path, effort=.00001), package_root=tmp_path)
    assert result['runtime']['status'] != 'completed'
    assert result['phase_receipts'] == []
    assert abs(result['frames'][-1]['positions']['angle']) < 1
    assert 'timed_out' in result['stop_reason']
    assert 'feedback_completion_timeout' in result['stop_reason']


def test_collision_fault_is_preserved_in_trace(tmp_path: Path) -> None:
    """A model contact that is not authorized stops the run and remains visible."""
    scene = SCENE.replace('</worldbody>', '<body name="obstacle"><geom type="sphere" pos=".15 0 0" size=".03"/></body></worldbody>')
    request = fixture(tmp_path, scene)
    result = process_runtime_tool(request, package_root=tmp_path)
    assert result['runtime']['status'] != 'completed'
    assert result['physics']['failure'] is not None
    assert result['physics']['contacts']


def test_cannot_disable_collision_geometry(tmp_path: Path) -> None:
    """A physically labeled robot cannot use visual-only moving geometry."""
    request = fixture(tmp_path, SCENE.replace('mass="1"', 'mass="1" contype="0" conaffinity="0"'))
    with pytest.raises(ValueError, match='enabled collision geometry'):
        process_runtime_tool(request, package_root=tmp_path)


def test_actor_binding_cannot_point_to_unrelated_body(tmp_path: Path) -> None:
    """Having an MJCF file is insufficient if displayed actors are not its joints."""
    request = fixture(tmp_path)
    request['workcell']['physics']['bodies']['rotor']['body'] = 'base'
    with pytest.raises(ValueError, match='native actuator joint'):
        process_runtime_tool(request, package_root=tmp_path)


def test_unsupported_grasp_cannot_be_asserted(tmp_path: Path) -> None:
    """A symbolic command alone cannot establish physical contact evidence."""
    from forma_core.processes.execution.physics import PhysicsEvidence, WorkcellPhysics
    request = fixture(tmp_path)
    evidence = PhysicsEvidence(WorkcellPhysics.model_validate(request['workcell']['physics']), tmp_path, lambda: 0.)
    with pytest.raises(ValueError, match='two force-bearing'):
        evidence.require_grasp_contact('rotor', 'base')

"""Adversarial evidence checks independent of robot, task and object names."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pytest

from forma_core.mechanics.verification import CausalityPolicy, evaluate
from forma_core.mechanics.verification.models import Check
from forma_core.mechanics.verification.mujoco import MujocoCausalityMonitor, audit_recording
from forma_core.processes.execution.tools import process_runtime_tool

mujoco = pytest.importorskip("mujoco")
SCENE = '''<mujoco><option timestep=".002" gravity="0 0 -9.81"/>
<worldbody><body name="arbitrary-slider"><joint name="travel" type="slide" axis="1 0 0"/>
<geom type="sphere" size=".02" mass="1"/></body>
<body name="free-object" pos="0 0 1"><freejoint/><geom type="sphere" size=".02" mass="1"/></body></worldbody>
<actuator><motor name="arbitrary-drive" joint="travel" forcerange="-2 2"/></actuator></mujoco>'''
ROOT = Path(__file__).resolve().parents[2]


def monitored(scene: str = SCENE) -> tuple:
    """Build a native scene and continuous monitor after initialized forward state."""
    model = mujoco.MjModel.from_xml_string(scene)
    data = mujoco.MjData(model)
    mujoco.mj_forward(model, data)
    monitor = MujocoCausalityMonitor(model, data, hashlib.sha256(scene.encode()).hexdigest())
    return model, data, monitor


def step(model: object, data: object, monitor: MujocoCausalityMonitor) -> None:
    """Preserve the same instrumentation boundary used by the native adapter."""
    monitor.before_step()
    mujoco.mj_step(model, data)
    monitor.after_step()


def test_inventory_cannot_omit_native_sources() -> None:
    """An empty author declaration cannot hide a native actuator."""
    model, data, monitor = monitored()
    data.ctrl[0] = 1.
    step(model, data, monitor)
    report = evaluate(CausalityPolicy(), monitor.evidence())
    assert any(f.source_id == 'actuator:arbitrary-drive' and f.classification == 'unresolved' for f in report.findings)
    assert not report.physically_verified
    assert report.counts['inconsistent'] == 0


def test_external_force_is_discovered_after_start() -> None:
    """Direct body/generalized forces appear even when absent from the declaration."""
    model, data, monitor = monitored()
    step(model, data, monitor)
    data.qfrc_applied[0] = 7.
    data.xfrc_applied[model.body('free-object').id, 1] = 5.
    step(model, data, monitor)
    evidence = monitor.evidence()
    ids = {s.source_id for s in evidence.sources}
    assert {'external:dof:0', 'external:body:free-object'} <= ids
    report = evaluate(CausalityPolicy(), evidence)
    assert all(any(f.source_id == sid and f.classification == 'unresolved' for f in report.findings)
               for sid in ['external:dof:0', 'external:body:free-object'])


def test_state_teleport_is_inconsistent_even_with_assumptions() -> None:
    """An explicitly assumed actuator cannot excuse a direct object pose write."""
    model, data, monitor = monitored()
    step(model, data, monitor)
    data.qpos[0] += .1
    step(model, data, monitor)
    policy = CausalityPolicy(assumptions={'actuator:arbitrary-drive': 'Ideal motor.'})
    report = evaluate(policy, monitor.evidence())
    assert report.classification == 'inconsistent'
    assert any(f.check_id == 'state-discontinuity' and f.classification == 'inconsistent' for f in report.findings)


def test_gravity_and_momentum_do_not_require_motor() -> None:
    """Natural motion is not classified as a state mutation or unexplained actuator."""
    model, data, monitor = monitored()
    initial = data.qpos.copy()
    for _ in range(8):
        step(model, data, monitor)
    assert not np.array_equal(initial, data.qpos)
    report = evaluate(CausalityPolicy(), monitor.evidence())
    assert report.counts['inconsistent'] == 0
    assert any(f.check_id == 'state-discontinuity' and f.classification == 'supported' for f in report.findings)
    assert any(f.check_id == 'momentum-balance' and f.classification == 'unresolved' for f in report.findings)


def test_hidden_gravity_change_is_not_a_new_valid_force_source() -> None:
    """Changing a field or motor parameter requires more than a stable source name."""
    model, data, monitor = monitored()
    step(model, data, monitor)
    model.opt.gravity[0] = 100.
    step(model, data, monitor)
    report = evaluate(CausalityPolicy(), monitor.evidence())
    assert report.classification == 'inconsistent'
    assert any('model.gravity' in f.reason for f in report.findings)


def test_ideal_attachment_activation_is_reported_as_assumed() -> None:
    """Dynamic equality retention cannot silently become a verified fastener."""
    scene = SCENE.replace('</worldbody>', '</worldbody><equality><weld name="hidden-lock" body1="free-object" active="false"/></equality>')
    model, data, monitor = monitored(scene)
    step(model, data, monitor)
    data.eq_active[0] = True
    step(model, data, monitor)
    report = evaluate(CausalityPolicy(assumptions={'equality:hidden-lock': 'Ideal fastener.'}), monitor.evidence())
    findings = [f for f in report.findings if f.check_id == 'attachment-justification' and f.source_id == 'equality:hidden-lock']
    assert len(findings) == 1 and findings[0].classification == 'assumed'
    assert findings[0].time_s == pytest.approx(.002)


def test_assumption_does_not_override_capacity_contradiction() -> None:
    """Out-of-bounds recorded effort stays inconsistent regardless of declared idealization."""
    model, data, monitor = monitored()
    step(model, data, monitor)
    evidence = monitor.evidence()
    source = next(s for s in evidence.sources if s.kind == 'actuator')
    source.observed_effort_range = (-3., 3.)
    report = evaluate(CausalityPolicy(assumptions={source.source_id: 'Abstract drive.'}), evidence)
    assert report.classification == 'inconsistent'
    assert any(f.check_id == 'force-and-torque-capacity' and f.classification == 'inconsistent' for f in report.findings)


def test_declared_assumptions_are_not_physical_proof() -> None:
    """Labels and resolved source identities can acknowledge, but never prove, a mechanism."""
    model, data, monitor = monitored()
    step(model, data, monitor)
    report = evaluate(CausalityPolicy(assumptions={'actuator:arbitrary-drive': 'motor', 'native:joint-tree': 'bolted base'}), monitor.evidence())
    assert {f.source_id for f in report.findings if f.classification == 'assumed'} == {'actuator:arbitrary-drive', 'native:joint-tree'}
    assert not report.physically_verified


def test_subset_version_and_configuration_integrity() -> None:
    """Removing difficult checks cannot yield full physical verification."""
    model, data, monitor = monitored()
    step(model, data, monitor)
    report = evaluate(CausalityPolicy(checks=[Check(id='state-discontinuity')]), monitor.evidence())
    assert report.classification == 'supported'
    assert not report.physically_verified
    with pytest.raises(ValueError):
        CausalityPolicy(checks=[])
    with pytest.raises(ValueError):
        Check(id='energy-accounting', version=2)
    with pytest.raises(ValueError, match='configuration hash'):
        evaluate(CausalityPolicy(configuration_sha256='0'*64), monitor.evidence())


def test_recording_cannot_reconstruct_missing_force_evidence(tmp_path: Path) -> None:
    """A sampled replay is explicitly weaker than an instrumented live run."""
    model, data, monitor = monitored()
    scene = tmp_path/'scene.xml'; scene.write_text(SCENE)
    recording = tmp_path/'rollout.npz'
    np.savez(recording, time=[0., .04], qpos=[data.qpos, data.qpos], qvel=[data.qvel, data.qvel],
             ctrl=[data.ctrl, data.ctrl], eq_active=[data.eq_active, data.eq_active])
    evidence = audit_recording(scene, recording)
    assert not evidence.inventory_complete
    assert not evidence.state_monitor_complete
    assert all(s.observed_effort_range is None for s in evidence.sources)
    assert not evaluate(CausalityPolicy(), evidence).physically_verified


def block_request() -> dict:
    """Load the existing independent workcell, preserving its process topology."""
    return json.loads((ROOT/'examples/process_runtime/rigid-block-transfer/request.json').read_text())


def test_kinematic_workflow_completion_is_not_force_verification() -> None:
    """The existing successful transfer remains complete but gains honest force findings."""
    request = block_request()
    request['workcell']['physical_policy'] = CausalityPolicy().model_dump(mode='json')
    result = process_runtime_tool(request)
    assert result['runtime']['status'] == 'completed'
    assert result['physical_verification'] == 'unresolved'
    assert not result['physical_verification_report']['physically_verified']
    assert any(s['kind'] == 'grasp' for s in result['physical_verification_evidence']['sources'])


def test_required_force_proof_blocks_before_dispatch() -> None:
    """No actions or inventory mutations occur when required evidence cannot be supplied."""
    request = block_request()
    request['workcell']['physical_policy'] = CausalityPolicy(completion='require-supported').model_dump(mode='json')
    with patch('forma_core.processes.execution.workcell.IdealMachineHost') as host:
        with pytest.raises(ValueError, match='requires supported evidence'):
            process_runtime_tool(request)
        host.assert_not_called()


def test_native_adapter_exports_policy_findings(tmp_path: Path) -> None:
    """The actual MachineRuntime adapter instruments steps, not only offline helpers."""
    from forma_core.control.mujoco_joints import MujocoJointAdapter, MujocoJointConfiguration
    scene = tmp_path/'scene.xml'; scene.write_text(SCENE)
    config = MujocoJointConfiguration.model_validate(dict(
        definition=dict(machine_id='unrelated', name='Independent slider', axes=[dict(
            axis_id='travel', label='Travel', unit='mm', minimum=-10., maximum=10., neutral=0., max_rate=20.)]),
        model='scene.xml', artifacts=[dict(path='scene.xml', role='mujoco-scene', sha256=hashlib.sha256(scene.read_bytes()).hexdigest())],
        bindings={'travel': dict(joint='travel', actuator='arbitrary-drive', control='pd_torque', kp=10., kd=1., effort_limit=2.)},
        physical_policy=CausalityPolicy().model_dump(mode='json')))
    now = [0.]
    adapter = MujocoJointAdapter(config, tmp_path, clock=lambda: now[0])
    adapter.apply({'travel': 5.}, True)
    now[0] = .02
    feedback = adapter.read()
    report = feedback.diagnostics.details['physical_verification']
    assert report['classification'] == 'unresolved'
    assert adapter.causality.evidence().physics_steps == 10
    adapter.data.qpos[0] += .1
    now[0] = .04
    assert adapter.read().diagnostics.details['physical_verification']['classification'] == 'inconsistent'
    config.physical_policy = CausalityPolicy(completion='require-supported')
    with pytest.raises(ValueError, match='requires supported evidence'):
        MujocoJointAdapter(config, tmp_path)

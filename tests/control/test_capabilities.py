"""Discovery must share dispatch contracts without executing or inventing tasks."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from forma_core.control import ControlError, MachineRuntime, VirtualAdapter
from forma_core.control.capabilities import discover_capabilities, discover_declared_package, discover_package, render_capabilities
from forma_core.control.models import MachineDefinition
from forma_core.control.package import MachinePackage, AdapterContract
from tests.control.test_package import package_fixture
from tests.control.test_runtime import definition


def test_bootstrap_from_bindings_without_existing_actions() -> None:
    """A machine can discover candidates before it has an authored action package."""
    machine = definition(); adapter = VirtualAdapter(machine)
    report = discover_capabilities(machine, adapter.describe(), installed_adapter=adapter)
    assert report.status == 'complete' and report.adapter_verified
    assert len(report.capabilities) == 2
    for item in report.capabilities:
        assert item.origin == 'derived' and not item.registered
        assert item.action.parameters['position'].unit == 'mm'
        assert item.relationships[0]['actuator'] == item.action.axes[0]
        assert 'author_action' in {p.code for p in item.prerequisites}
    assert not report.execution_verified


def test_native_component_relationships_and_declared_actions() -> None:
    """Keep native component/joint IDs and distinguish authored from derived actions."""
    package = package_fixture()
    report = discover_declared_package(package)
    assert report.package_sha256 == package.sha256
    declared, derived = report.capabilities
    assert declared.registered and declared.action.action_id == 'position'
    assert derived.origin == 'derived' and not derived.registered
    relation = derived.relationships[0]
    assert relation['joint_id'] == 'native-slide'
    assert relation['parent_component'] == 'base-component'
    assert relation['child_component'] == 'slide-component'
    assert relation['native_child_shape'] == 'slide-shape'
    assert not report.adapter_verified
    assert next(p for p in declared.prerequisites if p.code == 'installed_adapter').state == 'unverified'


def test_no_read_apply_tick_or_registration() -> None:
    """Discovery reads contracts only; it cannot acquire control or alter live state."""
    package = package_fixture(); adapter = VirtualAdapter(package.definition)
    runtime = MachineRuntime(package.definition, adapter, package=package)
    before = package.model_dump_json(), runtime.owner, dict(adapter.positions)
    with patch.object(adapter, 'read', side_effect=AssertionError('read forbidden')), \
         patch.object(adapter, 'apply', side_effect=AssertionError('apply forbidden')), \
         patch.object(runtime, 'tick', side_effect=AssertionError('tick forbidden')):
        report = discover_declared_package(package, installed_adapter=adapter)
    assert report.status == 'complete'
    assert before == (package.model_dump_json(), runtime.owner, dict(adapter.positions))
    assert set(runtime.action_execution.actions) == {'position'}


@pytest.mark.parametrize('handler', ['grasp', 'seal', 'transfer-material', 'tool_move'])
def test_unsupported_handlers_are_not_inferred_from_labels(handler: str) -> None:
    """Names such as gripper or conveyor cannot supply an absent execution handler."""
    package = package_fixture(); package.definition.name = 'gripper conveyor sealer'
    report = discover_declared_package(package, required_handlers=(handler,))
    assert report.status == 'blocked'
    assert any(f.code == 'handler_unsupported' and f.component_refs == [handler] for f in report.findings)
    assert all(c.action.handler == 'move' for c in report.capabilities)


def test_requirements_distinguish_candidate_and_registered_actions() -> None:
    """A suggested ID and an absent observation remain explicit blockers."""
    package = package_fixture()
    report = discover_declared_package(package, required_actions=('candidate-move-x',), required_observations=('seal_quality',))
    assert {f.code for f in report.findings} == {'action_not_declared', 'observation_unsupported'}
    assert discover_declared_package(package, required_actions=('position',), required_handlers=('move',)).status == 'complete'


def test_adapter_mismatch_uses_runtime_validator() -> None:
    """Discovery and runtime both refuse a different installed channel mapping."""
    package = package_fixture(); adapter = VirtualAdapter(package.definition)
    contract = adapter.describe(); contract.actuators['x'] = 'different-channel'
    with patch.object(adapter, 'describe', return_value=contract):
        assert discover_declared_package(package, installed_adapter=adapter).status == 'blocked'
        with pytest.raises(ValueError, match='binding'):
            MachineRuntime(package.definition, adapter, package=package)


def test_tool_handler_needs_implementation_but_never_invokes_ik() -> None:
    """Declared tool actions preserve workspace bounds; no IK workspace is invented."""
    package = package_fixture(); raw = package.model_dump(mode='json')
    raw['adapter']['handlers'] = ['move', 'tool_move']
    raw['actions'] = [dict(action_id='reach', label='Reach', handler='tool_move', axes=['x'], rates={'x': 10.},
        parameters={k:dict(unit='mm', minimum=-1., maximum=1.) for k in ['x','y','z']},
        tool_parameters=['x','y','z'], completion={'source':'simulated'})]
    package = MachinePackage.model_validate(raw)
    class ToolAdapter:
        """An inspectable adapter whose IK must not run during discovery."""
        def describe(self) -> AdapterContract:
            """Return the authored contract."""
            return package.adapter
    adapter = ToolAdapter()
    assert discover_declared_package(package, installed_adapter=adapter).status == 'blocked'
    adapter.inverse_kinematics = lambda _: (_ for _ in ()).throw(AssertionError('IK forbidden'))
    report = discover_declared_package(package, installed_adapter=adapter)
    assert report.status == 'complete'
    assert [c.action.handler for c in report.capabilities] == ['tool_move','move']
    assert 'target_ik' in {p.code for p in report.capabilities[0].prerequisites}


def test_observation_conditions_are_preserved() -> None:
    """Expose exact required signals/types/units instead of fabricated completion."""
    package = package_fixture(); raw = package.model_dump(mode='json')
    raw['adapter']['observations'] = {'support':dict(path=['contact','force'],value_type='number',unit='N')}
    raw['actions'][0]['completion']['conditions'] = [dict(observation='support',operator='gte',value=.1)]
    report = discover_declared_package(MachinePackage.model_validate(raw), required_observations=('support',))
    requirement = report.capabilities[0].observation_requirements[0]
    assert requirement['specification']['unit'] == 'N'
    assert requirement['condition']['value'] == .1
    assert report.capabilities[1].observation_requirements == []


def test_candidate_id_collision_does_not_override_authored_action() -> None:
    """Namespaces and generated IDs cannot accidentally dispatch an existing action."""
    package = package_fixture(); package.actions[0].action_id = 'candidate-move-x'
    report = discover_declared_package(package)
    assert report.capabilities[0].action.action_id != report.capabilities[1].action.action_id
    assert len({c.capability_id for c in report.capabilities}) == 2


def test_candidate_requires_authoring_then_uses_existing_execution() -> None:
    """An explicitly adopted template runs through ordinary lease/feedback gating."""
    package = package_fixture(); candidate = discover_declared_package(package).capabilities[1].action
    now = 0.; runtime = MachineRuntime(package.definition, package=package, clock=lambda: now)
    owner = runtime.claim('test'); seq = 0
    def send(op: str, **values: object) -> dict:
        """Use the existing command protocol, including real runtime leases."""
        nonlocal seq
        seq += 1
        return runtime.command(dict(protocol_version=2,session_id=owner['session_id'],
            lease_id=runtime.lease(owner['session_id'])['lease_id'],seq=seq,op=op,**values))
    send('arm')
    with pytest.raises(ControlError, match='unsupported_action'):
        send('action', action_id=candidate.action_id, parameters={'position':5.})
    raw = package.model_dump(mode='json'); raw['actions'].append(candidate.model_dump(mode='json'))
    adopted = MachinePackage.model_validate(raw)
    assert adopted.sha256 != package.sha256
    runtime = MachineRuntime(adopted.definition, package=adopted, clock=lambda: now)
    owner = runtime.claim('test'); seq = 0; send('arm')
    reply = send('action', action_id=candidate.action_id, parameters={'position':5.})
    for _ in range(50):
        now += .02; send('heartbeat')
    assert runtime.action_execution.snapshot(reply['run_id'])['status'] == 'completed'
    assert runtime.action_execution.snapshot(reply['run_id'])['evidence']['positions']['x'] == 5.


def test_limits_and_revision_changes_are_not_cached() -> None:
    """Changed limits and requirements produce fresh templates and fingerprints."""
    machine = definition(); adapter = VirtualAdapter(machine)
    first = discover_capabilities(machine, adapter.describe())
    machine.axes[0].maximum = 12.
    second = discover_capabilities(machine, adapter.describe())
    assert first.discovery_sha256 != second.discovery_sha256
    assert second.capabilities[0].action.parameters['position'].maximum == 12.
    third = discover_capabilities(machine, adapter.describe(), required_handlers=('grasp',))
    assert third.discovery_sha256 != second.discovery_sha256


def test_physical_contract_keeps_measured_provenance() -> None:
    """Physical metadata never becomes simulated evidence or authorizes actuation."""
    machine = definition(); machine.backend = 'physical'
    contract = VirtualAdapter(machine).describe(); contract.mode = 'physical'; contract.evidence = 'hardware-measurement'
    report = discover_capabilities(machine, contract)
    assert report.status == 'complete' and not report.adapter_verified
    assert all(c.action.completion.source == 'measured' for c in report.capabilities)
    assert not report.execution_verified


def test_file_tamper_and_missing_inputs(tmp_path: Path) -> None:
    """Package artifact integrity and invalid inputs remain blocking."""
    raw = package_fixture().model_dump(mode='json')
    artifact = tmp_path/'part.txt'; artifact.write_text('pinned')
    raw['artifacts'] = [dict(path='part.txt',role='source',sha256=hashlib.sha256(artifact.read_bytes()).hexdigest())]
    path = tmp_path/'package.json';path.write_text(json.dumps(raw))
    assert discover_package(path).artifacts_verified
    artifact.write_text('changed')
    assert discover_package(path).status == 'blocked'
    assert discover_package(tmp_path/'missing').findings[0].classification == 'missing'
    path.write_text('[]'); assert discover_package(path).status == 'blocked'
    path.write_text('{'); assert discover_package(path).status == 'blocked'


def test_package_revision_race_is_blocked(tmp_path: Path) -> None:
    """A revised declaration cannot retain an artifact-verification flag."""
    from forma_core.control.capabilities import load_machine_package as loader
    path = tmp_path/'package.json'; path.write_text(package_fixture().model_dump_json())
    calls = 0
    def changing_loader(file: Path) -> MachinePackage:
        """Edit the original after the first validated read."""
        nonlocal calls
        result = loader(file); calls += 1
        if calls == 1: path.write_text(path.read_text()+'\n')
        return result
    with patch('forma_core.control.capabilities.load_machine_package', side_effect=changing_loader):
        report = discover_package(path)
    assert report.status == 'blocked' and not report.artifacts_verified


def test_cli_reports_unsupported_and_candidates(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """CLI JSON/human surfaces agree and use a nonzero exit for unmet requests."""
    from forma_core.cli.main import main
    path = tmp_path/'package.json';path.write_text(package_fixture().model_dump_json())
    assert main(['machine','capabilities',str(path)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert len(report['capabilities']) == 2 and not report['execution_verified']
    assert main(['machine','capabilities',str(path),'--require-handler','grasp','--human']) == 2
    assert 'handler_unsupported' in capsys.readouterr().out


def test_native_discovery_does_not_step_physics(tmp_path: Path) -> None:
    """Inspect a real mixed-unit native adapter without reading/advancing its loop."""
    from tests.control.test_mujoco_joints import declaration
    from forma_core.control.mujoco_joints import MujocoJointAdapter, MujocoJointConfiguration
    adapter = MujocoJointAdapter(MujocoJointConfiguration.model_validate(declaration(tmp_path)), tmp_path)
    qpos = adapter.data.qpos.copy()
    with patch('mujoco.mj_step', side_effect=AssertionError('step forbidden')), \
         patch.object(adapter,'read',side_effect=AssertionError('read forbidden')):
        report = discover_capabilities(adapter.definition(),adapter.describe(),installed_adapter=adapter)
    assert report.status == 'complete' and report.adapter_verified
    assert {c.action.parameters['position'].unit for c in report.capabilities} == {'degree','mm'}
    assert (adapter.data.qpos == qpos).all() and adapter.data.time == 0.
    adapter.close()


def test_no_move_template_for_tool_only_adapter() -> None:
    """Tool support cannot invent an IK workspace or advertise unsupported move."""
    machine = definition(); contract = VirtualAdapter(machine).describe(); contract.handlers = ['tool_move']
    report = discover_capabilities(machine, contract)
    assert report.status == 'complete' and report.capabilities == []
    assert 'Execution verified: False' in render_capabilities(report)

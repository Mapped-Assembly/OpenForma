"""Execution readiness preserves existing contracts and refuses unsupported claims."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from unittest.mock import patch

import pytest
from forma_core.control.readiness import execution_readiness, render_readiness, validation_report_draft
from forma_core.control.cad_contract import CadMachineBuild


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Copy a declarative conveyor; no readiness logic depends on its name."""
    source = Path(__file__).parents[1] / 'fixtures' / 'cad_runtime' / 'conveyor'
    shutil.copytree(source, tmp_path / 'project')
    return tmp_path / 'project' / 'request.json'


def edit(path: Path, change: dict) -> None:
    """Update a declaration without changing any evaluator or physics policy."""
    raw = json.loads(path.read_text())
    raw.update(change)
    path.write_text(json.dumps(raw))


def codes(report: object) -> set[str]:
    """Extract stable identifiers for assertions independent of prose messages."""
    return {item.code for item in report.findings}


def test_collects_independent_missing_inputs(project: Path) -> None:
    """Report every independent missing mapping, file and drive before native work."""
    raw = json.loads(project.read_text())
    raw['step_files'].pop('geom_left')
    raw['step_files']['geom_right'] = 'absent.step'
    raw['drives'].pop('left')
    project.write_text(json.dumps(raw))
    with patch('forma_core.control.cad_mujoco.build_cad_mujoco', side_effect=AssertionError('native work must not run')):
        report = execution_readiness(project)
    assert report.status.value == 'blocked'
    assert {'step_mapping_missing', 'step_file_missing', 'drive_missing', 'native_blocked'} <= codes(report)
    assert all(f.classification == 'missing' for f in report.findings if f.code in {'step_mapping_missing', 'step_file_missing', 'drive_missing'})
    assert not report.execution_verified
    assert 'schema-and-declared-references' not in report.completed_checks


def test_valid_initialization_never_steps_physics(project: Path) -> None:
    """Check native readiness without leases, motion or persistent build outputs."""
    before = sorted(str(p.relative_to(project.parent)) for p in project.parent.rglob('*'))
    with patch('mujoco.mj_step', side_effect=AssertionError('Preflight must not step physics')):
        report = execution_readiness(project, require_free_bodies=('payload',), require_observations=('body:payload:x_mm',))
    assert report.status.value == 'ready'
    assert report.native_initialization_verified and not report.execution_verified
    assert {'task_not_executed', 'hardware_not_verified', 'density_assumed'} <= codes(report)
    assert before == sorted(str(p.relative_to(project.parent)) for p in project.parent.rglob('*'))
    assert validation_report_draft(report).findings


def test_missing_backend_is_unavailable(project: Path) -> None:
    """Missing MuJoCo must not silently select an ideal adapter."""
    import importlib.util
    original = importlib.util.find_spec
    with patch('importlib.util.find_spec', side_effect=lambda name: None if name == 'mujoco' else original(name)):
        report = execution_readiness(project)
    assert report.status.value == 'blocked'
    assert any(f.classification == 'unavailable' and f.component_refs == ['mujoco'] for f in report.findings)
    assert not report.native_initialization_verified


def test_static_scope_and_unknown_claims(project: Path) -> None:
    """Static success cannot become an implicit task/hardware verification pass."""
    report = execution_readiness(project, static_only=True)
    assert report.status.value == 'ready' and report.scope == 'declarations'
    assert not report.native_initialization_verified
    for requirement in ['task-completion', 'hardware-verification']:
        result = execution_readiness(project, static_only=True, require_evidence=requirement)
        assert result.status.value == 'blocked'
        assert any(f.blocking and f.classification == 'unverified' for f in result.findings)
    result = execution_readiness(project, static_only=True, require_observations=('body:payload:x_mm',))
    assert result.status.value == 'blocked'


def test_fixed_payload_requires_explicit_mobility(project: Path) -> None:
    """Reuse the CAD mobility declaration instead of inferring movement from labels."""
    edit(project, {'free_bodies': []})
    report = execution_readiness(project, require_free_bodies=('payload',))
    assert report.status.value == 'blocked'
    failure = next(f for f in report.findings if f.code == 'free_body_required')
    assert failure.component_refs == ['payload']
    assert failure.owner == 'control.mobility'


def test_unknown_observation_and_action_do_not_pass(project: Path) -> None:
    """Supported joint execution does not imply arbitrary task capabilities."""
    report = execution_readiness(project, require_observations=('sealing_quality',))
    assert report.status.value == 'blocked'
    assert 'observation_unsupported' in codes(report)
    assert report.native_initialization_verified
    result = execution_readiness(project, require_actions=('seal-carton',))
    assert 'action_missing' in codes(result)
    assert not result.native_initialization_verified


def test_changed_asset_invalidates_fingerprint(project: Path) -> None:
    """Keep request revision unchanged while changing referenced CAD bytes."""
    before = execution_readiness(project, static_only=True)
    asset = project.parent / 'payload.step'
    asset.write_bytes(asset.read_bytes() + b'\n')
    after = execution_readiness(project, static_only=True)
    assert before.input_sha256 == after.input_sha256
    assert before.input_fingerprint != after.input_fingerprint
    assert before.artifacts['payload.step'] != after.artifacts['payload.step']


def test_path_escape_is_not_read(project: Path) -> None:
    """A declaration cannot fingerprint files outside its package."""
    raw = json.loads(project.read_text())
    raw['step_files']['geom_payload'] = '../outside.step'
    project.write_text(json.dumps(raw))
    report = execution_readiness(project, static_only=True)
    assert 'step_path_invalid' in codes(report)
    assert '../outside.step' not in report.artifacts


def test_schema_errors_and_missing_input(project: Path) -> None:
    """Missing/invalid JSON contracts still return a report, not success or traceback."""
    raw = json.loads(project.read_text())
    raw['drives']['left']['kp'] = -1
    raw['drives']['right']['max_rate'] = 0
    project.write_text(json.dumps(raw))
    report = execution_readiness(project)
    assert len([f for f in report.findings if f.code.startswith('schema.')]) == 2
    assert report.status.value == 'blocked'
    assert 'input_missing' in codes(execution_readiness(project.parent / 'missing.json'))
    project.write_text('[]')
    assert execution_readiness(project).status.value == 'blocked'


def test_pinned_native_assets_are_checked(project: Path) -> None:
    """Native configuration checks identify tampering without instantiating physics."""
    from forma_core.control.cad_mujoco import build_cad_mujoco
    output = project.parent / 'bundle'
    build_cad_mujoco(CadMachineBuild.model_validate_json(project.read_text()), project.parent, output)
    config = output / 'machine.json'
    assert execution_readiness(config).status.value == 'ready'
    mesh = next(output.glob('*.stl'))
    mesh.write_bytes(mesh.read_bytes() + b'tampered')
    report = execution_readiness(config)
    assert report.status.value == 'blocked'
    assert 'artifact_hash' in codes(report)
    assert not report.native_initialization_verified


def test_underpowered_neutral_witness_is_structured(tmp_path: Path) -> None:
    """Load/effort failures expose IDs, units and values without regex extraction."""
    from tests.control.test_physical_handoff import request
    spec = request(tmp_path)
    spec.drives['travel'].effort_limit = 0.001
    path = tmp_path / 'request.json'
    path.write_text(spec.model_dump_json())
    report = execution_readiness(path)
    failure = next(f for f in report.findings if f.code == 'neutral_gravity_effort')
    assert failure.classification == 'infeasible'
    assert failure.owner == 'control.actuation'
    assert failure.component_refs == ['travel', 'slide']
    assert failure.evidence['unit'] == 'N'
    assert failure.evidence['required_effort'] > failure.evidence['upper']


def test_cli_reports_json_and_human(project: Path, capsys: pytest.CaptureFixture) -> None:
    """Both views share scoped outcomes and deterministic blocked exit status."""
    from forma_core.cli.main import main
    assert main(['machine', 'readiness', str(project), '--static-only']) == 0
    report = json.loads(capsys.readouterr().out)
    assert report['execution_verified'] is False
    assert main(['machine', 'readiness', str(project), '--static-only', '--require-evidence', 'task-completion', '--human']) == 2
    text = capsys.readouterr().out
    assert 'declarations: blocked' in text and 'task_not_executed' in text


def test_changing_inputs_during_inspection_are_blocked(project: Path) -> None:
    """An apparently valid native check cannot certify a concurrently changed input."""
    from forma_core.control.cad_mujoco import build_cad_mujoco
    def changing_build(*args: object, **kwargs: object) -> Path:
        """Change only source bytes after the native bundle was built."""
        result = build_cad_mujoco(*args, **kwargs)
        asset = project.parent / 'payload.step'
        asset.write_bytes(asset.read_bytes() + b'\n')
        return result
    with patch('forma_core.control.cad_mujoco.build_cad_mujoco', side_effect=changing_build):
        report = execution_readiness(project)
    assert report.status.value == 'blocked'
    assert not report.native_initialization_verified
    assert 'input_revision_changed' in codes(report)


def test_complete_machine_package_reuses_native_contract(project: Path) -> None:
    """Package actions, transitive artifacts and exact adapter identity are checked."""
    import hashlib
    from forma_core.control.cad_mujoco import build_cad_mujoco
    from forma_core.control.mujoco_joints import MujocoJointAdapter, load_mujoco_configuration
    output = project.parent / 'bundle'
    build_cad_mujoco(CadMachineBuild.model_validate_json(project.read_text()), project.parent, output)
    adapter = MujocoJointAdapter(load_mujoco_configuration(output / 'machine.json'), output)
    action = dict(action_id='deliver', label='Deliver', handler='move', axes=['left'], targets={'left': 100},
                  rates={'left': 20}, completion=dict(source='simulated'))
    package = dict(format='forma.machine-package', definition=adapter.definition().model_dump(mode='json'),
        model_source='external', adapter=adapter.describe().model_dump(mode='json'), actions=[action],
        artifacts=[dict(path='bundle/machine.json', role='mujoco-joints', sha256=hashlib.sha256((output / 'machine.json').read_bytes()).hexdigest())])
    path = project.parent / 'package.json';path.write_text(json.dumps(package))
    report = execution_readiness(path, require_actions=('deliver',), require_free_bodies=('payload',))
    assert report.status.value == 'ready'
    assert 'bundle/mesh-0.stl' in report.artifacts
    package['artifacts'] = [];path.write_text(json.dumps(package))
    report = execution_readiness(path)
    assert any(f.code == 'native_adapter_artifact' and f.classification == 'missing' for f in report.findings)


def test_backend_exceptions_do_not_become_infeasibility(project: Path) -> None:
    """Unexpected kernel failure remains an error, not a physical verdict."""
    with patch('forma_core.control.cad_mujoco.build_cad_mujoco', side_effect=RuntimeError('kernel failure')):
        report = execution_readiness(project)
    assert any(f.classification == 'error' and f.code == 'inspection_error' for f in report.findings)
    assert not any(f.classification == 'infeasible' for f in report.findings)

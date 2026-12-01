"""Synthetic declarative compatibility cases; never vendor or hardware evidence."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from examples.electronics.generic_axis import example
from forma_core.control.mechatronics import MechatronicContract, validate_mechatronics
from forma_core.control.models import MachineDefinition
from forma_core.control.readiness import execution_readiness
from forma_core.domains.base import fingerprint


def fixture() -> tuple[MechatronicContract, MachineDefinition]:
    """Use existing electrical contracts with explicit synthetic continuous ratings."""
    ir, machine, _ = example()
    ir.harnesses = []  # Logical-net compatibility does not claim physical harness qualification.
    ir.parts[2].engineering.motor.continuous_current_limit_a = 2
    ir.parts[2].engineering.motor.maximum_speed_rad_s = 10
    contract = MechatronicContract(machine_sha256=fingerprint(machine), electrical=ir, drives=[dict(
        axis_id='shaft', motor_object_id='motor-1', controller_object_id='controller-1',
        power_domain_id='input', motor_model='brushed-dc', transmission_ref='gear-1',
        transmission_source=ir.parts[2].engineering.motor.source,
        gear_ratio=2, gear_efficiency=0.5, output_torque_limit_nm=0.5)])
    return contract, machine


def evaluate(contract: MechatronicContract, machine: MachineDefinition) -> list:
    """Evaluate the same native torque envelope for each declared fixture axis."""
    return validate_mechatronics(contract, machine, {a.axis_id: 0.1 for a in machine.axes})


def test_valid_rectangle_and_hand_calculation() -> None:
    """Use full torque and speed together, retaining gearbox and copper losses."""
    c, m = fixture()
    assert evaluate(c, m) == []
    c.electrical.power_domains[0].loads[0].on_power_w = 0.1
    f = next(f for f in evaluate(c, m) if f.code == 'driver_load_understated')
    expected = (0.1 * math.radians(30) * 2 + 1.1) * 1.1 / 0.8
    assert f.evidence['required_w'] == pytest.approx(expected)


@pytest.mark.parametrize('field', ['gear_ratio', 'gear_efficiency', 'output_torque_limit_nm', 'transmission_source'])
def test_unknown_transmission_blocks(field: str) -> None:
    """Unknown transmission properties never become ideal unity defaults."""
    c, m = fixture(); setattr(c.drives[0], field, None)
    assert any(f.code == 'drive_rating_unknown' and f.blocking for f in evaluate(c, m))


@pytest.mark.parametrize('field,value,code', [
    ('continuous_current_limit_a', 0.5, 'motor_continuous_current'),
    ('maximum_speed_rad_s', 0.1, 'motor_speed'),
    ('continuous_current_limit_a', None, 'drive_rating_unknown'),
    ('source', None, 'motor_estimate_unknown'),
])
def test_motor_ratings(field: str, value: float | None, code: str) -> None:
    """Finite declarations, unknown source facts and true rating failures differ."""
    c, m = fixture(); setattr(c.electrical.parts[2].engineering.motor, field, value)
    assert code in {f.code for f in evaluate(c, m)}


def test_gear_driver_and_bus_failures_are_separate() -> None:
    """Collect rating witnesses without hiding a source overload behind a driver."""
    c, m = fixture()
    c.drives[0].output_torque_limit_nm = 0.01
    driver = c.electrical.parts[1].engineering.controller
    driver.motor_current_limit_a = 0.2; driver.bus_current_limit_a = 0.01
    c.electrical.power_domains[0].current_limit_a = 0.1
    codes = {f.code for f in evaluate(c, m)}
    assert {'transmission_torque', 'drive.motor_current', 'drive.bus_current', 'electrical.power_overload'} <= codes


def test_voltage_headroom() -> None:
    """A high motor speed can exceed bus voltage despite acceptable shaft torque."""
    c, m = fixture(); c.drives[0].gear_ratio = 100
    assert 'drive.required_motor_voltage' in {f.code for f in evaluate(c, m)}


def test_stale_machine_and_missing_chain() -> None:
    """A different machine revision and an unbound axis cannot inherit a pass."""
    c, m = fixture(); m.axes[0].max_rate = 31
    assert evaluate(c, m)[0].code == 'machine_revision'
    c, m = fixture(); c.drives = []
    assert 'drive_chain_missing' in {f.code for f in evaluate(c, m)}


@pytest.mark.parametrize('kind', ['linear', 'bldc', 'stepper'])
def test_unsupported_drives(kind: str) -> None:
    """Never infer a linear conversion or apply DC equations to phase-current drives."""
    c, m = fixture()
    if kind == 'linear':
        m.axes[0].unit = 'mm'; c.machine_sha256 = fingerprint(m)
    else:
        c.drives[0].motor_model = kind
    expected = ('linear_transmission_missing', 'missing') if kind == 'linear' else ('drive_model', 'unsupported')
    assert any((f.code, f.classification) == expected for f in evaluate(c, m))


def test_unknown_native_cap_and_nonfinite_ratings() -> None:
    """Unbounded runtime forces and nonphysical declarations cannot qualify."""
    c, m = fixture()
    assert any(f.code == 'drive_rating_unknown' for f in validate_mechatronics(c, m, {'shaft': None}))
    for value in [0, -1, float('inf'), float('nan')]:
        c, m = fixture(); c.drives[0].gear_ratio = value
        with pytest.raises(ValidationError): evaluate(c, m)


def test_missing_electrical_connections() -> None:
    """A named motor/controller pair needs actual output and return net paths."""
    c, m = fixture(); c.electrical.nets.pop()
    assert 'motor_driver_connection' in {f.code for f in evaluate(c, m)}
    c, m = fixture(); c.electrical.nets.pop(1)
    assert 'driver_supply_return' in {f.code for f in evaluate(c, m)}
    c, m = fixture(); c.electrical.runtime_bindings = []
    assert 'motor_axis_binding' in {f.code for f in evaluate(c, m)}
    c, m = fixture(); c.electrical.power_domains[0].loads = []
    assert 'driver_power_binding' in {f.code for f in evaluate(c, m)}


@pytest.mark.parametrize('linear_kind', [None, 'screw', 'belt'])
def test_parallel_axes_share_source_without_diversity_credit(linear_kind: str | None) -> None:
    """A second independent output adds simultaneous load to the same source."""
    c, m = fixture()
    axis = m.axes[0].model_copy(deep=True); axis.axis_id = 'second'; axis.component_ref = 'M2'; m.axes.append(axis)
    for obj, ref in [('controller-1', 'C2'), ('motor-1', 'M2')]:
        component = next(o for o in c.electrical.components if o.object_id == obj).model_copy(deep=True)
        component.object_id = obj.replace('-1', '-2'); component.ref_des = ref
        c.electrical.components.append(component)
    for net in c.electrical.nets[:2]:
        endpoint = next(p for p in net.pins if p.ref_des == 'C1').model_copy(deep=True)
        endpoint.ref_des = 'C2'; net.pins.append(endpoint)
    for net in list(c.electrical.nets[2:]):
        copy = net.model_copy(deep=True); copy.net_id += '-2'
        for pin in copy.pins: pin.ref_des = {'C1': 'C2', 'M1': 'M2'}[pin.ref_des]
        c.electrical.nets.append(copy)
    load = c.electrical.power_domains[0].loads[0].model_copy(deep=True); load.object_id = 'controller-2'
    c.electrical.power_domains[0].loads.append(load)
    binding = c.electrical.runtime_bindings[0].model_copy(deep=True); binding.axis_id = 'second'; binding.object_id = 'motor-2'
    c.electrical.runtime_bindings.append(binding)
    c.machine_sha256 = fingerprint(m)
    for b in c.electrical.runtime_bindings: b.machine_sha256 = c.machine_sha256
    drive = c.drives[0].model_copy(deep=True); drive.axis_id = 'second'; drive.motor_object_id = 'motor-2'
    drive.controller_object_id = 'controller-2'; drive.transmission_ref = 'gear-2'; c.drives.append(drive)
    if linear_kind is not None:
        from forma_core.control.mechatronics import ScrewTransmission, BeltTransmission
        m.axes[1].unit = 'mm'
        common = dict(efficiency=.8, output_force_limit_n=20., maximum_input_speed_rad_s=100., minimum_mm=-100., maximum_mm=100.)
        drive.linear_transmission = (ScrewTransmission(kind='screw', lead_m_per_rev=.01, **common) if linear_kind == 'screw'
                                     else BeltTransmission(kind='belt', pitch_radius_m=.01, **common))
        c.electrical.parts[2].engineering.motor.maximum_speed_rad_s = 100.
        c.machine_sha256 = fingerprint(m)
        for b in c.electrical.runtime_bindings: b.machine_sha256 = c.machine_sha256
    assert evaluate(c, m) == []
    c.electrical.power_domains[0].current_limit_a = 1
    assert 'electrical.power_overload' in {f.code for f in evaluate(c, m)}
    c.drives[1].controller_object_id = 'controller-1'
    assert 'shared_drive_resource' in {f.code for f in evaluate(c, m)}


def native_fixture(tmp_path: Path) -> tuple[Path, Path]:
    """Write a contact-enabled native motor with an explicit absolute force cap."""
    c, m = fixture()
    xml = '<mujoco><option gravity="0 0 0"/><worldbody><body name="rotor"><joint name="shaft" type="hinge" range="-90 90"/><geom type="sphere" size=".1" mass=".1"/></body></worldbody><actuator><motor name="drive" joint="shaft" forcelimited="true" forcerange="-.1 .1"/></actuator></mujoco>'
    (tmp_path / 'model.xml').write_text(xml)
    config = dict(format='forma.mujoco-joints', definition=m.model_dump(mode='json'), model='model.xml',
        artifacts=[dict(path='model.xml', role='mujoco-scene', sha256=hashlib.sha256(xml.encode()).hexdigest())],
        physical_limits={}, bindings={'shaft': dict(joint='shaft', actuator='drive', control='pd_torque', kp=1., kd=.1, effort_limit=.1)})
    path = tmp_path / 'native.json'; path.write_text(json.dumps(config))
    sidecar = tmp_path / 'mechatronics.json'; sidecar.write_text(c.model_dump_json())
    return path, sidecar


def test_readiness_integration_without_motion(tmp_path: Path) -> None:
    """Pins the sidecar and uses actual native force bounds without stepping."""
    path, sidecar = native_fixture(tmp_path)
    with patch('mujoco.mj_step', side_effect=AssertionError('No actuation')):
        report = execution_readiness(path, mechatronics=sidecar)
    assert report.status.value == 'ready', report.findings
    assert report.mechatronic_envelope_checked and not report.execution_verified
    assert 'mechatronics.json' in report.artifacts
    before = report.input_fingerprint
    raw = json.loads(sidecar.read_text()); raw['drives'][0]['output_torque_limit_nm'] = .01
    sidecar.write_text(json.dumps(raw))
    report = execution_readiness(path, mechatronics=sidecar)
    assert report.status.value == 'blocked' and not report.mechatronic_envelope_checked
    assert before != report.input_fingerprint
    assert 'transmission_torque' in {f.code for f in report.findings}
    assert execution_readiness(path, mechatronics=sidecar, static_only=True).status.value == 'blocked'


def test_cli_requires_sidecar_and_returns_blocked(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """Missing qualification cannot silently collapse back to native-only readiness."""
    from forma_core.cli.main import main
    path, sidecar = native_fixture(tmp_path)
    assert main(['machine', 'readiness', str(path), '--mechatronics', str(sidecar)]) == 0
    assert json.loads(capsys.readouterr().out)['mechatronic_envelope_checked']
    sidecar.unlink()
    assert main(['machine', 'readiness', str(path), '--mechatronics', str(sidecar)]) == 2
    assert json.loads(capsys.readouterr().out)['status'] == 'blocked'


def test_short_and_sidecar_changes_cannot_keep_pass(tmp_path: Path) -> None:
    """A logical short or a sidecar race must remove the qualified-check marker."""
    c, m = fixture()
    c.electrical.nets[2].pins.extend(c.electrical.nets[3].pins)
    c.electrical.nets.pop()
    assert 'motor_driver_short' in {f.code for f in evaluate(c, m)}
    path, sidecar = native_fixture(tmp_path)
    from forma_core.control.mechatronics import validate_mechatronics as original
    def change_after_read(*args: object, **kwargs: object) -> list:
        """Simulate a concurrent sidecar revision after successful evaluation."""
        findings = original(*args, **kwargs)
        sidecar.write_text(sidecar.read_text() + '\n')
        return findings
    with patch('forma_core.control.mechatronics.validate_mechatronics', side_effect=change_after_read):
        report = execution_readiness(path, mechatronics=sidecar)
    assert report.status.value == 'blocked'
    assert not report.mechatronic_envelope_checked
    assert 'declared-dc-mechatronic-envelope' not in report.completed_checks


def test_schema_discovery(capsys: pytest.CaptureFixture) -> None:
    """Expose the sidecar schema without requiring CAD or MuJoCo initialization."""
    from forma_core.cli.main import main
    assert main(['machine', 'mechatronics-schema']) == 0
    schema = json.loads(capsys.readouterr().out)
    assert 'electrical' in schema['properties']
    assert 'motor_model' in schema['$defs']['DriveChain']['required']

"""Unit-aware screw/belt declarations share the existing electrical estimator."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Literal
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from forma_core.control.mechatronics import (
    BeltTransmission, MechatronicContract, ScrewTransmission, validate_mechatronics,
)
from forma_core.control.models import MachineDefinition
from forma_core.control.readiness import execution_readiness
from forma_core.domains.base import fingerprint
from forma_core.electronics.power import MotorOperatingDemand, estimate_motor_demand, estimate_motor_history
from examples.electronics.generic_axis import example
from tests.control.test_mechatronics import fixture

Kind = Literal['screw', 'belt']


def linear_fixture(kind: Kind) -> tuple[MechatronicContract, MachineDefinition]:
    """Author synthetic linear facts; no fixture name enters production validation."""
    contract, machine = fixture()
    axis = machine.axes[0]
    axis.unit = 'mm'; axis.minimum = -40.; axis.maximum = 40.; axis.max_rate = 10.
    contract.machine_sha256 = fingerprint(machine)
    contract.electrical.runtime_bindings[0].machine_sha256 = contract.machine_sha256
    contract.electrical.parts[2].engineering.motor.maximum_speed_rad_s = 100.
    common = dict(efficiency=.8, output_force_limit_n=20., maximum_input_speed_rad_s=100., minimum_mm=-50., maximum_mm=50.)
    contract.drives[0].linear_transmission = (ScrewTransmission(kind='screw', lead_m_per_rev=.01, **common)
        if kind == 'screw' else BeltTransmission(kind='belt', pitch_radius_m=.01, **common))
    return contract, machine


def check(contract: MechatronicContract, machine: MachineDefinition) -> list:
    """Apply a ten-newton envelope at the native linear joint."""
    return validate_mechatronics(contract, machine, {'shaft': 10.})


@pytest.mark.parametrize('kind', ['screw', 'belt'])
def test_hand_calculation_and_energy(kind: Kind) -> None:
    """Check SI conversion, two distinct efficiencies and exact power accounting."""
    c, m = linear_fixture(kind)
    assert check(c, m) == []
    c.electrical.power_domains[0].loads[0].on_power_w = 0.
    finding = next(f for f in check(c, m) if f.code == 'driver_load_understated')
    distance_per_rad = .01 / (2 * math.pi) if kind == 'screw' else .01
    torque = 10 * distance_per_rad / .8
    motor_torque = torque / (2 * .5)
    motor_speed = .010 / distance_per_rad * 2
    current = motor_torque / .1 + .1
    expected_power = (.1 * motor_speed + current) * current / .8
    assert finding.evidence['required_w'] == pytest.approx(expected_power)
    assert motor_torque * motor_speed == pytest.approx(10 * .010 / (.8 * .5))
    # Force must never be directly interpreted as ten Nm.
    assert current < 2.


@pytest.mark.parametrize('kind', ['screw', 'belt'])
@pytest.mark.parametrize('field', ['efficiency', 'output_force_limit_n', 'maximum_input_speed_rad_s', 'minimum_mm', 'maximum_mm', 'geometry'])
def test_unknown_linear_contract_blocks(kind: Kind, field: str) -> None:
    """No ideal efficiencies, guessed travel or guessed pitch dimensions."""
    c, m = linear_fixture(kind)
    key = ('lead_m_per_rev' if kind == 'screw' else 'pitch_radius_m') if field == 'geometry' else field
    setattr(c.drives[0].linear_transmission, key, None)
    findings = check(c, m)
    finding = next(f for f in findings if f.code == 'drive_rating_unknown')
    assert 'linear_transmission.' + key in finding.evidence['unknowns']
    assert finding.classification == 'unverified' and finding.blocking


@pytest.mark.parametrize('kind', ['screw', 'belt'])
def test_linear_rating_failures_have_correct_units(kind: Kind) -> None:
    """Independent force, input-speed and stroke failures survive aggregation."""
    c, m = linear_fixture(kind)
    transmission = c.drives[0].linear_transmission
    transmission.output_force_limit_n = 5.
    transmission.maximum_input_speed_rad_s = .1
    transmission.minimum_mm = -10.
    findings = {f.code: f for f in check(c, m)}
    assert {'transmission_force', 'transmission_input_speed', 'transmission_travel'} <= findings.keys()
    assert findings['transmission_force'].evidence['unit'] == 'N'
    assert findings['transmission_force'].evidence['required'] == 10.
    assert findings['transmission_input_speed'].evidence['unit'] == 'rad/s'
    assert findings['transmission_travel'].evidence['axis_minimum_mm'] == -40.


@pytest.mark.parametrize('kind', ['screw', 'belt'])
def test_gearbox_rating_is_rotary_torque_not_linear_force(kind: Kind) -> None:
    """The gearbox rating applies before the separate rotary-to-linear element."""
    c, m = linear_fixture(kind)
    c.drives[0].output_torque_limit_nm = .001
    f = next(f for f in check(c, m) if f.code == 'transmission_torque')
    expected = 10 * (.01 / (2 * math.pi) if kind == 'screw' else .01) / .8
    assert f.evidence['required'] == pytest.approx(expected)
    assert f.evidence['joint_force_n'] == 10.
    assert 'joint_effort_nm' not in f.evidence


def test_screw_lead_changes_speed_and_force_tradeoff() -> None:
    """A smaller lead reduces current while increasing motor and screw speed."""
    c, m = linear_fixture('screw')
    c.drives[0].linear_transmission.lead_m_per_rev = .0001
    codes = {f.code for f in check(c, m)}
    assert {'motor_speed', 'transmission_input_speed', 'drive.required_motor_voltage'} <= codes
    assert 'motor_continuous_current' not in codes


def test_low_efficiency_propagates_to_current_and_supply_load() -> None:
    """Linear conversion losses must reach existing electrical constraints."""
    c, m = linear_fixture('belt')
    c.drives[0].linear_transmission.efficiency = .1
    assert {'motor_continuous_current', 'drive.motor_current', 'driver_load_understated'} <= {f.code for f in check(c, m)}


@pytest.mark.parametrize('value', [0., -1., float('nan'), float('inf')])
def test_invalid_geometry(value: float) -> None:
    """Nonphysical dimensions fail schemas instead of becoming force conversions."""
    for kind in ('screw', 'belt'):
        c, m = linear_fixture(kind)
        setattr(c.drives[0].linear_transmission, 'lead_m_per_rev' if kind == 'screw' else 'pitch_radius_m', value)
        with pytest.raises(ValidationError): check(c, m)


def test_discriminator_stroke_and_axis_unit_errors() -> None:
    """Reject mixed screw/belt facts, inverted strokes and mismatched axis units."""
    c, m = linear_fixture('screw')
    raw = c.model_dump(); raw['drives'][0]['linear_transmission']['pitch_radius_m'] = .01
    with pytest.raises(ValidationError): MechatronicContract.model_validate(raw)
    c.drives[0].linear_transmission.minimum_mm = 60.
    with pytest.raises(ValidationError): check(c, m)
    c, m = linear_fixture('belt'); m.axes[0].unit = 'degree'; c.machine_sha256 = fingerprint(m)
    assert 'transmission_units' in {f.code for f in check(c, m)}


def native_linear_fixture(tmp_path: Path, kind: Kind) -> tuple[Path, Path]:
    """Build a real native prismatic declaration with pinned model and ratings."""
    c, m = linear_fixture(kind)
    xml = '<mujoco><option gravity="0 0 0"/><worldbody><body name="carriage"><joint name="slide" type="slide" range="-.04 .04"/><geom type="box" size=".02 .02 .02" mass=".1"/></body></worldbody><actuator><motor name="drive" joint="slide" forcelimited="true" forcerange="-10 10"/></actuator></mujoco>'
    (tmp_path / 'model.xml').write_text(xml)
    native = dict(format='forma.mujoco-joints', definition=m.model_dump(mode='json'), model='model.xml',
        physical_limits={}, artifacts=[dict(path='model.xml', role='mujoco-scene', sha256=hashlib.sha256(xml.encode()).hexdigest())],
        bindings={'shaft': dict(joint='slide', actuator='drive', control='pd_torque', kp=1., kd=.1, effort_limit=10.)})
    path = tmp_path / 'native.json'; path.write_text(json.dumps(native))
    sidecar = tmp_path / 'mechatronics.json'; sidecar.write_text(c.model_dump_json())
    return path, sidecar


@pytest.mark.parametrize('kind', ['screw', 'belt'])
def test_native_linear_readiness_without_motion(tmp_path: Path, kind: Kind) -> None:
    """Real native N/mm axes use their force bounds and do not step physics."""
    path, sidecar = native_linear_fixture(tmp_path, kind)
    with patch('mujoco.mj_step', side_effect=AssertionError('No motion')):
        report = execution_readiness(path, mechatronics=sidecar)
    assert report.status.value == 'ready', report.findings
    assert report.mechatronic_envelope_checked and not report.execution_verified
    raw = json.loads(sidecar.read_text()); raw['drives'][0]['linear_transmission']['output_force_limit_n'] = 1.
    sidecar.write_text(json.dumps(raw))
    blocked = execution_readiness(path, mechatronics=sidecar)
    assert blocked.status.value == 'blocked'
    assert any(f.code == 'transmission_force' and f.evidence['required'] == 10. for f in blocked.findings)
    assert report.input_fingerprint != blocked.input_fingerprint


def test_shared_estimator_preserves_history_and_needs_no_fake_provenance() -> None:
    """Declared loads and simulated histories share arithmetic, not provenance."""
    ir, _, history = example()
    demand = MotorOperatingDemand.model_validate(history.model_dump(exclude={'simulation_sha256', 'joint_id'}))
    assert estimate_motor_demand(ir, demand) == estimate_motor_history(ir, history)
    assert 'simulation_sha256' not in demand.model_dump()
    history.simulation_sha256 = 'not-a-digest'
    with pytest.raises(ValidationError): estimate_motor_history(ir, history)


def test_cad_generated_vertical_axis_uses_native_force(tmp_path: Path) -> None:
    """The same sidecar checker accepts CAD output and preserves native IDs/units."""
    from tests.control.test_physical_handoff import request
    from forma_core.control.cad_mujoco import build_cad_mujoco
    from forma_core.control.mujoco_joints import load_mujoco_configuration
    spec = request(tmp_path)
    spec.drives['travel'].effort_limit = 10.; spec.drives['travel'].max_rate = 5.
    path = tmp_path / 'request.json'; path.write_text(spec.model_dump_json())
    generated = build_cad_mujoco(spec, tmp_path, tmp_path / 'bundle')
    machine = load_mujoco_configuration(generated).definition
    c, _ = linear_fixture('screw')
    c.machine_sha256 = fingerprint(machine)
    axis = machine.axes[0]
    motor = next(o for o in c.electrical.components if o.object_id == 'motor-1')
    for net in c.electrical.nets:
        for endpoint in net.pins:
            if endpoint.ref_des == motor.ref_des: endpoint.ref_des = axis.component_ref
    motor.ref_des = axis.component_ref
    b = c.electrical.runtime_bindings[0]
    b.machine_id = machine.machine_id; b.machine_sha256 = c.machine_sha256; b.axis_id = axis.axis_id
    c.drives[0].axis_id = axis.axis_id
    c.drives[0].linear_transmission.minimum_mm = axis.minimum
    c.drives[0].linear_transmission.maximum_mm = axis.maximum
    sidecar = tmp_path / 'mechatronics.json'; sidecar.write_text(c.model_dump_json())
    report = execution_readiness(path, mechatronics=sidecar)
    assert report.status.value == 'ready', report.findings
    c.drives[0].linear_transmission.output_force_limit_n = 5.
    sidecar.write_text(c.model_dump_json())
    report = execution_readiness(path, mechatronics=sidecar)
    finding = next(f for f in report.findings if f.code == 'transmission_force')
    assert finding.evidence['required'] == 10. and finding.evidence['unit'] == 'N'
    assert axis.axis_id in finding.component_refs

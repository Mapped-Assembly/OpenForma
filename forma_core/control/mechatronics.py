"""Join existing electrical facts to native joint envelopes without executing them."""
from __future__ import annotations

import math
from typing import Literal

from pydantic import Field

from forma_core.domains.base import DomainModel, Text, fingerprint
from forma_core.electronics.contracts import Digest, Efficiency, Positive, SourceReference
from forma_core.electronics.models import ElectricalIR
from forma_core.electronics.power import MotorHistory, estimate_motor_history
from forma_core.electronics.validation import design_digest, validate_engineering, validate_runtime_bindings
from .diagnostics import Classification, ExecutionFinding
from .models import MachineDefinition


class DriveChain(DomainModel):
    """One rotary output, one DC motor/driver and a sourced transmission rating."""

    axis_id: Text
    motor_object_id: Text
    controller_object_id: Text
    power_domain_id: Text
    motor_model: Literal['brushed-dc', 'bldc', 'stepper', 'other']
    transmission_ref: Text
    transmission_source: SourceReference | None = None
    gear_ratio: Positive | None = None
    gear_efficiency: Efficiency | None = None
    output_torque_limit_nm: Positive | None = None


class MechatronicContract(DomainModel):
    """Revision-pinned links, reusing ElectricalIR rather than copying part ratings."""

    format: Literal['forma.mechatronic-contract'] = 'forma.mechatronic-contract'
    version: Literal[1] = 1
    machine_sha256: Digest
    electrical: ElectricalIR
    drives: list[DriveChain] = Field(default_factory=list)


def validate_mechatronics(
    contract: MechatronicContract, machine: MachineDefinition,
    effort_limits: dict[str, float | None],
) -> list[ExecutionFinding]:
    """Check the full native effort/rate rectangle for steady DC motoring.

    Effort limits are absolute native unit-gear joint bounds, Nm or N; None means
    unbounded/unknown. This is conservative declaration compatibility, never a
    trajectory, thermal-transient, wiring safety or hardware verification claim.
    """
    contract = MechatronicContract.model_validate(contract.model_dump())
    machine = MachineDefinition.model_validate(machine.model_dump())
    findings: list[ExecutionFinding] = []

    def add(code: str, kind: Classification, refs: list[str], message: str,
            evidence: dict | None = None, owner: str = 'mechatronics.compatibility') -> None:
        """Keep unknowns blocking and quantitative failures attributable."""
        findings.append(ExecutionFinding(code=code, classification=kind, owner=owner,
            location='mechatronics.' + code, component_refs=refs, message=message,
            remediation='Correct or supply the named revision-bound contract and rerun readiness; retain physical limits.',
            evidence=evidence or {}))

    if fingerprint(machine) != contract.machine_sha256:
        add('machine_revision', 'invalid', [machine.machine_id], 'Mechatronic contract targets a different machine definition.')
        return findings
    ir = contract.electrical
    for finding in validate_runtime_bindings(ir, machine) + validate_engineering(ir):
        classification = ('unverified' if finding.severity == 'warning' else
                          'infeasible' if finding.code in {'power_overload', 'source_pin_overload', 'voltage_range'} else 'invalid')
        add('electrical.' + finding.code, classification,
            [finding.location], finding.message, owner='electrical.contract')
    axes = {a.axis_id: a for a in machine.axes}
    objects = {c.object_id: c for c in ir.components}
    parts = {p.part_definition_id: p for p in ir.parts}
    domains = {d.domain_id: d for d in ir.power_domains}
    for field in ('axis_id', 'motor_object_id', 'controller_object_id', 'transmission_ref'):
        values = [getattr(d, field) for d in contract.drives]
        if len(values) != len(set(values)):
            add('shared_drive_resource', 'unsupported', values, 'This evaluator requires one-to-one axis, motor, driver and transmission ownership.')
    for aid in sorted(set(axes) - {d.axis_id for d in contract.drives}):
        add('drive_chain_missing', 'missing', [aid], 'Machine axis has no mechatronic chain.')
    for drive in contract.drives:
        refs = [drive.axis_id, drive.motor_object_id, drive.controller_object_id, drive.transmission_ref]
        axis = axes.get(drive.axis_id)
        if axis is None or drive.motor_object_id not in objects or drive.controller_object_id not in objects or drive.power_domain_id not in domains:
            add('drive_reference', 'invalid', refs, 'Drive references an unknown axis, component or power domain.')
            continue
        if axis.unit != 'degree' or drive.motor_model != 'brushed-dc':
            add('drive_model', 'unsupported', refs, 'Only rotary geared brushed-DC motoring is modeled; linear, phase-current and other drives need their owning model.')
            continue
        bindings = [b for b in ir.runtime_bindings if b.axis_id == drive.axis_id and b.object_id == drive.motor_object_id]
        if len(bindings) != 1:
            add('motor_axis_binding', 'missing', refs, 'Motor needs its existing ElectricalIR runtime binding to this axis.')
        domain = domains[drive.power_domain_id]
        loads = [l for l in domain.loads if l.object_id == drive.controller_object_id]
        if len(loads) != 1:
            add('driver_power_binding', 'missing', refs, 'Controller must be an explicit load of the selected power domain.')
            continue
        # Net membership alone is insufficient: require distinct positive and return paths.
        motor_ref, controller_ref = objects[drive.motor_object_id].ref_des, objects[drive.controller_object_id].ref_des
        motor_part = parts[objects[drive.motor_object_id].part_definition_id]
        controller_part = parts[objects[drive.controller_object_id].part_definition_id]
        motor_pins = {p.pin_id: p for p in motor_part.pins}
        controller_pins = {p.pin_id: p for p in controller_part.pins}
        paths: dict[str, set[str]] = {'positive': set(), 'return': set()}
        for net in ir.nets:
            mp = [motor_pins[p.pin_id] for p in net.pins if p.ref_des == motor_ref]
            cp = [controller_pins[p.pin_id] for p in net.pins if p.ref_des == controller_ref]
            if any(p.power_role == 'input' for p in mp) and any(p.power_role in {'source', 'regulated_output'} for p in cp):
                paths['positive'].add(net.net_id)
            if any(p.power_role == 'return' for p in mp) and any(p.power_role == 'return' for p in cp):
                paths['return'].add(net.net_id)
        if not all(paths.values()):
            add('motor_driver_connection', 'missing', refs, 'Motor and controller need declared output and return net connections.')
        elif paths['positive'] & paths['return']:
            add('motor_driver_short', 'invalid', refs, 'Motor output and return cannot share the same logical net.')
        elif any(len(nets) != 1 for nets in paths.values()):
            add('motor_current_sharing', 'unsupported', refs, 'Parallel motor paths require an explicit current-sharing model.')
        source = objects[domain.source_object_id]
        source_pins = {p.pin_id: p for p in parts[source.part_definition_id].pins}
        return_connected = any(
            any(p.ref_des == source.ref_des and source_pins[p.pin_id].power_role == 'return' for p in net.pins)
            and any(p.ref_des == controller_ref and controller_pins[p.pin_id].power_role == 'return' for p in net.pins)
            for net in ir.nets if net.net_id != domain.net_id)
        if not return_connected:
            add('driver_supply_return', 'missing', refs + [domain.source_object_id],
                'Driver and its declared source need an explicit shared return net.')
        missing = [key for key in ('transmission_source', 'gear_ratio', 'gear_efficiency', 'output_torque_limit_nm') if getattr(drive, key) is None]
        motor = motor_part.engineering.motor if motor_part.engineering else None
        missing += ['motor.' + key for key in ('continuous_current_limit_a', 'maximum_speed_rad_s') if motor is None or getattr(motor, key) is None]
        effort = effort_limits.get(drive.axis_id)
        if effort is None:
            missing.append('native_effort_limit')
        elif not math.isfinite(effort) or effort <= 0:
            add('native_effort_invalid', 'invalid', refs, 'Native effort bound must be finite and positive.')
            continue
        if domain.voltage_v is None:
            missing.append('power_domain.voltage_v')
        if missing:
            add('drive_rating_unknown', 'unverified', refs, 'Required ratings or transmission facts are unknown.', {'unknowns': missing})
            continue
        speed = math.radians(axis.max_rate)
        history = MotorHistory(motor_object_id=drive.motor_object_id, controller_object_id=drive.controller_object_id,
            design_sha256=design_digest(ir), simulation_sha256=fingerprint({'kind': 'declared-envelope-not-simulation', 'machine': machine.model_dump(mode='json'), 'drive': drive.model_dump(mode='json'), 'effort': effort}),
            joint_id=axis.joint.joint_id if axis.joint else axis.axis_id,
            gear_ratio=drive.gear_ratio, gear_efficiency=drive.gear_efficiency, bus_voltage_v=domain.voltage_v,
            samples=[{'duration_s': 1, 'torque_nm': effort, 'speed_rad_s': speed}])
        estimate = estimate_motor_history(ir, history)
        if estimate.unknowns:
            add('motor_estimate_unknown', 'unverified', refs, 'Existing electrical estimator lacks sourced constants/ratings.', {'unknowns': estimate.unknowns})
            continue
        witness = {'joint_effort_nm': effort, 'joint_speed_rad_s': speed,
                   'motor_current_a': estimate.peak_motor_current_a, 'bus_power_w': estimate.peak_w,
                   'motor_speed_rad_s': speed * drive.gear_ratio}
        for violation in estimate.limit_violations:
            add('drive.' + violation, 'infeasible', refs, 'DC operating envelope exceeds the declared controller or voltage limit.', witness)
        for code, demand, limit in (
            ('transmission_torque', effort, drive.output_torque_limit_nm),
            ('motor_continuous_current', estimate.peak_motor_current_a, motor.continuous_current_limit_a),
            ('motor_speed', speed * drive.gear_ratio, motor.maximum_speed_rad_s),
        ):
            if demand > limit:
                add(code, 'infeasible', refs, 'Declared runtime envelope exceeds a component rating.', {'required': demand, 'limit': limit, **witness})
        if loads[0].on_power_w is None:
            add('driver_load_unknown', 'unverified', refs, 'Controller on-power budget is unknown.')
        elif estimate.peak_w > loads[0].on_power_w:
            add('driver_load_understated', 'infeasible', refs, 'Power-domain load budget omits part of the calculated drive demand.', {'required_w': estimate.peak_w, 'declared_w': loads[0].on_power_w})
    return findings

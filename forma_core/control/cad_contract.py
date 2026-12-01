"""Portable CAD build declarations; no CAD or simulation backend import."""
from __future__ import annotations

from pathlib import Path
from .diagnostics import ExecutionFinding
from pydantic import Field, FiniteFloat
from .models import ControlModel
from .package import OpenCADIdentity


class PositionDrive(ControlModel):
    """Control-side parameters in SI, except rate and neutral in degrees or mm."""

    kp: FiniteFloat = Field(gt=0)
    kv: FiniteFloat = Field(ge=0)
    effort_limit: FiniteFloat = Field(gt=0)
    max_rate: FiniteFloat = Field(gt=0)
    neutral: FiniteFloat = 0


class CadMachineBuild(ControlModel):
    """Occurrence-to-local-STEP mapping and drives keyed by control axis ID."""

    machine_id: str
    name: str
    mechanical: OpenCADIdentity
    step_files: dict[str, str]
    drives: dict[str, PositionDrive]
    free_bodies: list[str] = Field(default_factory=list)
    density_kg_m3: dict[str, FiniteFloat] = Field(default_factory=dict)
    timestep_s: FiniteFloat = Field(default=0.002, ge=0.00005, le=0.002)
    contact_time_constant_s: FiniteFloat = Field(default=0.02, gt=0)



def inspect_cad_inputs(spec: CadMachineBuild, source: 'Path') -> list['ExecutionFinding']:
    """Collect independent declaration/file blockers before importing CAD backends."""
    from pathlib import Path
    from .diagnostics import ExecutionFinding

    source = Path(source).resolve()
    findings: list[ExecutionFinding] = []

    def add(code: str, location: str, message: str, refs: list[str], remediation: str, missing: bool = False) -> None:
        """Append one scoped static diagnostic using original occurrence identities."""
        findings.append(ExecutionFinding(code=code, location=location, message=message,
            classification="missing" if missing else "invalid", owner="control.cad-contract",
            component_refs=refs, remediation=remediation))

    tree = spec.mechanical.assembly_snapshot['assembly']
    components = tree['components']
    occurrences = {ref for item in components.values() for ref in item.get('geometry_refs', [])}
    if spec.contact_time_constant_s < 2 * spec.timestep_s:
        add('contact_resolution', 'contact_time_constant_s', 'Contact time constant must be at least twice timestep_s.', [], 'Declare compatible numerical settings; do not rely on native solver clamping.')
    if len(set(spec.free_bodies)) != len(spec.free_bodies) or not set(spec.free_bodies) <= set(tree['root_ids']):
        add('free_body_roots', 'free_bodies', 'free_bodies must name unique assembly roots.', list(spec.free_bodies), 'Declare only unique existing root component IDs as free bodies.')
    if not set(spec.density_kg_m3) <= occurrences or any(v <= 0 for v in spec.density_kg_m3.values()):
        add('density_declaration', 'density_kg_m3', 'Use positive densities keyed by existing occurrences.', list(spec.density_kg_m3), 'Supply positive kg/m3 values for known geometry occurrence IDs.')
    for ref in sorted(occurrences - spec.step_files.keys()):
        add('step_mapping_missing', f'step_files.{ref}', 'Geometry occurrence has no STEP mapping.', [ref], 'Bind the occurrence to a project-local STEP solid.', True)
    for ref in sorted(spec.step_files.keys() - occurrences):
        add('step_mapping_unknown', f'step_files.{ref}', 'STEP mapping references no geometry occurrence.', [ref], 'Correct the occurrence ID or remove the unused mapping.')
    movable = {j['id'] for j in spec.mechanical.kinematic_joints if j['type'] != 'fixed'}
    for jid in sorted(movable - set(spec.mechanical.axis_joints.values())):
        add('axis_binding_missing', 'mechanical.axis_joints', 'Movable joint has no control-axis binding.', [jid], 'Declare its axis-to-joint binding.', True)
    for aid in sorted(spec.mechanical.axis_joints.keys() - spec.drives.keys()):
        add('drive_missing', f'drives.{aid}', 'Control axis has no position drive.', [aid], 'Declare gains, effort limit and rate for this axis.', True)
    for aid in sorted(spec.drives.keys() - spec.mechanical.axis_joints.keys()):
        add('drive_unknown', f'drives.{aid}', 'Drive has no bound control axis.', [aid], 'Correct the drive ID or add the intended axis/joint binding.')
    parents = {child: key for key, value in components.items() for child in value.get('child_ids', [])}
    driven: set[str] = set()
    for jid, (parent, child) in spec.mechanical.joint_components.items():
        if parents.get(child) != parent or child in driven:
            add('joint_topology', f'mechanical.joint_components.{jid}', 'Joint must follow a unique immediate component edge.', [jid, parent, child], 'Align the assembly hierarchy and joint parent/child identities.')
        driven.add(child)
    for ref, filename in spec.step_files.items():
        path = (source / filename).resolve()
        if not path.is_relative_to(source) or path.suffix.lower() not in {'.step', '.stp'}:
            add('step_path_invalid', f'step_files.{ref}', 'Expected a project-local STEP file.', [ref], 'Use a STEP path contained within the declaration directory.')
        elif not path.is_file():
            add('step_file_missing', f'step_files.{ref}', f'STEP file is missing: {filename}', [ref], 'Supply the declared STEP file or correct its mapping.', True)
    return findings

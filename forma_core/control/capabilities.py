"""Read-only action discovery from existing machine, adapter and package contracts."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Literal

from pydantic import Field, computed_field

from .actions import validate_installed_adapter
from .diagnostics import Classification, ExecutionFinding
from .models import ControlModel, MachineDefinition
from .package import (AdapterContract, CompletionRule, MachineAction, MachinePackage,
                      OpenCADIdentity, ObservationSpec, digest, load_machine_package, validate_machine_binding)


class CapabilityPrerequisite(ControlModel):
    """A dependency to satisfy elsewhere; discovery does not grant control authority."""

    code: str
    owner: str
    state: Literal['required', 'unverified', 'satisfied']
    references: list[str] = Field(default_factory=list)
    message: str


class ActionCapability(ControlModel):
    """An existing action or an authoring template, never an executed operation."""

    capability_id: str
    origin: Literal['declared', 'derived']
    registered: bool
    action: MachineAction
    relationships: list[dict[str, str | None]]
    prerequisites: list[CapabilityPrerequisite]
    observation_requirements: list[dict]
    execution_verified: Literal[False] = False


class CapabilityCatalog(ControlModel):
    """Scoped contract discovery, independent of task or hardware readiness."""

    format: Literal['forma.capability-catalog'] = 'forma.capability-catalog'
    version: Literal[1] = 1
    scope: Literal['contract-discovery'] = 'contract-discovery'
    machine_id: str | None = None
    input_sha256: str | None = None
    package_sha256: str | None = None
    contract_sha256: str = ''
    discovery_sha256: str = ''
    adapter_id: str | None = None
    evidence: str | None = None
    handlers: list[str] = Field(default_factory=list)
    observations: dict[str, ObservationSpec] = Field(default_factory=dict)
    adapter_verified: bool = False
    artifacts_verified: bool = False
    execution_verified: Literal[False] = False
    requirements: dict[str, list[str]] = Field(default_factory=dict)
    capabilities: list[ActionCapability] = Field(default_factory=list)
    findings: list[ExecutionFinding] = Field(default_factory=list)

    @computed_field
    @property
    def status(self) -> Literal['complete', 'blocked']:
        """Complete only means the requested contract catalog could be produced."""
        return 'blocked' if any(f.blocking for f in self.findings) else 'complete'


def _finding(code: str, message: str, refs: list[str], classification: Classification = 'invalid') -> ExecutionFinding:
    """Create an actionable discovery diagnostic using the existing vocabulary."""
    return ExecutionFinding(code=code, location='capabilities', classification=classification,
        owner='control.capabilities', component_refs=refs, message=message,
        remediation='Resolve the named machine/action/adapter contract and rediscover; do not substitute an invented action.')


def discover_capabilities(
    definition: MachineDefinition, contract: AdapterContract, *,
    actions: tuple[MachineAction, ...] = (), mechanical: OpenCADIdentity | None = None,
    installed_adapter: object | None = None, required_actions: tuple[str, ...] = (),
    required_handlers: tuple[str, ...] = (), required_observations: tuple[str, ...] = (),
) -> CapabilityCatalog:
    """Derive axis-move templates from explicit axis-to-actuator relationships.

    Declared actions are checked by MachinePackage's dispatch contract. Candidates
    need explicit authoring and a new package revision before they can dispatch.
    No calls to adapter.read/apply/IK, runtime.tick/claim/arm, or physics stepping.
    """
    report = CapabilityCatalog(requirements={'actions': list(required_actions), 'handlers': list(required_handlers),
                                              'observations': list(required_observations)})
    try:
        definition = MachineDefinition.model_validate(definition.model_dump())
        contract = AdapterContract.model_validate(contract.model_dump())
        mechanical = OpenCADIdentity.model_validate(mechanical.model_dump()) if mechanical else None
        actions = tuple(MachineAction.model_validate(a.model_dump()) for a in actions)
        report.machine_id = definition.machine_id
        report.adapter_id = contract.adapter_id
        report.evidence = contract.evidence
        report.handlers = list(contract.handlers)
        report.observations = dict(contract.observations)
        report.contract_sha256 = digest({'definition': definition.model_dump(mode='json'),
            'adapter': contract.model_dump(mode='json'), 'mechanical': mechanical.model_dump(mode='json') if mechanical else None,
            'actions': [a.model_dump(mode='json') for a in actions]})
        validate_machine_binding(definition, contract, mechanical, 'opencad' if mechanical else 'external')
        common = dict(definition=definition, adapter=contract, mechanical=mechanical,
                      model_source='opencad' if mechanical else 'external')
        if actions:
            MachinePackage(**common, actions=list(actions))
        if installed_adapter is not None:
            validate_installed_adapter(contract, installed_adapter)
            report.adapter_verified = True
    except (ValueError, TypeError) as error:
        report.findings.append(_finding('discovery_contract_invalid', str(error), [getattr(definition, "machine_id", "unknown")]))
        return _finish(report)
    except Exception as error:
        report.findings.append(_finding('adapter_inspection_error', f'{type(error).__name__}: {error}', [], 'error'))
        return _finish(report)

    axes = {a.axis_id: a for a in definition.axes}
    native_joints = {j['id']: j for j in mechanical.kinematic_joints} if mechanical else {}

    def entry(action: MachineAction, origin: Literal['declared', 'derived']) -> ActionCapability:
        """Project exact source identities, parameters and observed-completion needs."""
        relationships = []
        for aid in action.axes:
            axis = axes[aid]
            jid = mechanical.axis_joints[aid] if mechanical else axis.joint.joint_id if axis.joint else None
            pair = mechanical.joint_components[jid] if mechanical else (None, axis.component_ref)
            joint = native_joints.get(jid, {})
            relationships.append(dict(axis_id=aid, actuator=contract.actuators[aid], joint_id=jid,
                component_ref=axis.component_ref, parent_component=pair[0], child_component=pair[1],
                parent_axis=axis.joint.parent_axis if axis.joint else None,
                native_parent_shape=joint.get('parent_shape_id'), native_child_shape=joint.get('child_shape_id')))
        prerequisites = [CapabilityPrerequisite(code='installed_adapter', owner='control.adapter',
            state='satisfied' if report.adapter_verified else 'unverified', references=[contract.adapter_id],
            message='Installed adapter must match the exact declared contract and required implementation.'),
            CapabilityPrerequisite(code='runtime_authority', owner='control.runtime', state='required',
                message='An authorized owner, valid lease, armed non-faulted runtime and heartbeat are required at dispatch.'),
            CapabilityPrerequisite(code='package_artifacts', owner='control.package', state='unverified',
                message='Verify package-local artifact hashes before loading this machine revision.'),
            CapabilityPrerequisite(code='physical_readiness', owner='control.readiness', state='unverified',
                message='Run applicable readiness/mechatronic checks; this catalog establishes no trajectory or hardware validity.'),
            CapabilityPrerequisite(code='completion_feedback', owner='control.actions', state='required', references=list(action.axes),
                message='Completion requires fresh feedback matching the declared source, conditions, dwell and timeout.')]
        if action.parameters:
            prerequisites.append(CapabilityPrerequisite(code='action_parameters', owner='control.actions', state='required',
                references=list(action.parameters), message='Supply every named parameter in its declared unit and bounds.'))
        if origin == 'derived':
            prerequisites.append(CapabilityPrerequisite(code='author_action', owner='control.package', state='required',
                references=[action.action_id], message='Review targets, rates and completion criteria and add to a new validated package revision before dispatch.'))
        if action.handler == 'tool_move':
            prerequisites.append(CapabilityPrerequisite(code='target_ik', owner='control.adapter', state='unverified',
                message='The installed IK implementation must solve the supplied target at dispatch; discovery does not invoke it.'))
        return ActionCapability(capability_id=origin + ':' + action.action_id, origin=origin, registered=origin=='declared',
            action=action, relationships=relationships, prerequisites=prerequisites,
            observation_requirements=[{'condition': c.model_dump(mode='json'),
                'specification': contract.observations[c.observation].model_dump(mode='json')} for c in action.completion.conditions])

    report.capabilities.extend(entry(a, 'declared') for a in actions)
    if 'move' in contract.handlers:
        used = {a.action_id for a in actions}
        for axis in definition.axes:
            action_id = 'candidate-move-' + axis.axis_id
            while action_id in used:
                action_id += '-candidate'
            used.add(action_id)
            candidate = MachineAction(action_id=action_id, label='Position ' + axis.axis_id, handler='move',
                axes=[axis.axis_id], rates={axis.axis_id: axis.max_rate},
                parameters={'position': {'unit': axis.unit, 'minimum': axis.minimum, 'maximum': axis.maximum}},
                parameter_axes={'position': axis.axis_id}, completion=CompletionRule(
                    source='simulated' if contract.mode=='virtual' else 'measured'))
            # The exact same action validator gates templates and registered actions.
            MachinePackage(**common, actions=[candidate])
            report.capabilities.append(entry(candidate, 'derived'))
    if 'tool_move' in contract.handlers:
        warning = _finding('tool_workspace_not_inferred',
            'Tool-move support does not define a workspace or task: use authored tool actions with explicit parameter bounds.',
            [contract.adapter_id], 'unverified')
        warning.blocking = False; warning.severity = 'warning'
        report.findings.append(warning)
    for name in required_actions:
        if name not in {a.action_id for a in actions}:
            report.findings.append(_finding('action_not_declared', 'Requested action is not registered in this package; a candidate is not dispatchable.', [name], 'missing'))
    for name in required_handlers:
        if name not in contract.handlers:
            report.findings.append(_finding('handler_unsupported', 'The bound adapter does not advertise this operation.', [name], 'unsupported'))
    for name in required_observations:
        if name not in contract.observations:
            report.findings.append(_finding('observation_unsupported', 'The bound adapter does not expose this observation.', [name], 'unsupported'))
    return _finish(report)


def _finish(report: CapabilityCatalog) -> CapabilityCatalog:
    """Bind deterministic discovery to its contracts, requests and validator sources."""
    for capability in report.capabilities:
        for prerequisite in capability.prerequisites:
            if prerequisite.code == 'package_artifacts':
                prerequisite.state = 'satisfied' if report.artifacts_verified else 'unverified'
    sources = {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
               for name in ('capabilities.py', 'package.py', 'actions.py', 'models.py')}
    report.discovery_sha256 = digest({'contract': report.contract_sha256, 'input': report.input_sha256,
        'package': report.package_sha256, 'requirements': report.requirements,
        'adapter_verified': report.adapter_verified, 'artifacts_verified': report.artifacts_verified,
        'findings': [f.model_dump(mode='json') for f in report.findings], 'sources': sources})
    return report


def discover_declared_package(package: MachinePackage, *, installed_adapter: object | None = None,
                              **requirements: tuple[str, ...]) -> CapabilityCatalog:
    """Discover an in-memory package without reading its artifact files."""
    package = MachinePackage.model_validate(package.model_dump())
    report = discover_capabilities(package.definition, package.adapter, actions=tuple(package.actions),
        mechanical=package.mechanical, installed_adapter=installed_adapter, **requirements)
    report.package_sha256 = package.sha256
    return _finish(report)


def discover_package(path: str | Path, **requirements: tuple[str, ...]) -> CapabilityCatalog:
    """Load an artifact-pinned package using the existing loader; never initialize hardware."""
    path = Path(path).resolve()
    original: bytes | None = None
    try:
        original = path.read_bytes()
        package = load_machine_package(path)
        report = discover_declared_package(package, **requirements)
        report.input_sha256 = hashlib.sha256(original).hexdigest()
        report.package_sha256 = package.sha256
        report.artifacts_verified = True
        # Existing loader checks artifact bytes; recheck before publishing a catalog.
        after = load_machine_package(path)
        if path.read_bytes() != original or after.sha256 != package.sha256:
            report.findings.append(_finding('input_revision_changed', 'Package changed during discovery; freeze the input and retry.', [str(path)]))
            report.artifacts_verified = False
    except FileNotFoundError as error:
        report = CapabilityCatalog(findings=[_finding('discovery_input_missing', str(error), [str(path)], 'missing')])
    except (ValueError, TypeError) as error:
        report = CapabilityCatalog(findings=[_finding('discovery_contract_invalid', str(error), [str(path)])])
    except OSError as error:
        report = CapabilityCatalog(findings=[_finding('discovery_input_error', str(error), [str(path)], 'error')])
    if original is not None:
        report.input_sha256 = hashlib.sha256(original).hexdigest()
    report.requirements = {key: list(requirements.get('required_' + key, ()))
                           for key in ('actions', 'handlers', 'observations')}
    return _finish(report)


def render_capabilities(report: CapabilityCatalog) -> str:
    """Display the catalog with registration boundaries and blockers visible."""
    lines = [f'Contract discovery: {report.status}; machine: {report.machine_id}',
             'Execution verified: False', f'Adapter: {report.adapter_id}; evidence: {report.evidence}',
             'Handlers: ' + ', '.join(report.handlers), 'Observations: ' + ', '.join(report.observations),
             f'Discovery fingerprint: {report.discovery_sha256}']
    for item in report.capabilities:
        lines.append(f'[{item.origin}] {item.action.action_id}: {item.action.handler} on {", ".join(item.action.axes)}')
        lines.extend(f'  {p.code}: {p.state} — {p.message}' for p in item.prerequisites)
    lines.extend(f'[{f.classification}] {f.code}: {f.message} ({", ".join(f.component_refs)})' for f in report.findings)
    return '\n'.join(lines)+'\n'

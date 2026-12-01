"""Revision-bound execution preflight over existing contracts; never steps physics."""
from __future__ import annotations

import hashlib
import importlib.metadata
import importlib.util
import json
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError, computed_field
from forma_core.workspaces.readiness.models import ReadinessStatus
from .cad_contract import CadMachineBuild, inspect_cad_inputs
from .diagnostics import ExecutionContractError, ExecutionFinding, PhysicalStateError
from .models import ControlModel
from .package import MachinePackage, digest, load_machine_package


class ExecutionReadinessReport(ControlModel):
    """A scoped adapter report, not a project lifecycle or hardware certificate."""

    format: Literal['forma.execution-readiness'] = 'forma.execution-readiness'
    version: Literal[1] = 1
    scope: Literal['declarations', 'native-initialization']
    input_kind: str = 'unknown'
    input_sha256: str | None = None
    input_fingerprint: str = ''
    validator_sha256: str = ''
    artifacts: dict[str, str | None] = Field(default_factory=dict)
    dependencies: dict[str, str | None] = Field(default_factory=dict)
    requirements: dict[str, list[str]] = Field(default_factory=dict)
    findings: list[ExecutionFinding] = Field(default_factory=list)
    completed_checks: list[str] = Field(default_factory=list)
    native_initialization_verified: bool = False
    execution_verified: Literal[False] = False
    mechatronic_envelope_checked: bool = False
    generated_configuration_sha256: str | None = None

    @computed_field
    @property
    def status(self) -> ReadinessStatus:
        """Ready applies only to the requested scope and explicit requirements."""
        return ReadinessStatus.BLOCKED if any(f.blocking for f in self.findings) else ReadinessStatus.READY


def _sha(path: Path) -> str:
    """Hash exactly the bytes used by a declaration or its referenced artifact."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def execution_readiness(
    path: str | Path, *, static_only: bool = False,
    mechatronics: str | Path | None = None,
    require_free_bodies: tuple[str, ...] = (), require_observations: tuple[str, ...] = (),
    require_actions: tuple[str, ...] = (),
    require_evidence: Literal['task-completion', 'hardware-verification'] | None = None,
) -> ExecutionReadinessReport:
    """Aggregate independent blockers; initialize native models only after preflight.

    Reuse CAD declarations, MachinePackage validation, pinned native loaders and
    adapter observation contracts. No lease, arm, mj_step or task execution occurs.
    A successful report cannot establish reachability, task completion or hardware
    validity. Temporary compiled bundles are discarded rather than published.
    """
    path = Path(path).resolve()
    root = path.parent
    report = ExecutionReadinessReport(scope='declarations' if static_only else 'native-initialization',
        requirements={'free_bodies': list(require_free_bodies), 'observations': list(require_observations),
                      'mechatronics': ['declared-dc-envelope'] if mechatronics else [],
                      'actions': list(require_actions), 'evidence': [require_evidence] if require_evidence else []})
    for distribution in ('openforma', 'formacad', 'cadquery', 'mujoco', 'numpy', 'scipy', 'pydantic'):
        try:
            report.dependencies[distribution] = importlib.metadata.version(distribution)
        except importlib.metadata.PackageNotFoundError:
            report.dependencies[distribution] = None
    report.validator_sha256 = digest({name: _sha(Path(__file__).with_name(name)) for name in
        ('readiness.py', 'diagnostics.py', 'cad_contract.py', 'cad_mujoco.py', 'mujoco_joints.py', 'package.py', 'models.py', 'mechatronics.py')} |
        {'electronics/' + name: _sha(Path(__file__).parent.parent / 'electronics' / name) for name in
         ('contracts.py', 'models.py', 'power.py', 'validation.py')})

    def finding(code: str, classification: str, owner: str, location: str, message: str,
                remediation: str, *, refs: list[str] | None = None, blocking: bool = True,
                evidence: dict | None = None, method: str = 'declaration') -> None:
        """Append a shared-vocabulary diagnostic with an actionable owner."""
        report.findings.append(ExecutionFinding(code=code, classification=classification, owner=owner,
            location=location, message=message, remediation=remediation, component_refs=refs or [],
            blocking=blocking, severity='error' if blocking else 'warning', evidence=evidence or {}, method=method))

    def pin(file: Path, label: str, expected: str | None = None) -> bool:
        """Validate containment and hash files without reading outside the package."""
        file = file.resolve()
        if not file.is_relative_to(root):
            finding('artifact_path', 'invalid', 'control.package', label, 'Artifact escapes the input directory.', 'Use a package-local path.')
            return False
        if not file.is_file():
            report.artifacts[label] = None
            finding('artifact_missing', 'missing', 'control.package', label, 'Referenced artifact is missing.', 'Supply the exact declared artifact.')
            return False
        actual = _sha(file)
        report.artifacts[label] = actual
        if expected is not None and actual != expected:
            finding('artifact_hash', 'invalid', 'control.package', label, 'Artifact differs from its declared revision.',
                    'Restore the pinned artifact or regenerate the declaration and dependent evidence.', evidence={'expected': expected, 'actual': actual})
            return False
        return True

    def capture(error: Exception, owner: str, location: str) -> None:
        """Preserve typed witnesses; never classify arbitrary message substrings."""
        if isinstance(error, (ExecutionContractError, PhysicalStateError)):
            report.findings.append(error.finding)
        elif isinstance(error, ValidationError):
            for item in error.errors(include_input=False, include_context=False, include_url=False):
                loc = '.'.join(str(v) for v in item['loc'])
                finding('schema.' + item['type'], 'missing' if item['type'] == 'missing' else 'invalid',
                        owner, location + ('.' + loc if loc else ''), item['msg'],
                        'Correct the specified declaration field using its existing schema.')
        elif isinstance(error, (ImportError, ModuleNotFoundError)):
            finding('backend_unavailable', 'unavailable', owner, location, str(error), 'Install the required backend in the selected environment.')
        elif isinstance(error, FileNotFoundError):
            finding('artifact_missing', 'missing', owner, location, str(error), 'Supply the referenced local artifact.')
        elif isinstance(error, ValueError):
            finding('contract_invalid', 'invalid', owner, location, str(error), 'Correct the declaration against the named owner contract; no backend fallback is applied.')
        else:
            finding('inspection_error', 'error', owner, location, f'{type(error).__name__}: {error}',
                    'Investigate the backend error; this is not a design-infeasibility verdict.')

    def finish() -> ExecutionReadinessReport:
        """Bind results to inputs, requirements, validator source and backend versions."""
        tracked = {**report.artifacts}
        if report.input_sha256 is not None:
            tracked[path.name] = report.input_sha256
        for label, before in tracked.items():
            file = (root / label).resolve()
            if not file.is_relative_to(root):
                continue
            try:
                after = _sha(file) if file.is_file() else None
            except OSError as error:
                capture(error, 'control.artifacts', label)
                after = None
            if before != after:
                finding('input_revision_changed', 'invalid', 'control.artifacts', label,
                        'An input changed while preflight was inspecting it.', 'Freeze the input revision and rerun preflight.',
                        evidence={'before': before, 'after': after})
                report.native_initialization_verified = False
                report.mechatronic_envelope_checked = False
                report.completed_checks = [c for c in report.completed_checks if c not in {'native-binding-and-initial-state', 'declared-dc-mechatronic-envelope'}]
        report.input_fingerprint = digest(dict(input=report.input_sha256, artifacts=report.artifacts,
            scope=report.scope, requirements=report.requirements, dependencies=report.dependencies,
            validator=report.validator_sha256))
        return report

    if not path.is_file():
        finding('input_missing', 'missing', 'control.input', str(path), 'Input declaration does not exist.', 'Supply a CAD request, native configuration or machine package.')
        return finish()
    try:
        input_bytes = path.read_bytes()
        report.input_sha256 = hashlib.sha256(input_bytes).hexdigest()
        raw = json.loads(input_bytes.decode('utf-8'))
        if not isinstance(raw, dict):
            raise ValueError('Expected a JSON object declaration.')
    except (ValueError, UnicodeError, OSError) as error:
        capture(error, 'control.input', str(path))
        return finish()

    mechatronic_contract = None
    if mechatronics is not None:
        try:
            from .mechatronics import MechatronicContract
            sidecar = Path(mechatronics).resolve()
            label = sidecar.relative_to(root).as_posix() if sidecar.is_relative_to(root) else sidecar.as_posix()
            if pin(sidecar, label):
                mechatronic_contract = MechatronicContract.model_validate_json(sidecar.read_bytes())
        except Exception as error:
            capture(error, 'mechatronics.contract', 'mechatronics')

    package = None
    config = None
    config_path = path
    spec = None
    try:
        if raw.get('format') == 'forma.machine-package':
            report.input_kind = 'machine-package'
            package = MachinePackage.model_validate(raw)
            for artifact in package.artifacts:
                pin(root / artifact.path, artifact.path, artifact.sha256)
            if any(f.blocking for f in report.findings):
                return finish()
            package = load_machine_package(path)
            if package.adapter.adapter_id != 'forma.mujoco-joints':
                finding('adapter_unsupported', 'unsupported', 'control.package', 'adapter',
                        'This preflight covers only the native MuJoCo adapter.', 'Use the owning backend validator; do not substitute a different adapter.')
                return finish()
            configs = [a for a in package.artifacts if a.role == 'mujoco-joints']
            if len(configs) != 1:
                finding('native_adapter_artifact', 'missing' if not configs else 'invalid', 'control.package', 'artifacts',
                        'Native readiness requires exactly one mujoco-joints artifact.',
                        'Declare the existing native adapter configuration; other backends are not covered by this preflight.')
                return finish()
            config_path = root / configs[0].path
        if package is not None or raw.get('format') == 'forma.mujoco-joints' or ('model' in raw and 'bindings' in raw):
            from .mujoco_joints import MujocoJointConfiguration
            report.input_kind = report.input_kind if package else 'mujoco-joints'
            config = MujocoJointConfiguration.model_validate_json(config_path.read_bytes())
            for artifact in config.artifacts:
                pin(config_path.parent / artifact.path, (config_path.parent / artifact.path).relative_to(root).as_posix(), artifact.sha256)
            if package and package.definition != config.definition:
                finding('definition_mismatch', 'invalid', 'control.package', 'definition', 'Package and native configuration definitions differ.', 'Regenerate both from the same machine revision.')
        elif package is None:
            if raw.get('format') is not None:
                finding('input_format_unsupported', 'unsupported', 'control.input', 'format',
                        'This input format has no registered execution-readiness adapter.', 'Use a CAD build request, MuJoCo configuration or MachinePackage; retain other domain validators.')
                return finish()
            report.input_kind = 'cad-build'
            spec = CadMachineBuild.model_validate(raw)
            report.findings.extend(inspect_cad_inputs(spec, root))
            for ref, filename in spec.step_files.items():
                asset = (root / filename).resolve()
                if asset.is_relative_to(root):
                    report.artifacts[filename] = _sha(asset) if asset.is_file() else None
            for body in require_free_bodies:
                if body not in spec.free_bodies:
                    finding('free_body_required', 'invalid', 'control.mobility', 'free_bodies',
                            'Required loose root is not declared free.', 'Add the existing root ID to free_bodies or revise the requested mobility.', refs=[body])
            default_density = sorted(set(spec.step_files) - spec.density_kg_m3.keys())
            if default_density:
                finding('density_assumed', 'unverified', 'mechanical.material', 'density_kg_m3',
                        'Some occurrences use the default 1000 kg/m3 density.', 'Declare material density before making rated load claims.',
                        refs=default_density, blocking=False, evidence={'default_kg_m3': 1000.0})
        if not any(f.blocking for f in report.findings):
            report.completed_checks.append('schema-and-declared-references')
    except Exception as error:
        capture(error, 'control.contract', 'input')
        return finish()

    for action in require_actions:
        if package is None or action not in {a.action_id for a in package.actions}:
            finding('action_missing', 'missing', 'control.actions', 'actions', 'Required action is not declared.', 'Provide a MachinePackage with this declared action and completion contract.', refs=[action])
    if static_only:
        finding('native_not_run', 'unverified', 'control.native', 'native-initialization', 'Native initialization was not requested.', 'Run without --static-only before claiming native readiness.', blocking=False, method='not-run')
        if require_observations or (require_free_bodies and spec is None):
            finding('native_requirements_unverified', 'unverified', 'control.native', 'requirements', 'Native observation/mobility requirements need adapter inspection.', 'Run native preflight.', method='not-run')
    else:
        required = ('mujoco', 'opencad', 'cadquery', 'scipy') if spec else ('mujoco',)
        for module in required:
            if importlib.util.find_spec(module) is None:
                finding('backend_unavailable', 'unavailable', 'environment.dependencies', module, f'Required backend {module} is unavailable.', 'Install the matching backend; do not substitute ideal kinematics.', refs=[module])
        if not any(f.blocking for f in report.findings):
            adapter = None
            try:
                from .mujoco_joints import MujocoJointAdapter, load_mujoco_configuration
                with tempfile.TemporaryDirectory(prefix='forma-readiness-') as temporary:
                    if spec:
                        from .cad_mujoco import build_cad_mujoco
                        config_path = build_cad_mujoco(spec, root, Path(temporary) / 'bundle')
                        config = load_mujoco_configuration(config_path)
                    adapter = MujocoJointAdapter(config, config_path.parent)
                    if package and adapter.describe() != package.adapter:
                        raise ValueError('Installed native adapter contract differs from the machine package binding.')
                    report.generated_configuration_sha256 = config.sha256
                    report.native_initialization_verified = True
                    report.completed_checks.append('native-binding-and-initial-state')
                    if mechatronic_contract is not None:
                        from .mechatronics import validate_mechatronics
                        effort_limits = {}
                        for aid, binding in config.bindings.items():
                            actuator_id = adapter.model.actuator(binding.actuator).id
                            effort_limits[aid] = (max(abs(float(v)) for v in adapter.model.actuator_forcerange[actuator_id])
                                if adapter.model.actuator_forcelimited[actuator_id] else None)
                        checks = validate_mechatronics(mechatronic_contract, config.definition, effort_limits)
                        report.findings.extend(checks)
                        report.mechatronic_envelope_checked = not checks
                        if not checks:
                            report.completed_checks.append('declared-dc-mechatronic-envelope')
                    for observation in require_observations:
                        if observation not in adapter.describe().observations:
                            finding('observation_unsupported', 'unsupported', 'control.observations', 'requirements.observations', 'Native adapter does not expose the requested observation.', 'Use a supported native observation or implement its reusable adapter contract.', refs=[observation])
                    for body in require_free_bodies:
                        try:
                            bid = adapter.model.body(body).id
                            joint_ids = range(int(adapter.model.body_jntadr[bid]), int(adapter.model.body_jntadr[bid] + adapter.model.body_jntnum[bid]))
                            free = any(int(adapter.model.jnt_type[j]) == 0 for j in joint_ids)
                        except KeyError:
                            free = False
                        if not free:
                            finding('free_body_required', 'invalid', 'control.mobility', 'native.bodies', 'Required body has no native free joint.', 'Declare a free root body in the source model.', refs=[body])
                    if config.physical_limits is None:
                        finding('physical_guards_absent', 'unverified', 'control.physical-validity', 'physical_limits', 'This native configuration has no physical validity policy.', 'Adopt declared physical guards before claiming physically bounded execution.', blocking=False)
            except Exception as error:
                capture(error, 'control.native', 'native-initialization')
            finally:
                if adapter is not None:
                    adapter.close()
        else:
            finding('native_blocked', 'unverified', 'control.native', 'native-initialization', 'Native checks did not run because prerequisites are blocked.', 'Resolve the reported prerequisites, then rerun.', blocking=False, method='not-run')
    if not report.mechatronic_envelope_checked:
        finding('mechatronics_not_established', 'unverified', 'mechatronics.compatibility', 'mechatronics',
                'Declared mechatronic compatibility was not established.',
                'Provide --mechatronics with a pinned supported drive chain and resolve its findings.',
                blocking=mechatronics is not None, method='not-run' if static_only or not report.native_initialization_verified else 'declaration')
    finding('task_not_executed', 'unverified', 'control.actions', 'task-completion', 'Preflight did not execute a task or verify a path.', 'Run the declared action with authoritative outcome observations.', blocking=require_evidence == 'task-completion', method='not-run')
    finding('hardware_not_verified', 'unverified', 'verification.hardware', 'hardware-verification', 'No physical measurements or rated hardware qualification were evaluated.', 'Provide revision-bound physical/rating evidence using existing domain verification contracts.', blocking=require_evidence == 'hardware-verification', method='not-run')
    return finish()


def render_readiness(report: ExecutionReadinessReport) -> str:
    """Render the same structured findings in a concise human-readable report."""
    lines = [f'{report.scope}: {report.status.value}', f'Input fingerprint: {report.input_fingerprint}',
             f'Native initialization verified: {report.native_initialization_verified}; task execution verified: False']
    for item in report.findings:
        refs = ', '.join(item.component_refs) or item.location
        lines.extend([f'[{item.classification}] {item.code} ({item.owner}; {refs})', f'  {item.message}', f'  Next: {item.remediation}'])
    return '\n'.join(lines) + '\n'


def validation_report_draft(report: ExecutionReadinessReport) -> 'ValidationReportDraft':
    """Project execution findings into the existing workspace validation contract.

    The caller supplies real project/revision identities through the existing
    validation service; this adapter never invents UUIDs or persists a lifecycle.
    """
    from forma_core.workspaces.validation.models import (
        ValidationReportDraft, ValidationFindingDraft, ValidationCheckStatus,
        ValidationFindingKind, ValidationSeverity,
    )
    findings = []
    for index, item in enumerate(report.findings):
        status = ValidationCheckStatus.SKIPPED if item.classification in {'unverified', 'unavailable', 'unsupported'} else ValidationCheckStatus.FAILED
        findings.append(ValidationFindingDraft(criterion_id=f'execution.{index}.{item.code}',
            criterion=item.message, kind=ValidationFindingKind.REQUESTED_CHECK, status=status,
            severity=ValidationSeverity.ERROR if item.blocking else ValidationSeverity.WARNING,
            evidence=[report.input_fingerprint, json.dumps(item.evidence, sort_keys=True)],
            remediation=item.remediation, metadata=item.model_dump(mode='json')))
    for index, check in enumerate(report.completed_checks):
        findings.append(ValidationFindingDraft(criterion_id=f'execution.passed.{index}', criterion=check,
            kind=ValidationFindingKind.REQUESTED_CHECK, status=ValidationCheckStatus.PASSED,
            severity=ValidationSeverity.INFO, evidence=[report.input_fingerprint],
            remediation='Retain this scoped result; changed inputs require reevaluation.'))
    return ValidationReportDraft(findings=findings)

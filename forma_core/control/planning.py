"""Bounded OMPL joint-space search over isolated, pinned native collision models."""
from __future__ import annotations

import hashlib
import math
import time
from importlib.metadata import version
from pathlib import Path
from typing import Literal

from pydantic import Field, FiniteFloat, model_validator

from .diagnostics import Classification, ExecutionContractError, ExecutionFinding
from .models import ControlModel
from .mujoco_joints import MujocoJointAdapter, load_mujoco_configuration
from .package import digest


class JointPlanRequest(ControlModel):
    """Exact start/goal and per-axis discrete checking resolution in axis units."""

    format: Literal['forma.joint-plan-request'] = 'forma.joint-plan-request'
    version: Literal[1] = 1
    configuration_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    start: dict[str, FiniteFloat]
    goal: dict[str, FiniteFloat]
    resolution: dict[str, FiniteFloat]
    timeout_s: FiniteFloat = Field(default=2., gt=0, le=30)
    max_checks: int = Field(default=100000, ge=100, le=1000000)

    @model_validator(mode='after')
    def coordinates(self) -> JointPlanRequest:
        """Require explicit, matching axis sets and positive sample spacing."""
        if not self.start or set(self.start) != set(self.goal) or set(self.start) != set(self.resolution):
            raise ValueError('Start, goal and resolution must cover the same nonempty axis set.')
        if any(value <= 0 for value in self.resolution.values()):
            raise ValueError('Every checking resolution must be positive in its axis unit.')
        return self


class JointPlanReport(ControlModel):
    """A sampled geometric path, never an execution or continuous safety receipt."""

    format: Literal['forma.joint-plan'] = 'forma.joint-plan'
    version: Literal[1] = 1
    status: Literal['planned', 'blocked'] = 'blocked'
    scope: Literal['sampled-native-joint-path'] = 'sampled-native-joint-path'
    configuration_sha256: str | None = None
    request_sha256: str | None = None
    report_sha256: str = ''
    planner: str = 'OMPL RRTConnect'
    versions: dict[str, str] = Field(default_factory=dict)
    units: dict[str, str] = Field(default_factory=dict)
    joint_bindings: dict[str, str] = Field(default_factory=dict)
    resolution: dict[str, float] = Field(default_factory=dict)
    waypoints: list[dict[str, float]] = Field(default_factory=list)
    checked_states: int = 0
    findings: list[ExecutionFinding] = Field(default_factory=list)
    execution_verified: Literal[False] = False
    continuous_collision_verified: Literal[False] = False
    collision_scope: str = 'Native MJCF contact masks, exclusions and parent-body filtering; no added exclusions.'


def _block(code: str, message: str, classification: Classification = 'invalid',
           refs: list[str] | None = None) -> ExecutionFinding:
    """Identify why this planning claim is blocked without inventing feasibility."""
    return ExecutionFinding(code=code, location='motion-planning', classification=classification,
        owner='control.planning', component_refs=refs or [], message=message,
        remediation='Resolve the named declaration or unsupported scope and replan the exact revision.')


def _finish(report: JointPlanReport) -> JointPlanReport:
    """Bind the result, including its sampled path, to adapter and planner sources."""
    report.report_sha256 = ''
    sources = {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
               for name in ('planning.py', 'mujoco_joints.py', 'models.py')}
    report.report_sha256 = digest({'report': report.model_dump(mode='json'), 'sources': sources})
    return report


def native_planning_findings(adapter: MujocoJointAdapter) -> list[ExecutionFinding]:
    """Share the supported static-scene boundary across joint and tool planning."""
    import mujoco
    model = adapter.model
    bound = {model.joint(b.joint).id for b in adapter.config.bindings.values()}
    if bound != set(range(model.njnt)) or model.neq or model.nmocap or model.nflex or model.ntendon:
        return [_block('planning_scene_unsupported',
            'Unbound/free joints, equality constraints, mocap, flex and tendons require a different planning model.', 'unsupported')]
    if (model.opt.disableflags & int(mujoco.mjtDisableBit.mjDSBL_CONTACT)
            or not any(model.geom_contype) or not any(model.geom_conaffinity)):
        return [_block('planning_collision_disabled', 'Native contact checking is disabled or has no active mask coverage.', 'unsupported')]
    return []


def plan_joint_path(configuration_path: str | Path, request: JointPlanRequest) -> JointPlanReport:
    """Search an isolated model; never accept or modify a live adapter/runtime.

    Only fully bound scalar joints in a static rigid scene are supported. The
    returned polyline is discretely checked, not dynamically or continuously
    collision-verified. No IK, contact manipulation or execution is performed.
    """
    report = JointPlanReport()
    adapter: MujocoJointAdapter | None = None
    try:
        request = JointPlanRequest.model_validate(request.model_dump())
        report.request_sha256 = digest(request.model_dump(mode='json'))
        path = Path(configuration_path).resolve()
        raw = path.read_bytes()
        config = load_mujoco_configuration(path)
        report.configuration_sha256 = config.sha256
        if config.sha256 != request.configuration_sha256:
            report.findings.append(_block('planning_revision_mismatch', 'Request does not match the exact native configuration.'))
            return _finish(report)
        axes = config.definition.axes
        names = [a.axis_id for a in axes]
        if set(names) != set(request.start):
            report.findings.append(_block('planning_axis_mismatch', 'Specify every declared axis exactly once.'))
            return _finish(report)
        for axis in axes:
            if axis.maximum <= axis.minimum or any(not axis.minimum <= p[axis.axis_id] <= axis.maximum
                                                  for p in (request.start, request.goal)):
                report.findings.append(_block('planning_joint_limit', 'Start/goal exceeds operational joint bounds or axis has no travel.', refs=[axis.axis_id]))
        if report.findings:
            return _finish(report)
        from ompl import base as ob, geometric as og, util as ou
        import mujoco
        adapter = MujocoJointAdapter(config, path.parent)
        model = adapter.model
        report.versions = {'ompl': version('ompl'), 'mujoco': mujoco.__version__}
        report.units = {a.axis_id: a.unit for a in axes}
        report.joint_bindings = {aid: binding.joint for aid, binding in config.bindings.items()}
        report.resolution = dict(request.resolution)
        report.findings.extend(native_planning_findings(adapter))
        if report.findings:
            return _finish(report)
        data = mujoco.MjData(model)
        addresses = [int(model.jnt_qposadr[model.joint(config.bindings[n].joint).id]) for n in names]
        factors = [math.pi / 180 if a.unit == 'degree' else .001 for a in axes]
        spans = [a.maximum-a.minimum for a in axes]
        collision_refs: list[str] = []

        def valid_values(values: list[float]) -> bool:
            """Query native positions/contacts on scratch data, with no integration."""
            nonlocal collision_refs
            report.checked_states += 1
            if report.checked_states > request.max_checks:
                return False
            if any(not a.minimum <= v <= a.maximum for a, v in zip(axes, values)):
                return False
            for address, factor, value in zip(addresses, factors, values):
                data.qpos[address] = value * factor
            mujoco.mj_fwdPosition(model, data)
            for contact in data.contact:
                if float(contact.dist) <= float(contact.includemargin):
                    collision_refs = [model.geom(contact.geom1).name or str(contact.geom1),
                                      model.geom(contact.geom2).name or str(contact.geom2)]
                    return False
            return True

        for label, pose in (('start', request.start), ('goal', request.goal)):
            if not valid_values([pose[n] for n in names]):
                report.findings.append(_block('planning_endpoint_collision', f'{label} has a forbidden native contact.', 'infeasible', collision_refs))
                return _finish(report)
        space = ob.RealVectorStateSpace(len(axes))
        bounds = ob.RealVectorBounds(len(axes))
        bounds.setLow(0.); bounds.setHigh(1.); space.setBounds(bounds)
        # Euclidean normalized segment spacing bounds each axis's native spacing.
        fraction = min(request.resolution[n]/span for n, span in zip(names, spans)) / math.sqrt(len(axes))
        if fraction < 1e-7:
            report.findings.append(_block('planning_resolution_budget', 'Requested spacing exceeds this bounded discrete planner budget.', 'unsupported'))
            return _finish(report)
        space.setLongestValidSegmentFraction(min(.01, fraction))
        setup = og.SimpleSetup(space)

        def values_from_state(state: object) -> list[float]:
            """Convert normalized planner coordinates back to native axis units."""
            return [a.minimum + min(1., max(0., float(state[i]))) * span for i, (a, span) in enumerate(zip(axes, spans))]

        def valid_state(state: object) -> bool:
            """Adapt OMPL validity queries to the shared native model."""
            if any(not 0 <= float(state[i]) <= 1 for i in range(len(axes))):
                return False
            return valid_values(values_from_state(state))

        setup.setStateValidityChecker(valid_state)
        start, goal = space.allocState(), space.allocState()
        for i, (axis, span) in enumerate(zip(axes, spans)):
            start[i] = (request.start[axis.axis_id]-axis.minimum)/span
            goal[i] = (request.goal[axis.axis_id]-axis.minimum)/span
        setup.setStartAndGoalStates(start, goal)
        setup.setPlanner(og.RRTConnect(setup.getSpaceInformation()))
        deadline = time.monotonic() + request.timeout_s
        termination = ob.PlannerTerminationCondition(lambda: time.monotonic() >= deadline or report.checked_states >= request.max_checks)
        # OMPL's process-global logger otherwise contaminates the CLI JSON stream.
        level = ou.getLogLevel()
        try:
            ou.setLogLevel(ou.LOG_NONE)
            setup.solve(termination)
        finally:
            ou.setLogLevel(level)
        if not setup.haveExactSolutionPath():
            report.findings.append(_block('planning_search_exhausted',
                'No exact path found within the search budget; this does not prove infeasibility.', 'unverified'))
            return _finish(report)
        route = [values_from_state(state) for state in setup.getSolutionPath().getStates()]
        # Check exact endpoints, then independently resample every returned edge.
        route[0] = [request.start[n] for n in names]
        route[-1] = [request.goal[n] for n in names]
        for index, target in enumerate(route):
            source = route[max(0, index-1)]
            count = max(1, math.ceil(max(abs(b-a)/request.resolution[n] for a, b, n in zip(source, target, names))))
            for step in range(count+1):
                values = [a+(b-a)*step/count for a,b in zip(source,target)]
                if not valid_values(values):
                    report.findings.append(_block('planning_path_rejected',
                        'Returned path failed independent sampling or exhausted the state-check budget.', 'unverified', collision_refs))
                    return _finish(report)
        # Revalidate pinned assets and configuration before publishing a receipt.
        adapter._verified_inputs()
        if path.read_bytes() != raw:
            report.findings.append(_block('planning_input_changed', 'Configuration changed during search.'))
            return _finish(report)
        report.waypoints = [dict(zip(names, values)) for values in route]
        report.status = 'planned'
    except ImportError as error:
        report.findings.append(_block('planning_backend_unavailable', str(error), 'unavailable'))
    except ExecutionContractError as error:
        report.findings.append(error.finding)
    except (ValueError, TypeError, KeyError) as error:
        report.findings.append(_block('planning_input_invalid', str(error)))
    except OSError as error:
        report.findings.append(_block('planning_input_unavailable', str(error), 'missing'))
    except Exception as error:
        report.findings.append(_block('planning_backend_error', f'{type(error).__name__}: {error}', 'error'))
    finally:
        if adapter is not None:
            adapter.close()
    return _finish(report)

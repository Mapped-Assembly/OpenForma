"""Generic world-frame site-pose IK followed by the existing native path planner."""
from __future__ import annotations

import hashlib
import math
import time
from importlib.metadata import version
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, FiniteFloat, model_validator

from .diagnostics import ExecutionContractError, ExecutionFinding
from .models import ControlModel
from .mujoco_joints import MujocoJointAdapter, load_mujoco_configuration
from .package import digest
from .planning import JointPlanRequest, JointPlanReport, _block, native_planning_findings, plan_joint_path


class ToolPoseTarget(ControlModel):
    """A named native site and explicit world pose; quaternion order is w,x,y,z."""

    site: str = Field(min_length=1)
    frame: Literal['world'] = 'world'
    position_mm: list[FiniteFloat] = Field(min_length=3, max_length=3)
    quaternion_wxyz: list[FiniteFloat] = Field(min_length=4, max_length=4)
    position_tolerance_mm: FiniteFloat = Field(default=.1, gt=0)
    orientation_tolerance_degree: FiniteFloat = Field(default=.1, gt=0, le=180)

    @model_validator(mode='after')
    def unit_quaternion(self) -> ToolPoseTarget:
        """Reject ambiguous/nonunit rotations rather than silently normalizing input."""
        if abs(sum(v*v for v in self.quaternion_wxyz)-1)>1e-6:
            raise ValueError('quaternion_wxyz must have unit length.')
        return self


class ToolPlanRequest(ControlModel):
    """Bound the numerical IK search and supply the existing joint planner inputs."""

    format: Literal['forma.tool-plan-request'] = 'forma.tool-plan-request'
    version: Literal[1] = 1
    configuration_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    start: dict[str, FiniteFloat]
    resolution: dict[str, FiniteFloat]
    target: ToolPoseTarget
    seeds: int = Field(default=4, ge=1, le=16)
    random_seed: int = Field(default=0, ge=0, le=4294967295)
    max_evaluations: int = Field(default=2000, ge=10, le=20000)
    timeout_s: FiniteFloat = Field(default=5., gt=0, le=30)
    path_timeout_s: FiniteFloat = Field(default=1., gt=0, le=30)
    max_checks: int = Field(default=100000, ge=100, le=1000000)


class ToolPlanReport(ControlModel):
    """Revision-bound IK and path evidence; execution remains a separate operation."""

    format: Literal['forma.tool-plan'] = 'forma.tool-plan'
    version: Literal[1] = 1
    status: Literal['planned', 'blocked'] = 'blocked'
    request_sha256: str = ''
    report_sha256: str = ''
    configuration_sha256: str | None = None
    target: ToolPoseTarget | None = None
    solver: str = 'scipy.optimize.least_squares:trf'
    versions: dict[str,str] = Field(default_factory=dict)
    evaluations: int = 0
    attempts: list[dict[str,Any]] = Field(default_factory=list)
    joint_request: JointPlanRequest | None = None
    joint_plan: JointPlanReport | None = None
    pose: dict[str,Any] | None = None
    findings: list[ExecutionFinding] = Field(default_factory=list)
    execution_verified: Literal[False] = False


def site_pose_evidence(model: Any, data: Any, target: ToolPoseTarget) -> dict[str,Any]:
    """Measure a native site's world pose without forwarding or stepping the model."""
    import mujoco
    import numpy as np
    site = model.site(target.site).id
    quat = np.zeros(4); rotation = np.zeros(3)
    mujoco.mju_mat2Quat(quat, data.site_xmat[site])
    mujoco.mju_subQuat(rotation, np.asarray(target.quaternion_wxyz), quat)
    position = data.site_xpos[site]*1000
    distance = float(np.linalg.norm(position-np.asarray(target.position_mm)))
    angle = math.degrees(float(np.linalg.norm(rotation)))
    return dict(site=target.site,frame='world',position_mm=position.tolist(),quaternion_wxyz=quat.tolist(),
        position_error_mm=distance,orientation_error_degree=angle,
        satisfied=distance<=target.position_tolerance_mm and angle<=target.orientation_tolerance_degree,
        provenance='simulated-ground-truth')


def _finish_tool(report: ToolPlanReport) -> ToolPlanReport:
    """Pin the combined result to its inputs, returned path and IK implementation."""
    report.report_sha256 = ''
    report.report_sha256 = digest(dict(report=report.model_dump(mode='json'),
        source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()))
    return report


def plan_tool_pose(configuration: str | Path, request: ToolPlanRequest) -> ToolPlanReport:
    """Solve bounded site-pose IK in scratch data and search an executable joint path.

    Numerical exhaustion is unverified, not proof of unreachable geometry. Each
    converged candidate must pass the existing contact-aware path planner.
    """
    report = ToolPlanReport()
    adapter: MujocoJointAdapter | None = None
    try:
        import mujoco
        import numpy as np
        from scipy.optimize import least_squares
        request = ToolPlanRequest.model_validate(request.model_dump())
        report.request_sha256 = digest(request.model_dump(mode='json'))
        report.target = request.target
        report.versions = {'scipy':version('scipy'),'mujoco':mujoco.__version__}
        path = Path(configuration).resolve(); raw = path.read_bytes()
        config = load_mujoco_configuration(path)
        report.configuration_sha256 = config.sha256
        if config.sha256 != request.configuration_sha256:
            raise ValueError('Tool request configuration revision mismatch.')
        # Reuse exact axis/resolution validation, including finite values.
        base = JointPlanRequest(configuration_sha256=config.sha256,start=request.start,goal=request.start,
            resolution=request.resolution,timeout_s=request.path_timeout_s,max_checks=request.max_checks)
        axes = config.definition.axes; names = [a.axis_id for a in axes]
        if set(names)!=set(request.start) or any(not a.minimum<=request.start[a.axis_id]<=a.maximum for a in axes):
            raise ValueError('Start must cover every axis within its operational bounds.')
        adapter = MujocoJointAdapter(config,path.parent)
        report.findings.extend(native_planning_findings(adapter))
        if report.findings:
            return _finish_tool(report)
        model = adapter.model; data = mujoco.MjData(model)
        sid = model.site(request.target.site).id
        if not sid>=0:
            raise ValueError('Unknown native tool site.')
        low = np.asarray([a.minimum for a in axes]); span = np.asarray([a.maximum-a.minimum for a in axes])
        addresses = [adapter._ids[n][0] for n in names]; factors = np.asarray([adapter._ids[n][3] for n in names])
        target_pos = np.asarray(request.target.position_mm)
        target_quat = np.asarray(request.target.quaternion_wxyz)
        deadline = time.monotonic()+request.timeout_s

        def set_state(values: Any) -> None:
            """Perform forward kinematics only in isolated solver data."""
            data.qpos[addresses] = (low+np.asarray(values)*span)*factors
            mujoco.mj_fwdPosition(model,data)

        def residual(values: Any) -> Any:
            """Scale world translation and shortest rotation errors by tolerances."""
            if report.evaluations>=request.max_evaluations or time.monotonic()>=deadline:
                raise TimeoutError('IK evaluation/time budget exhausted.')
            report.evaluations += 1
            set_state(values)
            quat = np.zeros(4); rot = np.zeros(3)
            mujoco.mju_mat2Quat(quat,data.site_xmat[sid])
            mujoco.mju_subQuat(rot,target_quat,quat)
            return np.concatenate(((data.site_xpos[sid]*1000-target_pos)/request.target.position_tolerance_mm,
                                   rot/math.radians(request.target.orientation_tolerance_degree)))

        rng = np.random.default_rng(request.random_seed)
        seeds = [(np.asarray([request.start[n] for n in names])-low)/span]
        seeds.extend(rng.uniform(0,1,len(names)) for _ in range(request.seeds-1))
        for seed in seeds:
            result = least_squares(residual,seed,bounds=(np.zeros(len(names)),np.ones(len(names))),
                method='trf',max_nfev=request.max_evaluations,ftol=1e-10,xtol=1e-10,gtol=1e-10)
            set_state(result.x)
            pose = site_pose_evidence(model,data,request.target)
            attempt = dict(pose=pose,optimizer_status=int(result.status)); report.attempts.append(attempt)
            if not pose['satisfied']:
                continue
            remaining = deadline-time.monotonic()
            if remaining<=0:
                break
            goal = dict(zip(names,(low+result.x*span).tolist()))
            joint_request = base.model_copy(update={'goal':goal,'timeout_s':min(request.path_timeout_s,remaining)})
            route = plan_joint_path(path,joint_request)
            attempt['path_findings'] = [f.model_dump(mode='json') for f in route.findings]
            if route.status!='planned':
                continue
            adapter._verified_inputs()
            if path.read_bytes()!=raw:
                raise ValueError('Native configuration changed during tool planning.')
            report.joint_request,report.joint_plan,report.pose = joint_request,route,pose
            report.status = 'planned'
            return _finish_tool(report)
        report.findings.append(_block('tool_solution_not_found',
            'No pose-and-path solution found within the declared seeds/budget; unreachable geometry is not proven.', 'unverified'))
    except TimeoutError as error:
        report.findings.append(_block('tool_search_budget',str(error),'unverified'))
    except ImportError as error:
        report.findings.append(_block('tool_backend_unavailable',str(error),'unavailable'))
    except ExecutionContractError as error:
        report.findings.append(error.finding)
    except (ValueError,KeyError,TypeError) as error:
        report.findings.append(_block('tool_input_invalid',str(error)))
    except OSError as error:
        report.findings.append(_block('tool_input_missing',str(error),'missing'))
    except Exception as error:
        report.findings.append(_block('tool_backend_error',f'{type(error).__name__}: {error}','error'))
    finally:
        if adapter is not None:
            adapter.close()
    return _finish_tool(report)

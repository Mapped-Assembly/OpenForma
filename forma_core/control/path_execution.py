"""Feedback-gated native path dispatch through an existing registered action."""
from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
import hashlib
import math
from typing import TYPE_CHECKING
import uuid

from .models import ActionCommand, PathCommand
from .package import digest, MachinePackage

if TYPE_CHECKING:
    from .runtime import MachineRuntime


def native_model_digest(adapter: object) -> str:
    """Fingerprint the compiled model, including obstacle/contact/drive mutations."""
    import mujoco
    import numpy as np
    buffer = np.zeros(mujoco.mj_sizeModel(adapter.model), dtype=np.uint8)
    mujoco.mj_saveModel(adapter.model, buffer=buffer)
    return hashlib.sha256(buffer.tobytes()).hexdigest()


class PathExecution:
    """One active route on the serialized machine loop; no new control authority."""

    def __init__(self) -> None:
        """Keep bounded receipts without starting jobs, threads or background traffic."""
        self.records: OrderedDict[str, dict] = OrderedDict()
        self.current: str | None = None
        self.command: PathCommand | None = None
        self.index = 0
        self.action_run: str | None = None

    def snapshot(self, run_id: str | None = None) -> dict | None:
        """Return an isolated receipt including per-waypoint native evidence."""
        return deepcopy(self.records.get(run_id or self.current))

    def active(self) -> bool:
        """Whether any route remains eligible to advance."""
        return self.current is not None and self.records[self.current]['status'] == 'running'

    def prepare(self, command: PathCommand, runtime: MachineRuntime) -> dict:
        """Recheck incoming path data and native geometry before changing motion."""
        from .runtime import ControlError
        from .mujoco_joints import MujocoJointAdapter
        from .planning import JointPlanRequest, JointPlanReport, _finish
        import mujoco
        if type(runtime.adapter) is not MujocoJointAdapter or runtime.action_execution is None:
            raise ControlError('path_native_action_contract_required')
        if runtime.plans or self.active():
            raise ControlError('path_motion_busy')
        execution = runtime.action_execution
        checked_package = MachinePackage.model_validate(execution.package.model_dump())
        if (checked_package.definition != runtime.definition
                or runtime.adapter.config.definition != runtime.definition
                or {a.axis_id:a for a in checked_package.definition.axes} != runtime.axes):
            raise ControlError('path_definition_changed')
        action = execution.actions.get(command.action_id)
        if (action is None or action.handler != 'move' or action.targets
                or set(action.axes) != set(runtime.axes)
                or set(action.parameter_axes.values()) != set(runtime.axes)
                or len(action.parameters) != len(runtime.axes)
                or not action.completion.positions or action.completion.source != 'simulated'):
            raise ControlError('path_parameterized_position_action_required')
        if action != next(a for a in checked_package.actions if a.action_id == command.action_id):
            raise ControlError('path_action_binding_changed')
        request = JointPlanRequest.model_validate(command.request)
        report = JointPlanReport.model_validate(command.report)
        tool_target = None
        if command.tool_target is not None:
            from .tool_planning import ToolPoseTarget
            tool_target = ToolPoseTarget.model_validate(command.tool_target)
        if len(report.waypoints) < 2 or len(report.waypoints) > 1000 or report.status != 'planned' or report.findings:
            raise ControlError('path_report_invalid')
        supplied = report.report_sha256
        if _finish(report.model_copy(deep=True)).report_sha256 != supplied:
            raise ControlError('path_report_digest_mismatch')
        adapter = runtime.adapter
        if (report.configuration_sha256 != request.configuration_sha256
                or request.configuration_sha256 != adapter.config.sha256
                or execution.package.adapter != adapter.describe()
                or report.request_sha256 != digest(request.model_dump(mode='json'))):
            raise ControlError('path_revision_mismatch')
        if (report.waypoints[0] != request.start or report.waypoints[-1] != request.goal
                or set(request.start) != set(runtime.axes)
                or report.resolution != request.resolution
                or report.units != {a: spec.unit for a, spec in runtime.axes.items()}
                or report.joint_bindings != {a: b.joint for a,b in adapter.config.bindings.items()}):
            raise ControlError('path_coordinates_mismatch')
        if set(command.tracking_tolerance) != set(runtime.axes) or any(
                not 0 < command.tracking_tolerance[a] <= request.resolution[a] for a in runtime.axes):
            raise ControlError('path_tracking_tolerance_invalid')
        # A hash is not proof: independently check every submitted segment.
        fresh = MujocoJointAdapter(adapter.config, adapter.root)
        try:
            if native_model_digest(fresh) != native_model_digest(adapter):
                raise ControlError('path_live_model_changed')
            model = fresh.model
            if (set(model.joint(b.joint).id for b in fresh.config.bindings.values()) != set(range(model.njnt))
                    or model.neq or model.nmocap or model.nflex or model.ntendon
                    or model.opt.disableflags & int(mujoco.mjtDisableBit.mjDSBL_CONTACT)
                    or not any(model.geom_contype) or not any(model.geom_conaffinity)):
                raise ControlError('path_scene_unsupported')
            data = mujoco.MjData(model)
            checks = 0
            for index, target in enumerate(report.waypoints):
                if set(target) != set(runtime.axes):
                    raise ControlError('path_coordinates_mismatch')
                packet = self._action_command(command, target, action.parameter_axes)
                execution.prepare(packet, adapter)  # Existing parameter and dispatch validation.
                if any(not runtime.axes[a].minimum <= value <= runtime.axes[a].maximum for a,value in target.items()):
                    raise ControlError('path_position_limit')
                source = report.waypoints[max(0,index-1)]
                count = max(1, math.ceil(max(abs(target[a]-source[a])/request.resolution[a] for a in target)))
                if checks + count + 1 > min(request.max_checks, 100000):
                    raise ControlError('path_validation_budget')
                for step in range(count+1):
                    checks += 1
                    for a,value in target.items():
                        address, _, _, factor = fresh._ids[a]
                        data.qpos[address] = (source[a]+(value-source[a])*step/count)*factor
                    mujoco.mj_fwdPosition(model,data)
                    if any(c.dist <= c.includemargin for c in data.contact):
                        raise ControlError('path_native_collision')
            adapter._verified_inputs()
            if tool_target is not None:
                from .tool_planning import site_pose_evidence
                if not site_pose_evidence(model,data,tool_target)['satisfied']:
                    raise ControlError('path_tool_goal_mismatch')
        finally:
            fresh.close()
        self._at_start(runtime, request.start, command.start_tolerance)
        return dict(waypoints=report.waypoints, model_sha256=native_model_digest(adapter),
            configuration_sha256=adapter.config.sha256, package_sha256=execution.package.sha256,
            definition_sha256=digest({a:spec.model_dump(mode='json') for a,spec in runtime.axes.items()}),
            tool_target=tool_target.model_dump(mode='json') if tool_target else None,
            report_sha256=report.report_sha256, validated_states=checks)

    @staticmethod
    def _at_start(runtime: MachineRuntime, start: dict[str,float], tolerance: float) -> None:
        """Require fresh simulated feedback and commanded state at the path start."""
        from .runtime import ControlError
        for axis,position in start.items():
            feedback = runtime.feedback.axes.get(axis)
            actual = feedback.simulated if feedback else None
            commanded = runtime.commanded[axis]
            if actual is None or commanded is None or abs(actual-position)>tolerance or abs(commanded-position)>tolerance:
                raise ControlError('path_start_mismatch')

    @staticmethod
    def _action_command(command: PathCommand, target: dict[str,float], bindings: dict[str,str]) -> ActionCommand:
        """Map a waypoint onto the registered action's existing named parameters."""
        return ActionCommand(protocol_version=2,session_id=command.session_id,lease_id=command.lease_id,
            seq=command.seq,op='action',action_id=command.action_id,
            parameters={parameter:target[axis] for parameter,axis in bindings.items()})

    def begin(self, command: PathCommand, prepared: dict, runtime: MachineRuntime) -> str:
        """Start only after the normal command authority and revision checks pass."""
        self.command = command.model_copy(deep=True)
        run_id = uuid.uuid4().hex
        self.current = run_id
        self.records[run_id] = dict(run_id=run_id,status='running',reason=None,
            owner_id=runtime.owner['owner_id'], command_seq=command.seq, action_id=command.action_id,
            **prepared, waypoint_count=len(prepared['waypoints'])-1,completed_waypoints=0,actions=[],
            started_uptime_ms=round((runtime.clock()-runtime.started)*1000),completed_uptime_ms=None)
        while len(self.records)>20:
            self.records.popitem(last=False)
        self.index = 1
        self._dispatch(runtime)
        return run_id

    def _dispatch(self, runtime: MachineRuntime) -> None:
        """Use unchanged action resolution, motion interpolation and completion rules."""
        execution = runtime.action_execution
        action = execution.actions[self.command.action_id]
        packet = self._action_command(self.command,self.records[self.current]['waypoints'][self.index],action.parameter_axes)
        action,move = execution.prepare(packet,runtime.adapter)
        runtime._move(move.targets,move.rates,True)
        self.action_run = execution.begin(packet,action,move.targets,runtime)

    def interrupt(self, reason: str, runtime: MachineRuntime, *, failed: bool = False) -> None:
        """Stop future dispatch and preserve evidence without taking another owner's control."""
        if not self.active():
            return
        record = self.records[self.current]
        record.update(status='failed' if failed else 'interrupted',reason=reason)
        current = runtime.action_execution.snapshot(self.action_run)
        if current and not any(a['run_id']==current['run_id'] for a in record['actions']):
            record['actions'].append(current)
        runtime._event('path',reason,run_id=self.current)

    def guard(self, runtime: MachineRuntime) -> None:
        """Stop on changed ownership, model/contracts, watchdog state or tracking error."""
        if not self.active():
            return
        record = self.records[self.current]
        reason = None
        if not runtime.owner or runtime.owner['owner_id'] != record['owner_id']:
            reason = 'path_ownership_changed'
        elif runtime.state not in ('ARMED','HOLD'):
            reason = 'path_'+runtime.state.lower()
        else:
            try:
                if (runtime.adapter.config.sha256 != record['configuration_sha256']
                        or runtime.action_execution.package.sha256 != record['package_sha256']
                        or digest({a:spec.model_dump(mode='json') for a,spec in runtime.axes.items()}) != record['definition_sha256']
                        or native_model_digest(runtime.adapter) != record['model_sha256']):
                    reason = 'path_revision_changed'
                authored = next(a for a in runtime.action_execution.package.actions if a.action_id == self.command.action_id)
                if runtime.action_execution.actions.get(self.command.action_id) != authored:
                    reason = 'path_action_binding_changed'
                for axis,tolerance in self.command.tracking_tolerance.items():
                    feedback = runtime.feedback.axes.get(axis)
                    actual = feedback.simulated if feedback else None
                    if actual is None or runtime.commanded[axis] is None or abs(actual-runtime.commanded[axis])>tolerance:
                        reason = reason or 'path_tracking_deviation'
            except Exception:
                reason = 'path_binding_unavailable'
        if reason:
            runtime.plans.clear()
            runtime.targets = dict(runtime.commanded)
            if runtime.state in ('ARMED','HOLD'):
                runtime.state = 'HOLD'
            runtime.action_execution.interrupt(reason,runtime)
            self.interrupt(reason,runtime,failed=True)

    def observe(self, runtime: MachineRuntime) -> None:
        """Advance only after a fresh native action receipt reports completion."""
        self.guard(runtime)
        if not self.active():
            return
        evidence = runtime.action_execution.snapshot(self.action_run)
        if evidence['status']=='running':
            return
        if evidence['status']!='completed':
            self.interrupt('waypoint_'+evidence['status'],runtime,failed=True)
            return
        record = self.records[self.current]
        record['actions'].append(evidence)
        record['completed_waypoints'] += 1
        self.index += 1
        if self.index==len(record['waypoints']):
            if record['tool_target'] is not None:
                from .tool_planning import ToolPoseTarget, site_pose_evidence
                try:
                    pose = site_pose_evidence(runtime.adapter.model,runtime.adapter.data,
                                              ToolPoseTarget.model_validate(record['tool_target']))
                    pose['feedback_sequence'] = runtime.feedback_sequence
                    record['tool_evidence'] = pose
                    if not pose['satisfied']:
                        self.interrupt('path_tool_feedback_mismatch',runtime,failed=True)
                        return
                except (ValueError,KeyError,TypeError):
                    self.interrupt('path_tool_feedback_unavailable',runtime,failed=True)
                    return
            record.update(status='completed',reason='native_waypoint_feedback_satisfied',
                completed_uptime_ms=round((runtime.clock()-runtime.started)*1000))
            runtime._event('path','completed',run_id=self.current)
        else:
            try:
                self._dispatch(runtime)
            except Exception:
                runtime.plans.clear()
                runtime.targets = dict(runtime.commanded)
                runtime.state = 'HOLD'
                runtime.action_execution.interrupt('path_dispatch_failed',runtime)
                self.interrupt('path_dispatch_failed',runtime,failed=True)

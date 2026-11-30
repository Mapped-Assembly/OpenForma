"""Pinned MuJoCo workcell evidence; never synthesize or overwrite payload poses."""
from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import Field, FiniteFloat, model_validator

from forma_core.control.mujoco_joints import MujocoJointAdapter, MujocoJointConfiguration
from forma_core.domains.base import DomainModel, Text
from .interactions import InteractionCommand, InteractionRuntime, rigid


class PhysicsBody(DomainModel):
    """Map a geometry-local frame into one named native body, in millimeters."""

    body: Text
    body_from_geometry_mm: list[list[float]] = Field(default_factory=lambda: np.eye(4).tolist())

    @model_validator(mode='after')
    def valid(self) -> PhysicsBody:
        """Require a rigid transform; scale and reflections are not bindings."""
        rigid(self.body_from_geometry_mm)
        return self


class WorkcellPhysics(DomainModel):
    """Data-only simulation declaration with explicit contact and grasp policy."""

    configuration: MujocoJointConfiguration
    bodies: dict[Text, PhysicsBody]
    grippers: dict[Text, list[Text]] = Field(default_factory=dict)
    allowed_contact_pairs: list[tuple[Text, Text]] = Field(default_factory=list)
    maximum_target_rotation_degree: FiniteFloat = Field(default=180, gt=0, le=360)
    maximum_penetration_mm: FiniteFloat = Field(default=2, gt=0, le=10)
    grasp_slip_mm: FiniteFloat = Field(default=5, gt=0, le=10)
    grasp_slip_degree: FiniteFloat = Field(default=5, gt=0, le=10)
    joint_limit_tolerance: FiniteFloat = Field(default=.5, gt=0, le=1)
    speed_tolerance_fraction: FiniteFloat = Field(default=.1, ge=0, le=.25)


def nearest_revolute_target(previous: float, candidate: float, lower: float, upper: float) -> float:
    """Choose the closest equivalent angle inside declared operational stops."""
    if not all(math.isfinite(x) for x in (previous, candidate, lower, upper)) or lower > upper:
        raise ValueError('Expected finite ordered joint bounds.')
    first = math.ceil((lower-candidate)/360)
    last = math.floor((upper-candidate)/360)
    if first > last:
        raise ValueError('No equivalent angle within joint limits.')
    turn = min(last, max(first, round((previous-candidate)/360)))
    return candidate + 360*turn


class PhysicsEvidence:
    """Check native physics at every solver step and expose authoritative poses."""

    def __init__(self, spec: WorkcellPhysics, root: Path, clock: Callable[[], float]) -> None:
        """Compile verified assets and resolve all body/contact names before arming."""
        self.spec = spec
        self.adapter = MujocoJointAdapter(spec.configuration, root, clock=clock)
        model = self.adapter.model
        self.ids = {name: model.body(binding.body).id for name, binding in spec.bodies.items()}
        self.allowed = {frozenset(pair) for pair in spec.allowed_contact_pairs}
        for pair in spec.allowed_contact_pairs:
            for name in pair:
                model.body(name)
        for actor, fingers in spec.grippers.items():
            if actor not in self.ids or len(set(fingers)) < 2:
                raise ValueError('Grippers require a mapped actor and at least two distinct finger bodies.')
            for name in fingers:
                model.body(name)
        for joint in spec.configuration.bindings.values():
            if not model.jnt_limited[model.joint(joint.joint).id]:
                raise ValueError('Workcell joint travel must be explicitly limited in MJCF.')
        self.solver_steps = 0
        self.failure: str | None = None
        self.adapter.step_observer = self.check_step

    def contacts(self) -> list[dict[str, Any]]:
        """Return native body pairs and solved normal forces, not proximity guesses."""
        a = self.adapter
        result = []
        for i in range(a.data.ncon):
            contact = a.data.contact[i]
            force = np.zeros(6)
            a._mj.mj_contactForce(a.model, a.data, i, force)
            names = [a.model.body(int(a.model.geom_bodyid[g])).name for g in (contact.geom1, contact.geom2)]
            result.append({'bodies': names, 'distance_mm': float(contact.dist*1000),
                           'normal_force_n': float(force[0])})
        return result

    def check_step(self) -> None:
        """Fault on observed limits, overspeed or undeclared penetrating contact."""
        self.solver_steps += 1
        try:
            a = self.adapter
            for axis in a.definition().axes:
                binding = self.spec.configuration.bindings[axis.axis_id]
                joint = a.model.joint(binding.joint).id
                factor = math.pi/180 if axis.unit == 'degree' else .001
                position = a.data.qpos[a.model.jnt_qposadr[joint]]/factor
                speed = abs(a.data.qvel[a.model.jnt_dofadr[joint]]/factor)
                if not axis.minimum-self.spec.joint_limit_tolerance <= position <= axis.maximum+self.spec.joint_limit_tolerance:
                    raise ValueError(f'Observed joint limit exceeded: {axis.axis_id}.')
                if speed > axis.max_rate*(1+self.spec.speed_tolerance_fraction):
                    raise ValueError(f'Observed joint speed exceeded: {axis.axis_id}.')
            for contact in self.contacts():
                pair = frozenset(contact['bodies'])
                if contact['distance_mm'] < -self.spec.maximum_penetration_mm:
                    raise ValueError(f'Contact penetration exceeded: {contact["bodies"]}.')
                if contact['distance_mm'] < 0 and pair not in self.allowed:
                    raise ValueError(f'Undeclared collision: {contact["bodies"]}.')
        except ValueError as exc:
            self.failure = str(exc)
            raise

    def poses(self) -> dict[str, np.ndarray]:
        """Read every geometry pose directly from the native body state."""
        a = self.adapter
        poses = {}
        for name, index in self.ids.items():
            matrix = np.eye(4)
            matrix[:3, :3] = a.data.xmat[index].reshape(3, 3)
            matrix[:3, 3] = a.data.xpos[index]*1000
            poses[name] = matrix @ rigid(self.spec.bodies[name].body_from_geometry_mm)
        return poses

    def synchronize(self, interactions: InteractionRuntime) -> None:
        """Observe relationships without deriving or imposing object motion."""
        poses = self.poses()
        # Adopt actual state even on failure, so a failed replay shows the cause.
        interactions.poses = poses
        if self.failure:
            raise ValueError(self.failure)
        for name, (owner, offset, kind) in list(interactions.parent.items()):
            if kind == 'grasp':
                expected = poses[owner] @ offset
                error = np.linalg.norm(poses[name][:3, 3]-expected[:3, 3])
                rotation = expected[:3, :3].T @ poses[name][:3, :3]
                angle = math.degrees(math.acos(float(np.clip((np.trace(rotation)-1)/2, -1, 1))))
                if error > self.spec.grasp_slip_mm or angle > self.spec.grasp_slip_degree:
                    raise ValueError(f'Observed grasp slip: {name}.')
                self.require_grasp_contact(owner, name)
            elif kind == 'support':
                surface = next((e['surface'] for e in reversed(interactions.events)
                                if e['entity'] == name and e['action'] == 'release'),
                               interactions.entities[name].initial_support)
                interactions._support(name, surface)

    def require_grasp_contact(self, actor: str, entity: str) -> None:
        """Require force-bearing contact from two declared gripper bodies."""
        target = self.spec.bodies[entity].body
        touching = set()
        for c in self.contacts():
            if target in c['bodies'] and c['normal_force_n'] > 1e-6:
                touching.update(set(c['bodies'])-{target})
        if len(touching.intersection(self.spec.grippers.get(actor, []))) < 2:
            raise ValueError(f'Grasp lacks two force-bearing finger contacts: {entity}.')

    def check_commands(self, commands: list[InteractionCommand], interactions: InteractionRuntime) -> None:
        """Require physical evidence before committing symbolic grasp/release events."""
        for cmd in commands:
            if cmd.action == 'grasp':
                self.require_grasp_contact(cmd.actor, cmd.entity)
            elif cmd.action == 'release':
                support = interactions.surfaces[cmd.surface].body_id
                pair = {self.spec.bodies[cmd.entity].body, self.spec.bodies[support].body}
                if not any(set(c['bodies']) == pair and c['normal_force_n'] > 1e-6 for c in self.contacts()):
                    raise ValueError(f'Release lacks force-bearing receiving contact: {cmd.entity}.')

    def receipt(self) -> dict[str, Any]:
        """Identify exact execution assets and observed state, including failed runs."""
        a = self.adapter
        return {'adapter_id': a.describe().adapter_id, 'configuration_sha256': a.config.sha256,
                'artifacts': [x.model_dump(mode='json') for x in a.config.artifacts],
                'engine_version': a._mj.__version__, 'simulation_time_s': float(a.data.time),
                'solver_steps': self.solver_steps, 'contacts': self.contacts(), 'failure': self.failure,
                'pose_authority': 'mujoco', 'payload_pose_overwrites': 0}


def verify_execution_receipt(spec: Any, trace: dict[str, Any]) -> None:
    """Reject a render whose execution authority does not meet the requested fidelity."""
    expected = spec.machine.adapter
    execution = trace.get('execution', {})
    if trace.get('execution_requirement') != spec.execution_requirement or execution.get('adapter_id') != expected.adapter_id:
        raise ValueError('Execution receipt does not meet the requested adapter/fidelity.')
    if spec.execution_requirement == 'contact-physics':
        receipt = trace.get('physics', {})
        if (execution.get('pose_authority') != 'mujoco'
                or receipt.get('adapter_id') != 'forma.mujoco-joints'
                or receipt.get('configuration_sha256') != spec.physics.configuration.sha256
                or receipt.get('artifacts') != [a.model_dump(mode='json') for a in spec.physics.configuration.artifacts]
                or not receipt.get('engine_version')):
            raise ValueError('Missing or mismatched MJCF execution evidence.')
        for frame in trace.get('frames', []):
            evidence = frame.get('physics', {})
            if evidence.get('configuration_sha256') != receipt['configuration_sha256'] or evidence.get('pose_authority') != 'mujoco':
                raise ValueError('Frame lacks matching native pose provenance.')

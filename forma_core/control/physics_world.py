"""Declarative shared physics-world bindings; validation only, never execution."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, FiniteFloat, model_validator

from .models import ControlModel, MachineDefinition
from .mujoco_joints import (
    MujocoAxisBinding, MujocoJointAdapter, MujocoJointConfiguration,
    PhysicalLimits, load_mujoco_configuration,
)
from .package import PackageArtifact, digest, load_machine_package

Id = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]*$")]
Name = Annotated[str, Field(min_length=1)]


class WorldPose(ControlModel):
    """Explicit world-frame initial pose in millimetres and wxyz quaternion."""

    frame_id: Literal["world"] = "world"
    position_mm: tuple[FiniteFloat, FiniteFloat, FiniteFloat]
    quaternion_wxyz: tuple[FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat]

    @model_validator(mode="after")
    def normalized(self) -> WorldPose:
        """Reject non-unit rotations rather than silently normalize."""
        if not math.isclose(sum(x*x for x in self.quaternion_wxyz), 1., abs_tol=1e-6):
            raise ValueError("Initial quaternion must have unit norm.")
        return self


class NativeAxis(ControlModel):
    """Instance-local mapping from one package axis to shared native names."""

    joint: Name
    actuator: Name


class MachineInstance(ControlModel):
    """Reuse a package/configuration pair without changing its local identities."""

    package: Name
    configuration: Name
    root_body: Name
    pose: WorldPose
    axes: dict[Id, NativeAxis] = Field(min_length=1)
    bodies: dict[Name, Name] = Field(default_factory=dict)
    geoms: dict[Name, Name] = Field(default_factory=dict)
    sites: dict[Name, Name] = Field(default_factory=dict)


class WorldEntity(ControlModel):
    """Bind an entity to a native body; geometry and mass live in pinned MJCF."""

    body: Name
    pose: WorldPose
    mobility: Literal["fixed", "free"]
    collision_geoms: list[Name] = Field(min_length=1)
    mass_kg: Annotated[FiniteFloat, Field(gt=0)] | None = None
    initial_support: Id | None = None

    @model_validator(mode="after")
    def physical_fields(self) -> WorldEntity:
        """Free bodies require explicit mass; support is not a custody flag."""
        if self.mobility == "free" and self.mass_kg is None:
            raise ValueError("Free entities require mass_kg.")
        if len(set(self.collision_geoms)) != len(self.collision_geoms):
            raise ValueError("Duplicate collision geom.")
        if self.mobility == "fixed" and self.initial_support is not None:
            raise ValueError("Fixed entities cannot declare initial_support.")
        return self


class PhysicsWorld(ControlModel):
    """V1 binds a precomposed, pinned MJCF to reusable machine packages."""

    format: Literal["forma.physics-world"] = "forma.physics-world"
    version: Literal[1] = 1
    world_id: Id
    model: Name
    artifacts: list[PackageArtifact] = Field(min_length=1)
    physical_limits: PhysicalLimits
    machines: dict[Id, MachineInstance] = Field(min_length=1)
    entities: dict[Id, WorldEntity] = Field(default_factory=dict)

    @model_validator(mode="after")
    def references(self) -> PhysicsWorld:
        """Check identity, pinning and exclusive actuator/joint ownership."""
        paths = {a.path for a in self.artifacts}
        if len(paths) != len(self.artifacts) or self.model not in paths:
            raise ValueError("Unique artifacts must include the world model.")
        if self.machines.keys() & self.entities.keys():
            raise ValueError("Machine and entity IDs must be disjoint.")
        bodies = [m.root_body for m in self.machines.values()] + [e.body for e in self.entities.values()]
        if len(bodies) != len(set(bodies)):
            raise ValueError("Duplicate native body ownership.")
        for m in self.machines.values():
            if not {m.package, m.configuration} <= paths:
                raise ValueError("Machine package and configuration must be hash-pinned.")
        for attr in ("joint", "actuator"):
            names = [getattr(a, attr) for m in self.machines.values() for a in m.axes.values()]
            if len(names) != len(set(names)):
                raise ValueError(f"Duplicate native {attr} ownership.")
        geoms = [g for e in self.entities.values() for g in e.collision_geoms]
        if len(geoms) != len(set(geoms)):
            raise ValueError("Duplicate entity collision geom ownership.")
        for eid, e in self.entities.items():
            if e.initial_support is not None:
                if e.initial_support == eid or e.initial_support not in self.entities:
                    raise ValueError("Unresolved or self-referential initial support.")
                if self.entities[e.initial_support].mobility != "fixed":
                    raise ValueError("V1 initial support must be a fixed entity.")
        return self

    @property
    def sha256(self) -> str:
        """Fingerprint the declaration and pinned artifact digests."""
        return digest(self.model_dump(mode="json"))


def load_physics_world(path: str | Path) -> PhysicsWorld:
    """Read the declaration without importing MuJoCo or stepping physics."""
    return PhysicsWorld.model_validate_json(Path(path).read_bytes())


def _compile_physics_world(path: str | Path, *, retain: bool = False):
    """Compile neutral scratch state using existing native binding validation.

    This checks initial conditions, not grasping, reachability or execution.
    The combined configuration is a validation artifact, not a machine package
    or a replacement runtime. No live world is created.
    """
    import mujoco
    import numpy as np

    path = Path(path)
    world = load_physics_world(path)
    root = path.parent.resolve()
    pinned = {}
    total = 0
    for artifact in world.artifacts:
        file = (root / artifact.path).resolve()
        if not file.is_relative_to(root) or not file.is_file():
            raise ValueError(f"Artifact escapes world or is missing: {artifact.path}")
        total += file.stat().st_size
        if total > 128 * 1024 * 1024:
            raise ValueError("World artifacts exceed 128 MiB.")
        if hashlib.sha256(file.read_bytes()).hexdigest() != artifact.sha256:
            raise ValueError(f"Artifact hash mismatch: {artifact.path}")
        pinned[artifact.path] = file

    axes, bindings, machine_records = [], {}, {}
    for index, (mid, instance) in enumerate(world.machines.items()):
        package = load_machine_package(pinned[instance.package])
        config = load_mujoco_configuration(pinned[instance.configuration])
        if package.definition != config.definition:
            raise ValueError(f"{mid}: package/configuration definition mismatch.")
        if (package.adapter.adapter_id != "forma.mujoco-joints"
                or package.adapter.evidence != "contact-physics"
                or package.adapter.configuration_sha256 != config.sha256
                or package.adapter.actuators != {k: v.actuator for k, v in config.bindings.items()}):
            raise ValueError(f"{mid}: package adapter/configuration binding mismatch.")
        if set(instance.axes) != set(config.bindings):
            raise ValueError(f"{mid}: instance axes must cover package axes exactly.")
        # Ensure nested artifacts are also pinned at the world boundary.
        for owner, artifacts in ((pinned[instance.package], package.artifacts),
                                 (pinned[instance.configuration], config.artifacts)):
            for artifact in artifacts:
                target = (owner.parent / artifact.path).resolve()
                if not target.is_relative_to(root):
                    raise ValueError("Nested artifact escapes world.")
                key = target.relative_to(root).as_posix()
                if key not in pinned:
                    raise ValueError(f"Nested artifact not world-pinned: {key}")
                if next(a.sha256 for a in world.artifacts if a.path == key) != artifact.sha256:
                    raise ValueError(f"Nested artifact digest mismatch: {key}")
        local = MujocoJointAdapter(config, pinned[instance.configuration].parent)
        try:
            if package.adapter != local.describe():
                raise ValueError(f"{mid}: package differs from native adapter contract.")
            for kind, start, count, lookup, mapping in (
                ("body", 1, local.model.nbody, local.model.body, instance.bodies),
                ("geom", 0, local.model.ngeom, local.model.geom, instance.geoms),
                ("site", 0, local.model.nsite, local.model.site, instance.sites),
            ):
                names = {lookup(i).name for i in range(start, count)}
                if "" in names or set(mapping) != names or len(set(mapping.values())) != len(mapping):
                    raise ValueError(f"{mid}: named local {kind} mapping must be exact and unique.")
        finally:
            local.close()
        for j, axis in enumerate(config.definition.axes):
            synthetic = f"m{index}-a{j}"
            axes.append(axis.model_copy(update={"axis_id": synthetic, "joint": None}))
            mapping = instance.axes[axis.axis_id]
            bindings[synthetic] = MujocoAxisBinding.model_validate({
                **config.bindings[axis.axis_id].model_dump(),
                "joint": mapping.joint, "actuator": mapping.actuator,
            })
        machine_records[mid] = {
            "package_sha256": package.sha256, "configuration_sha256": config.sha256,
            "source_machine_id": package.definition.machine_id,
            "root_body": instance.root_body,
            "axes": {k: v.model_dump() for k, v in instance.axes.items()},
            "bodies": instance.bodies, "geoms": instance.geoms, "sites": instance.sites,
        }

    combined = MujocoJointConfiguration(
        definition=MachineDefinition(machine_id="world-validation", name="World validation", axes=axes),
        model=world.model, artifacts=world.artifacts, bindings=bindings,
        maximum_advance_s=0.1, physical_limits=world.physical_limits,
    )
    adapter = MujocoJointAdapter(combined, root)
    try:
        model, data = adapter.model, adapter.data
        if model.nmocap:
            raise ValueError("V1 physical worlds do not allow mocap bodies.")

        def body_id(name: str) -> int:
            result = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, name)
            if result <= 0:
                raise ValueError(f"Unresolved native body: {name}")
            return result

        def descendant(child: int, parent: int) -> bool:
            while child:
                if child == parent:
                    return True
                child = int(model.body_parentid[child])
            return False

        def check_pose(bid: int, pose: WorldPose) -> None:
            if (not np.allclose(data.xpos[bid]*1000, pose.position_mm, rtol=0, atol=1e-4)
                    or not math.isclose(abs(float(np.dot(data.xquat[bid], pose.quaternion_wxyz))),
                                        1., abs_tol=1e-6)):
                raise ValueError(f"Initial pose differs from native model: {model.body(bid).name}")

        roots = [body_id(m.root_body) for m in world.machines.values()]
        roots += [body_id(e.body) for e in world.entities.values()]
        for i, a in enumerate(roots):
            if any(descendant(a, b) or descendant(b, a) for b in roots[:i]):
                raise ValueError("Overlapping machine/entity body ownership.")

        for mid, instance in world.machines.items():
            bid = body_id(instance.root_body)
            check_pose(bid, instance.pose)
            for kind, native_type, mapping in (
                ("body", mujoco.mjtObj.mjOBJ_BODY, instance.bodies),
                ("geom", mujoco.mjtObj.mjOBJ_GEOM, instance.geoms),
                ("site", mujoco.mjtObj.mjOBJ_SITE, instance.sites),
            ):
                for name in mapping.values():
                    nid = mujoco.mj_name2id(model, native_type, name)
                    if nid < 0:
                        raise ValueError(f"{mid}: unresolved native {kind}: {name}")
                    owner = nid if kind == "body" else int((model.geom_bodyid if kind == "geom" else model.site_bodyid)[nid])
                    if not descendant(owner, bid):
                        raise ValueError(f"{mid}: native {kind} outside machine root: {name}")
            for mapping in instance.axes.values():
                jid = model.joint(mapping.joint).id
                if not descendant(int(model.jnt_bodyid[jid]), bid):
                    raise ValueError(f"{mid}: native joint outside machine root.")

        entity_geoms = {}
        for eid, entity in world.entities.items():
            bid = body_id(entity.body)
            check_pose(bid, entity.pose)
            joints = [j for j in range(model.njnt) if descendant(int(model.jnt_bodyid[j]), bid)]
            if entity.mobility == "free":
                if len(joints) != 1 or int(model.jnt_bodyid[joints[0]]) != bid or model.jnt_type[joints[0]] != mujoco.mjtJoint.mjJNT_FREE:
                    raise ValueError(f"{eid}: free entity requires one native free joint.")
                mass = sum(float(model.body_mass[b]) for b in range(1, model.nbody) if descendant(b, bid))
                if not math.isclose(mass, entity.mass_kg, rel_tol=1e-6, abs_tol=1e-9):
                    raise ValueError(f"{eid}: mass differs from native model.")
            elif joints or int(model.body_parentid[bid]) != 0:
                raise ValueError(f"{eid}: fixed entity must be a static world-rooted body.")
            ids = set()
            for name in entity.collision_geoms:
                gid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, name)
                if gid < 0 or not descendant(int(model.geom_bodyid[gid]), bid):
                    raise ValueError(f"{eid}: unresolved or foreign collision geom: {name}")
                if not (model.geom_contype[gid] or model.geom_conaffinity[gid]):
                    raise ValueError(f"{eid}: non-colliding geom: {name}")
                ids.add(gid)
            entity_geoms[eid] = ids
        for eid, entity in world.entities.items():
            if entity.initial_support is not None:
                own, support = entity_geoms[eid], entity_geoms[entity.initial_support]
                if not any(((c.geom1 in own and c.geom2 in support) or
                            (c.geom2 in own and c.geom1 in support)) and c.dist <= 0
                           for c in data.contact):
                    raise ValueError(f"{eid}: declared initial support has no native contact.")
        report = {
            "valid": True, "scope": "world-native-initialization",
            "execution_verified": False, "world_sha256": world.sha256,
            "world_id": world.world_id, "machines": machine_records,
            "entities": list(world.entities), "actuators": int(model.nu),
            "initial_time_s": float(data.time),
        }
        if retain:
            return world, adapter, report
        return report
    except BaseException:
        adapter.close()
        raise
    finally:
        if not retain:
            adapter.close()


def validate_physics_world(path: str | Path) -> dict:
    """Validate in scratch native state without stepping or retaining the model."""
    return _compile_physics_world(path)

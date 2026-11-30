"""Build a portable MuJoCo position-servo configuration from local CAD assets."""

from __future__ import annotations

import hashlib
import json
import math
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from pathlib import Path

import numpy as np
from opencad.assembly import deserialize_assembly_tree
from scipy.spatial.transform import Rotation
from scipy.spatial import ConvexHull

from .models import AxisDefinition, MachineDefinition
from .mujoco_joints import (
    MujocoAxisBinding,
    MujocoJointAdapter,
    MujocoJointConfiguration,
    PhysicalLimits,
)
from .package import PackageArtifact


from .cad_contract import CadMachineBuild, PositionDrive, inspect_cad_inputs
from .diagnostics import ExecutionContractError, ExecutionFinding


def _numbers(values: Iterable[float]) -> str:
    """Serialize a vector without rounding the source frame."""
    return " ".join(str(float(value)) for value in values)


def _build(spec: CadMachineBuild, source: Path, stage: Path) -> None:
    """Generate assets in isolation and compile them through the runtime loader."""
    import cadquery as cq

    findings = inspect_cad_inputs(spec, source)
    if findings:
        raise ExecutionContractError(findings[0])
    identity = spec.mechanical
    assembly = deserialize_assembly_tree(json.dumps(identity.assembly_snapshot))
    joints = {joint["id"]: joint for joint in identity.kinematic_joints}

    xml = ET.Element("mujoco", model=spec.name)
    ET.SubElement(xml, "compiler", angle="radian")
    option = ET.SubElement(xml, "option", integrator="implicitfast", timestep=str(spec.timestep_s))
    ET.SubElement(option, "flag", filterparent="disable")
    assets = ET.SubElement(xml, "asset")
    meshes: dict[Path, str] = {}
    occurrence_mesh = {}
    source_solids = {}
    for ref, filename in spec.step_files.items():
        path = (source / filename).resolve()
        if not path.is_relative_to(source) or path.suffix.lower() not in {
            ".step",
            ".stp",
        }:
            raise ValueError(f"Expected a project-local STEP file for {ref!r}")
        if path not in meshes:
            solids = cq.importers.importStep(str(path)).solids().vals()
            if len(solids) != 1 or not solids[0].isValid():
                raise ValueError(f"Expected one valid solid in {filename!r}")
            vertices, _ = solids[0].tessellate(0.01)
            hull_volume = ConvexHull(np.array([v.toTuple() for v in vertices])).volume
            solid_volume = solids[0].Volume()
            if hull_volume > solid_volume * 1.001 + 1e-6:
                raise ExecutionContractError(ExecutionFinding(code="unsupported_concave_collision", location=f"step_files.{ref}", message="Convex collision volume exceeds source CAD volume.", classification="unsupported", owner="cad.collision", component_refs=[ref], remediation="Supply explicitly convex occurrences or use a verified concave-collision backend.", method="native-initialization", evidence={"convex_volume_mm3": float(hull_volume), "cad_volume_mm3": float(solid_volume)}))
            source_solids[path] = solids[0]
            name = f"mesh-{len(meshes)}"
            meshes[path] = name
            cq.exporters.export(solids[0], str(stage / f"{name}.stl"))
            ET.SubElement(
                assets, "mesh", name=name, file=f"{name}.stl", scale=".001 .001 .001"
            )
        occurrence_mesh[ref] = meshes[path]

    bodies = {}
    parents = {}
    world = ET.SubElement(xml, "worldbody")

    def add_body(key: str, parent: ET.Element, parent_id: str | None) -> None:
        """Emit parent-local mounting frames, including intermediate fixed bodies."""
        component = assembly.components[key]
        frame = component.transform
        x, y, z, w = frame.rotation_quaternion_xyzw
        if not math.isclose(math.hypot(x, y, z, w), 1.0, abs_tol=1e-6):
            raise ValueError(f"Invalid rotation quaternion for component {key!r}")
        body = ET.SubElement(
            parent,
            "body",
            name=key,
            pos=_numbers(np.array(frame.translation_mm) * 0.001),
            quat=_numbers((w, x, y, z)),
        )
        bodies[key] = body
        parents[key] = parent_id
        if key in spec.free_bodies:
            ET.SubElement(body, "freejoint", name=f"free:{key}")
        for ref in component.geometry_refs:
            ET.SubElement(
                body, "geom", type="mesh", name=ref, mesh=occurrence_mesh[ref],
                density=str(spec.density_kg_m3.get(ref, 1000.0)),
                solref=f"{spec.contact_time_constant_s} 1",
            )
        for child in component.child_ids:
            add_body(child, body, key)

    for root in assembly.root_ids:
        add_body(root, world, None)

    actuators = ET.SubElement(xml, "actuator")
    axes = []
    bindings = {}
    axis_by_joint = {joint: axis for axis, joint in identity.axis_joints.items()}
    driven_children = set()
    for jid, joint in joints.items():
        parent, child = identity.joint_components[jid]
        if parents[child] != parent or child in driven_children:
            raise ValueError(
                "Joint topology must match unique parent/child component edges."
            )
        driven_children.add(child)
        if joint["type"] == "fixed":
            continue
        aid = axis_by_joint[jid]
        drive = spec.drives[aid]
        hinge = joint["type"] == "revolute"
        lo, hi = joint["lower_limit"], joint["upper_limit"]
        native_range = _numbers((lo, hi) if hinge else (lo * 0.001, hi * 0.001))
        frame = assembly.components[child].transform
        inverse = Rotation.from_quat(frame.rotation_quaternion_xyzw).inv()
        # OpenCAD defines the pivot and axis in the parent frame; MJCF uses the child frame.
        pivot = (
            inverse.apply(np.subtract(joint["origin_mm"], frame.translation_mm)) * 0.001
        )
        direction = inverse.apply(joint["axis"])
        ET.SubElement(
            bodies[child],
            "joint",
            name=jid,
            type="hinge" if hinge else "slide",
            axis=_numbers(direction),
            pos=_numbers(pivot),
            range=native_range,
        )
        ET.SubElement(
            actuators,
            "position",
            name=aid,
            joint=jid,
            kp=str(drive.kp),
            kv=str(drive.kv),
            ctrlrange=native_range,
            forcerange=_numbers((-drive.effort_limit, drive.effort_limit)),
        )
        axes.append(
            AxisDefinition(
                axis_id=aid,
                label=aid,
                unit="degree" if hinge else "mm",
                minimum=math.degrees(lo) if hinge else lo,
                maximum=math.degrees(hi) if hinge else hi,
                neutral=drive.neutral,
                max_rate=drive.max_rate,
                component_ref=child,
            )
        )
        bindings[aid] = MujocoAxisBinding(joint=jid, actuator=aid, control="position")

    ET.indent(xml)
    ET.ElementTree(xml).write(stage / "scene.xml", encoding="utf-8")
    artifacts = [
        PackageArtifact(
            path=file.name,
            role="mujoco-scene" if file.suffix == ".xml" else "mesh",
            sha256=hashlib.sha256(file.read_bytes()).hexdigest(),
        )
        for file in sorted(stage.iterdir())
    ]
    definition = MachineDefinition(
        machine_id=spec.machine_id, name=spec.name, axes=axes
    )
    config = MujocoJointConfiguration(
        model="scene.xml", definition=definition, artifacts=artifacts, bindings=bindings,
        physical_limits=PhysicalLimits(),
    )
    adapter = MujocoJointAdapter(config, stage)
    # Exact CAD intersections also catch coincident convex meshes and welded
    # bodies that the native broadphase can omit. Evaluate the initialized pose.
    placed = []
    for ref, filename in spec.step_files.items():
        geom = adapter.model.geom(ref).id
        body = int(adapter.model.geom_bodyid[geom])
        solid = source_solids[(source / filename).resolve()]
        rotation = Rotation.from_matrix(adapter.data.xmat[body].reshape(3, 3)).as_rotvec()
        angle = float(np.linalg.norm(rotation))
        if angle > 1e-12:
            solid = solid.rotate((0, 0, 0), tuple(rotation / angle), math.degrees(angle))
        solid = solid.translate(tuple(adapter.data.xpos[body] * 1000))
        for other_ref, other in placed:
            volume = solid.intersect(other).Volume()
            if volume > 1e-6:
                adapter.close()
                raise ExecutionContractError(ExecutionFinding(code="initial_cad_interference", location="mechanical.assembly_snapshot", message="CAD solids intersect at the declared neutral pose.", classification="infeasible", owner="cad.geometry", component_refs=[other_ref, ref], remediation="Revise the implicated geometry or neutral placement and rerun; do not disable collisions.", method="native-initialization", evidence={"intersection_mm3": float(volume), "scope": "declared neutral pose only"}))
        placed.append((ref, solid))
    adapter.close()
    (stage / "machine.json").write_text(
        config.model_dump_json(indent=2), encoding="utf-8"
    )


def build_cad_mujoco(spec: CadMachineBuild, source: Path, output: Path) -> Path:
    """Publish a verified bundle into a new directory, leaving prior builds intact."""
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "package"
        stage.mkdir()
        _build(spec, source.resolve(), stage)
        stage.rename(output)
    return output / "machine.json"

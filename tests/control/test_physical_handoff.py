"""Regressions for CAD physical readiness and authoritative execution guards."""
from __future__ import annotations

import json
from pathlib import Path

import cadquery as cq
import pytest
from opencad.assembly import AssemblyComponent, AssemblyTree, serialize_assembly_tree
from opencad.kernel.core.models import RigidTransform

from forma_core.control.cad_mujoco import CadMachineBuild, build_cad_mujoco
from forma_core.control.mujoco_joints import MujocoJointAdapter, load_mujoco_configuration
from forma_core.control.package import import_opencad_identity
from forma_core.control.package import MachinePackage
from forma_core.control import MachineRuntime


def request(root: Path) -> CadMachineBuild:
    """Create a vertical carriage and a separate loose-object candidate."""
    cq.exporters.export(cq.Workplane("XY").box(100, 100, 10), str(root / "base.step"))
    cq.exporters.export(cq.Workplane("XY").box(20, 20, 10), str(root / "block.step"))
    tree = AssemblyTree(id="fixture", name="Fixture", root_ids=["base", "payload"], components={
        "base": AssemblyComponent(id="base", name="Base", geometry_refs=["base"], child_ids=["slide"]),
        "slide": AssemblyComponent(id="slide", name="Slide", geometry_refs=["slide"], transform=RigidTransform(translation_mm=(0, 0, 80))),
        "payload": AssemblyComponent(id="payload", name="Payload", geometry_refs=["payload"], transform=RigidTransform(translation_mm=(200, 0, 100))),
    })
    mechanical = import_opencad_identity(json.loads(serialize_assembly_tree(tree)), [dict(id="travel", type="prismatic", unit="mm", axis=[0, 0, 1], origin_mm=[0, 0, 80], lower_limit=-100, upper_limit=20, parent_shape_id="base", child_shape_id="slide")], {"travel": "travel"})
    return CadMachineBuild(machine_id="fixture", name="Fixture", mechanical=mechanical, step_files={"base": "base.step", "slide": "block.step", "payload": "block.step"}, drives={"travel": dict(kp=100000, kv=100, effort_limit=100, max_rate=100)})


def test_concavity_and_weak_drive_fail_before_publish(tmp_path: Path) -> None:
    """Unsupported geometry and insufficient neutral support cannot publish."""
    spec = request(tmp_path)
    spec.drives["travel"].effort_limit = 0.001
    with pytest.raises(ValueError, match="neutral_gravity_effort"):
        build_cad_mujoco(spec, tmp_path, tmp_path / "weak")
    assert not (tmp_path / "weak").exists()
    spec.drives["travel"].effort_limit = 100
    cq.exporters.export(cq.Workplane("XY").circle(30).circle(20).extrude(10), str(tmp_path / "base.step"))
    with pytest.raises(ValueError, match="unsupported_concave_collision"):
        build_cad_mujoco(spec, tmp_path, tmp_path / "concave")
    assert not (tmp_path / "concave").exists()


def test_initial_overlap_rejected(tmp_path: Path) -> None:
    """Initial rigid-body interference is rejected during verified compilation."""
    spec = request(tmp_path)
    spec.drives["travel"].neutral = -80
    with pytest.raises((RuntimeError, ValueError), match="physical_penetration|initial_cad_interference"):
        build_cad_mujoco(spec, tmp_path, tmp_path / "overlap")
    assert not (tmp_path / "overlap").exists()


def test_free_payload_and_density_are_native(tmp_path: Path) -> None:
    """An explicitly free payload falls under gravity without direct pose writes."""
    spec = request(tmp_path)
    spec.free_bodies = ["payload"]
    spec.density_kg_m3 = {"payload": 2000}
    output = tmp_path / "built"
    build_cad_mujoco(spec, tmp_path, output)
    now = 0.0
    adapter = MujocoJointAdapter(load_mujoco_configuration(output / "machine.json"), output, clock=lambda: now)
    assert float(adapter.model.body("payload").mass[0]) == pytest.approx(0.008)
    assert int(adapter.model.body_weldid[adapter.model.body("payload").id]) != 0
    adapter.apply({"travel": 0}, True)
    now = 0.02
    adapter.read()
    assert adapter.data.body("payload").xpos[2] < 0.1
    assert "body:payload:x_mm" in adapter.describe().observations
    assert "geom:slide:normal_force_n" in adapter.describe().observations


def test_collision_fault_latches_during_motion(tmp_path: Path) -> None:
    """Strong drive cannot receive fresh valid feedback after penetrating a bed."""
    spec = request(tmp_path)
    spec.drives["travel"].effort_limit = 1000
    spec.drives["travel"].kp = 1000000
    output = tmp_path / "built"
    build_cad_mujoco(spec, tmp_path, output)
    now = 0.0
    adapter = MujocoJointAdapter(load_mujoco_configuration(output / "machine.json"), output, clock=lambda: now)
    adapter.apply({"travel": -80}, True)
    with pytest.raises(RuntimeError, match="physical_"):
        for _ in range(200):
            now += 0.02
            adapter.read()
    assert not adapter.enabled
    assert not adapter.data.ctrl.any()
    with pytest.raises(RuntimeError, match="physical_"):
        adapter.apply({"travel": 0}, True)


def test_invalid_mobility_and_density_rejected(tmp_path: Path) -> None:
    """Reject unknown/non-root free bodies and nonpositive density declarations."""
    spec = request(tmp_path)
    spec.free_bodies = ["slide"]
    with pytest.raises(ValueError, match="unique assembly roots"):
        build_cad_mujoco(spec, tmp_path, tmp_path / "bad-root")
    spec.free_bodies = []
    spec.density_kg_m3 = {"payload": -1}
    with pytest.raises(ValueError, match="positive densities"):
        build_cad_mujoco(spec, tmp_path, tmp_path / "bad-density")


def test_declared_resolution_and_contact_are_preserved(tmp_path: Path) -> None:
    """Numerical contact declarations cannot be silently clamped by the solver."""
    spec = request(tmp_path)
    spec.timestep_s = 0.00025
    spec.contact_time_constant_s = 0.002
    output = tmp_path / "resolved"
    build_cad_mujoco(spec, tmp_path, output)
    adapter = MujocoJointAdapter(load_mujoco_configuration(output / "machine.json"), output)
    assert adapter.model.opt.timestep == pytest.approx(0.00025)
    assert (adapter.model.geom_solref[:, 0] == 0.002).all()
    assert adapter.config.physical_limits.penetration_mm == 0.2
    spec.contact_time_constant_s = 0.0001
    with pytest.raises(ValueError, match="at least twice"):
        build_cad_mujoco(spec, tmp_path, tmp_path / "clamped")
    assert not (tmp_path / "clamped").exists()


@pytest.mark.parametrize("name", ["gantry", "packager", "conveyor"])
def test_declared_task_completes_with_guards(name: str, tmp_path: Path) -> None:
    """Execute unrelated declared tasks through the existing lease/action host."""
    source = Path(__file__).parents[1] / "fixtures" / "cad_runtime" / name
    spec = CadMachineBuild.model_validate_json((source / "request.json").read_text())
    fixture = json.loads((source / "fixture.json").read_text())
    output = tmp_path / "bundle"
    build_cad_mujoco(spec, source, output)
    now = 0.0
    adapter = MujocoJointAdapter(load_mujoco_configuration(output / "machine.json"), output, clock=lambda: now)
    actions = [dict(action_id=f"stage-{index}", label="Stage", handler="move", axes=list(target), targets=target,
                    rates={key: min(80, spec.drives[key].max_rate) for key in target},
                    completion=dict(source="simulated", tolerance=0.2, dwell_s=0.2, timeout_s=8,
                                    conditions=fixture.get("completion_conditions", [])))
               for index, target in enumerate(fixture["targets"])]
    package = MachinePackage.model_validate(dict(definition=adapter.definition().model_dump(mode="json"),
        model_source="opencad", mechanical=spec.mechanical.model_dump(mode="json"),
        adapter=adapter.describe().model_dump(mode="json"), actions=actions))
    runtime = MachineRuntime(adapter.definition(), adapter, package=package, clock=lambda: now)
    owner = runtime.claim("regression", kind="agent")
    sequence = 0

    def send(operation: str, **values: object) -> dict:
        """Use the public runtime protocol, preserving lease and feedback gating."""
        nonlocal sequence
        sequence += 1
        return runtime.command(dict(protocol_version=2, op=operation, seq=sequence,
            session_id=owner["session_id"], lease_id=runtime.lease(owner["session_id"])["lease_id"], **values))

    send("arm")
    for action in actions:
        receipt = send("action", action_id=action["action_id"], parameters={})
        for _ in range(410):
            now += 0.02
            send("heartbeat")
            runtime.tick()
            record = runtime.action_execution.snapshot(receipt["run_id"])
            if record["status"] != "running":
                break
        assert record["status"] == "completed", record
    assert runtime.state != "FAULT"
    assert adapter.config.physical_limits.penetration_mm == 0.2
    adapter.close()

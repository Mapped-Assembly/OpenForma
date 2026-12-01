"""Regression fixtures for declarative world validation, without simulation steps."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from forma_core.control.physics_world import PhysicsWorld, validate_physics_world
from forma_core.control.mujoco_joints import MujocoJointAdapter, MujocoJointConfiguration
from forma_core.control.package import MachinePackage


def artifact(root: Path, name: str, role: str) -> dict:
    """Pin a fixture artifact."""
    return dict(path=name, role=role, sha256=hashlib.sha256((root/name).read_bytes()).hexdigest())


def write_json(root: Path, name: str, value: dict) -> None:
    """Write a deterministic fixture declaration."""
    (root/name).write_text(json.dumps(value), encoding="utf-8")


def pose(x: float, y: float = 0, z: float = 0) -> dict:
    """Produce a world-frame identity orientation."""
    return dict(frame_id="world", position_mm=[x,y,z], quaternion_wxyz=[1,0,0,0])


@unittest.skipUnless(importlib.util.find_spec("mujoco"), "Requires robot-sim extra")
class PhysicsWorldTests(unittest.TestCase):
    """Exercise identical machine packages across distinct native layouts."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.root.joinpath("local.xml").write_text(
            '<mujoco><worldbody><body name="base"><body name="slider">'
            '<joint name="slide" type="slide" axis="1 0 0" range="-.1 .1"/>'
            '<geom name="tool" type="sphere" size=".02" mass=".1"/>'
            '</body></body></worldbody><actuator><position name="drive" joint="slide" kp="20"/>'
            '</actuator></mujoco>', encoding="utf-8")
        definition = dict(machine_id="slide-machine", name="Slider", axes=[
            dict(axis_id="travel", label="Travel", unit="mm", minimum=-90,
                 maximum=90, neutral=0, max_rate=50)])
        config = MujocoJointConfiguration.model_validate(dict(
            definition=definition, model="local.xml",
            artifacts=[artifact(self.root,"local.xml","mjcf")],
            bindings={"travel": dict(joint="slide", actuator="drive", control="position")}))
        write_json(self.root,"joints.json",config.model_dump(mode="json"))
        adapter = MujocoJointAdapter(config,self.root)
        try:
            package = MachinePackage.model_validate(dict(
                definition=definition, model_source="external", adapter=adapter.describe().model_dump(mode="json"),
                actions=[dict(action_id="position", label="Position", handler="move",
                    parameters={"target":dict(unit="mm",minimum=-90,maximum=90)},
                    parameter_axes={"target":"travel"}, axes=["travel"], rates={"travel":50},
                    completion=dict(source="simulated"))],
                artifacts=[artifact(self.root,"joints.json","mujoco-joints")]))
        finally:
            adapter.close()
        write_json(self.root,"package.json",package.model_dump(mode="json"))

    def declaration(self, spacing: float = 1.0) -> dict:
        """Create two instances of the same package with distinct native names."""
        bodies, actuators, machines = [], [], {}
        for name,x in (("left",-spacing),("right",spacing)):
            bodies.append(f'<body name="{name}-base" pos="{x} 0 .2"><body name="{name}-slider">'
                f'<joint name="{name}-slide" type="slide" axis="1 0 0" range="-.1 .1"/>'
                f'<geom name="{name}-tool" type="sphere" size=".02" mass=".1"/></body></body>')
            actuators.append(f'<position name="{name}-drive" joint="{name}-slide" kp="20"/>')
            machines[name] = dict(package="package.json", configuration="joints.json",
                root_body=name+"-base", pose=pose(x*1000,z=200),
                axes={"travel":dict(joint=name+"-slide",actuator=name+"-drive")},
                bodies={"base":name+"-base","slider":name+"-slider"},
                geoms={"tool":name+"-tool"})
        self.root.joinpath("world.xml").write_text(
            '<mujoco><worldbody>'+"".join(bodies)+
            '<body name="floor" pos="0 0 -.05"><geom name="floor-geom" type="box" size=".5 .5 .05"/></body>'
            '<body name="payload" pos="0 0 .05"><freejoint/><geom name="payload-geom" type="sphere" size=".05" mass=".2"/></body>'
            '</worldbody><actuator>'+"".join(actuators)+'</actuator></mujoco>', encoding="utf-8")
        return dict(world_id="test-world", model="world.xml", physical_limits={},
            artifacts=[artifact(self.root,name,role) for name,role in (
                ("world.xml","mjcf"),("local.xml","mjcf"),("joints.json","mujoco-joints"),
                ("package.json","machine-package"))],
            machines=machines, entities={
                "floor":dict(body="floor",pose=pose(0,z=-50),mobility="fixed",collision_geoms=["floor-geom"]),
                "payload":dict(body="payload",pose=pose(0,z=50),mobility="free",
                    collision_geoms=["payload-geom"],mass_kg=.2)})

    def validate(self, raw: dict) -> dict:
        """Validate a saved declaration using the public API."""
        write_json(self.root,"world.json",raw)
        return validate_physics_world(self.root/"world.json")

    def test_reuse_two_layouts(self) -> None:
        """Both layouts use identical package identity and no physics steps."""
        a=self.validate(self.declaration(1))
        b=self.validate(self.declaration(2))
        self.assertEqual(a["machines"]["left"]["package_sha256"],b["machines"]["right"]["package_sha256"])
        self.assertNotEqual(a["world_sha256"],b["world_sha256"])
        self.assertEqual(a["actuators"],2)
        self.assertEqual(a["initial_time_s"],0)
        self.assertFalse(a["execution_verified"])

    def test_schema_rejections(self) -> None:
        """Reject identity collisions, unsupported frames and broken references."""
        raw=self.declaration()
        mutations=[
            lambda r:r["machines"]["right"]["axes"]["travel"].update(actuator="left-drive"),
            lambda r:r["machines"]["left"]["pose"].update(frame_id="camera"),
            lambda r:r["machines"]["left"].update(package="missing.json"),
            lambda r:r["entities"]["payload"].update(initial_support="missing"),
            lambda r:r["entities"]["payload"]["pose"].update(quaternion_wxyz=[2,0,0,0]),
            lambda r:r["entities"].update(left=copy.deepcopy(r["entities"]["floor"])),
        ]
        for mutate in mutations:
            bad=copy.deepcopy(raw); mutate(bad)
            with self.assertRaises(ValueError):
                PhysicsWorld.model_validate(bad)

    def test_native_rejections(self) -> None:
        """Reject mismatched native names, poses, mass and missing axes."""
        raw=self.declaration()
        mutations=[
            lambda r:r["machines"]["left"]["axes"]["travel"].update(joint="missing"),
            lambda r:r["machines"]["left"]["pose"].update(position_mm=[0,0,0]),
            lambda r:r["machines"]["left"]["geoms"].update(tool="right-tool"),
            lambda r:r["machines"]["left"].update(bodies={}),
            lambda r:r["entities"]["payload"].update(mass_kg=.3),
            lambda r:r["entities"]["payload"].update(collision_geoms=["floor-geom"]),
            lambda r:r["machines"]["left"].update(axes={"other":r["machines"]["left"]["axes"]["travel"]}),
        ]
        for mutate in mutations:
            bad=copy.deepcopy(raw); mutate(bad)
            with self.assertRaises((ValueError,KeyError)):
                self.validate(bad)

    def test_hash_and_penetration(self) -> None:
        """Reject tampering and unsafe initial interpenetration."""
        raw=self.declaration()
        file=self.root/"world.xml"
        file.write_text(file.read_text()+" ",encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"hash mismatch"):
            self.validate(raw)
        raw=self.declaration()
        file.write_text(file.read_text().replace('name="payload" pos="0 0 .05"',
            'name="payload" pos="0 0 .025"'),encoding="utf-8")
        raw["artifacts"][0]=artifact(self.root,"world.xml","mjcf")
        raw["entities"]["payload"]["pose"]=pose(0,z=25)
        with self.assertRaises(ValueError):
            self.validate(raw)

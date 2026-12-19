"""Author the existing generic Cartesian fixture as a portable pinned bundle."""
from __future__ import annotations
import argparse
from pathlib import Path
import hashlib
import json
from forma_core.control.mujoco_joints import MujocoJointAdapter, MujocoJointConfiguration
from forma_core.control.package import MachinePackage


def artifact(root: Path, name: str, role: str) -> dict:
    """Pin an artifact."""
    return dict(path=name, role=role, sha256=hashlib.sha256((root/name).read_bytes()).hexdigest())


def pose(x: float, y: float = 0, z: float = 0) -> dict:
    """Declare an identity world rotation."""
    return dict(frame_id="world",position_mm=[x,y,z],quaternion_wxyz=[1,0,0,0])


def write_json(root: Path, name: str, value: dict) -> None:
    """Write a declarative artifact."""
    (root/name).write_text(json.dumps(value,indent=2),encoding="utf-8")


def author(root: Path) -> None:
    """Create the generic machine and baseline world without running physics."""
    root.mkdir(parents=True, exist_ok=False)
    robot = '''
    <body name="base" pos="0 0 .03">
      <body name="carriage">
        <joint name="x" type="slide" axis="1 0 0" range="-.15 .15" damping="20"/>
        <geom name="carriage-geom" type="box" size=".01 .01 .01" pos="0 0 .1" mass="1" contype="0" conaffinity="0"/>
        <body name="lift">
          <joint name="z" type="slide" axis="0 0 1" range="-.01 .15" damping="20"/>
          <geom name="lift-geom" type="box" size=".01 .01 .01" pos="0 0 .07" mass=".5" contype="0" conaffinity="0"/>
          <body name="finger-a" pos="0 -.06 0">
            <joint name="a" type="slide" axis="0 1 0" range="-.002 .045" damping="2"/>
            <geom name="pad-a" type="box" size=".025 .01 .022" mass=".1" friction="2 .01 .001"/>
          </body>
          <body name="finger-b" pos="0 .06 0">
            <joint name="b" type="slide" axis="0 -1 0" range="-.002 .045" damping="2"/>
            <geom name="pad-b" type="box" size=".025 .01 .022" mass=".1" friction="2 .01 .001"/>
          </body>
        </body>
      </body>
    </body>'''
    actuators = '<actuator>' + ''.join(
        f'<position name="{key}-drive" joint="{key}" kp="{gain}" forcerange="-100 100"/>'
        for key, gain in (("x",2000),("z",3000),("a",1000),("b",1000))) + '</actuator>'
    floor = '<body name="floor" pos="0 0 -.025"><geom name="floor-geom" type="box" size=".4 .4 .025"/></body>'
    payload = '<body name="payload" pos="0 0 .025"><freejoint/><geom name="payload-geom" type="box" size=".02 .02 .025" mass=".05" friction="2 .01 .001"/></body>'
    head = '<mujoco><compiler angle="radian"/><option timestep=".001" integrator="implicitfast"/><worldbody>'
    tail = '</worldbody>' + actuators + '</mujoco>'
    (root/"local.xml").write_text(head+robot+tail)
    (root/"world.xml").write_text(head+robot+floor+payload+tail)
    axes = [dict(axis_id=key,label=key,unit="mm",minimum=lo,maximum=hi,neutral=0,max_rate=100)
            for key,lo,hi in (("x",-140,140),("z",-9,140),("a",0,44),("b",0,44))]
    definition = dict(machine_id="cartesian",name="Cartesian gripper",axes=axes)
    config = MujocoJointConfiguration.model_validate(dict(definition=definition, model="local.xml",
        artifacts=[artifact(root,"local.xml","mjcf")],
        bindings={key:dict(joint=key,actuator=key+"-drive",control="position") for key in ("x","z","a","b")}))
    write_json(root,"joints.json",config.model_dump(mode="json"))
    adapter = MujocoJointAdapter(config,root)
    try:
        actions = [
            dict(action_id="position",label="Position carriage",handler="move",
                parameters={k:dict(unit="mm",minimum=lo,maximum=hi) for k,lo,hi in (("x",-140,140),("z",-9,140))},
                parameter_axes={"x":"x","z":"z"},axes=["x","z"],rates={"x":100,"z":100},
                completion=dict(source="simulated",tolerance=8)),
            dict(action_id="gripper",label="Set finger targets",handler="move",
                parameters={"closure":dict(unit="mm",minimum=0,maximum=44),"closure_b":dict(unit="mm",minimum=0,maximum=44)},
                parameter_axes={"closure":"a","closure_b":"b"},axes=["a","b"],rates={"a":100,"b":100},
                completion=dict(source="simulated",positions=False,conditions=[
                    dict(observation="max_penetration_mm",operator="lte",value=2)])),
        ]
        package = MachinePackage.model_validate(dict(definition=definition,model_source="external",
            adapter=adapter.describe().model_dump(mode="json"),actions=actions,
            artifacts=[artifact(root,"joints.json","mujoco-joints")]))
    finally:
        adapter.close()
    write_json(root,"package.json",package.model_dump(mode="json"))
    write_json(root,"world.json",dict(world_id="transfer",model="world.xml",
        physical_limits=dict(penetration_mm=2,check_gravity_at_neutral=True),
        artifacts=[artifact(root,n,r) for n,r in (("local.xml","mjcf"),("world.xml","mjcf"),
            ("joints.json","mujoco-joints"),("package.json","machine-package"))],
        machines={"gripper":dict(package="package.json",configuration="joints.json",root_body="base",
            pose=pose(0,z=30),axes={k:dict(joint=k,actuator=k+"-drive") for k in ("x","z","a","b")},
            bodies={k:k for k in ("base","carriage","lift","finger-a","finger-b")},
            geoms={k:k for k in ("carriage-geom","lift-geom","pad-a","pad-b")})},
        entities={"floor":dict(body="floor",pose=pose(0,z=-25),mobility="fixed",collision_geoms=["floor-geom"]),
                  "payload":dict(body="payload",pose=pose(0,z=25),mobility="free",mass_kg=.05,
                                 collision_geoms=["payload-geom"])}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    author(parser.parse_args().output)

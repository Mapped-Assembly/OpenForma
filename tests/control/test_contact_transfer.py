"""Contact-backed transfer fixture using only declared numerical machine actions."""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

from tests.control.test_physics_world import artifact, pose, write_json


@unittest.skipUnless(importlib.util.find_spec("mujoco"), "Requires robot-sim extra")
class ContactTransferTests(unittest.TestCase):
    """A fixed Cartesian gripper moves a free rigid body using friction."""

    def setUp(self) -> None:
        from forma_core.control.mujoco_joints import MujocoJointAdapter, MujocoJointConfiguration
        from forma_core.control.package import MachinePackage
        from forma_core.control.shared_world import SharedWorld

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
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
        self.now = 0.
        self.world = SharedWorld(root/"world.json",clock=lambda:self.now)
        self.addCleanup(self.world.close)
        self.runtime = self.world.registry.get("gripper")
        self.owner = self.runtime.claim("fixture")
        self.seq = 0
        self.send("arm")

    def send(self, op: str, **kwargs) -> dict:
        """Use runtime lease and action protocol, not direct native state writes."""
        self.seq += 1
        lease = self.runtime.lease(self.owner["session_id"])
        return self.runtime.command(dict(protocol_version=2,session_id=self.owner["session_id"],
            lease_id=lease["lease_id"],seq=self.seq,op=op,**kwargs))

    def settle(self, seconds: float) -> None:
        """Advance the shared clock with heartbeats and native fault checks."""
        for i in range(round(seconds/.01)):
            self.now += .01
            self.world.tick()
            self.assertIsNone(self.world.fault)
            if i%20 == 0:
                self.send("heartbeat")

    def action(self, action_id: str, **parameters) -> None:
        """Dispatch generic parameterized motion and allow physical settling."""
        reply = self.send("action",action_id=action_id,parameters=parameters)
        self.settle(2)
        self.assertEqual(self.runtime.action_execution.snapshot(reply["run_id"])["status"], "completed")

    def test_contact_backed_transfer(self) -> None:
        """Require both finger contacts, lift, lateral transfer and supported release."""
        from forma_core.control.contact_evidence import contact_between
        self.settle(.5)
        self.action("gripper",closure=31,closure_b=31)
        snap=self.world.snapshot()
        for pad in ("pad-a","pad-b"):
            self.assertTrue(contact_between(snap["contacts"],{pad},{"payload-geom"},minimum_force_n=.1))
        self.action("position",x=0,z=80)
        self.assertGreater(self.world.snapshot()["entities"]["payload"]["position_mm"][2],70)
        self.action("position",x=100,z=80)
        snap=self.world.snapshot()
        self.assertGreater(snap["entities"]["payload"]["position_mm"][0],80)
        for pad in ("pad-a","pad-b"):
            self.assertTrue(contact_between(snap["contacts"],{pad},{"payload-geom"},minimum_force_n=.1))
        self.action("position",x=100,z=4)
        self.action("gripper",closure=0,closure_b=0)
        snap=self.world.snapshot()
        item=snap["entities"]["payload"]
        self.assertGreater(item["position_mm"][0],80)
        self.assertAlmostEqual(item["position_mm"][2],25,delta=3)
        self.assertTrue(contact_between(snap["contacts"],{"floor-geom"},{"payload-geom"},minimum_force_n=.1))
        self.assertFalse(contact_between(snap["contacts"],{"pad-a","pad-b"},{"payload-geom"}))

    def test_empty_grasp_does_not_create_custody(self) -> None:
        """Closing/lifting away from the payload does not move it magically."""
        from forma_core.control.contact_evidence import contact_between
        self.action("position",x=100,z=0)
        self.action("gripper",closure=30,closure_b=30)
        self.action("position",x=100,z=80)
        snap=self.world.snapshot()
        self.assertAlmostEqual(snap["entities"]["payload"]["position_mm"][0],0,delta=3)
        self.assertAlmostEqual(snap["entities"]["payload"]["position_mm"][2],25,delta=3)
        self.assertFalse(contact_between(snap["contacts"],{"pad-a","pad-b"},{"payload-geom"}))

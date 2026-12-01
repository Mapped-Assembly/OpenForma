"""Shared world stepping and protocol isolation regressions."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

from tests.control.test_physics_world import PhysicsWorldTests, write_json


@unittest.skipUnless(importlib.util.find_spec("mujoco"), "Requires robot-sim extra")
class SharedWorldTests(unittest.TestCase):
    """Reuse the declaration fixture without duplicating machine definitions."""

    def setUp(self) -> None:
        from forma_core.control.shared_world import SharedWorld
        fixture = PhysicsWorldTests("test_reuse_two_layouts")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.root = fixture.root
        write_json(self.root, "world.json", fixture.declaration())
        self.now = 0.
        self.world = SharedWorld(self.root / "world.json", clock=lambda: self.now)
        self.addCleanup(self.world.close)

    def command(self, runtime, owner: dict, seq: int, op: str, **values) -> dict:
        """Dispatch a protocol-v2 packet through the existing runtime."""
        lease = runtime.lease(owner["session_id"])
        return runtime.command(dict(protocol_version=2, session_id=owner["session_id"],
            lease_id=lease["lease_id"], seq=seq, op=op, **values))

    def test_shared_clock_and_scoped_output(self) -> None:
        """Idle/read/command calls do not step; stop does not disable peers."""
        left, right = self.world.registry.get("left"), self.world.registry.get("right")
        self.assertEqual(left.action_execution.package.sha256, right.action_execution.package.sha256)
        self.assertEqual(left.snapshot()["machine_id"], "left")
        self.assertEqual(right.snapshot()["machine_id"], "right")
        a, b = left.claim("A"), right.claim("B")
        self.command(left, a, 1, "arm")
        self.command(right, b, 1, "arm")
        self.command(left, a, 2, "move", targets={"travel": 50})
        self.command(right, b, 2, "move", targets={"travel": -50})
        self.assertEqual(self.world.data.time, 0.)
        for _ in range(10):
            left.adapter.read()
            right.adapter.read()
            self.world.snapshot()
        self.assertEqual(self.world.data.time, 0.)
        self.now += .02
        self.world.tick()
        self.assertAlmostEqual(self.world.data.time, .02)
        before = right.adapter.gain.copy()
        left.release(a["session_id"])
        self.assertFalse(left.adapter.enabled)
        self.assertTrue(right.adapter.enabled)
        self.assertTrue((self.world.model.actuator_gainprm[right.adapter.actuators] == before).all())
        self.now += .02
        self.world.tick()
        self.assertAlmostEqual(self.world.data.time, .04)

    def test_cross_machine_tokens_rejected(self) -> None:
        """Package reuse does not imply shared authorization."""
        from forma_core.control.runtime import ControlError
        left, right = self.world.registry.get("left"), self.world.registry.get("right")
        owner = left.claim("A")
        right.claim("B")
        with self.assertRaisesRegex(ControlError, "wrong_session"):
            right.command(dict(protocol_version=2, session_id=owner["session_id"],
                lease_id=owner["lease_id"], seq=1, op="arm"))
        self.assertEqual(right.state, "DISARMED")

    def test_idle_physics(self) -> None:
        """The world advances even with all machine outputs disabled."""
        self.now += .02
        self.world.tick()
        self.assertAlmostEqual(self.world.data.time, .02)
        self.assertTrue(all(not a.enabled for a in self.world.members.values()))

    def test_resource_reservation(self) -> None:
        """Conflicting claims cannot overwrite another session's claim."""
        from forma_core.control.runtime import ControlError
        left, right = self.world.registry.get("left"), self.world.registry.get("right")
        a, b = left.claim("A"), right.claim("B")
        self.world.reserve("left", a["session_id"], "payload")
        with self.assertRaisesRegex(ControlError, "resource_reserved"):
            self.world.reserve("right", b["session_id"], "payload")
        left.release(a["session_id"])
        self.assertEqual(self.world.reserve("right", b["session_id"], "payload")["reserved_by"], "right")

    @unittest.skipUnless(importlib.util.find_spec("fastapi") and importlib.util.find_spec("httpx"),
                         "Requires control extra and httpx")
    def test_http_machine_scope(self) -> None:
        """Existing protocol endpoints retain package and instance identities."""
        from fastapi.testclient import TestClient
        from forma_core.control.machine_server import create_app, PREFIX
        app = create_app(self.root / "world.json", self.root / "output")
        with TestClient(app) as client:
            a = client.post(PREFIX + "/left/claim", json={"name":"A"}).json()
            b = client.post(PREFIX + "/right/claim", json={"name":"B"}).json()
            packet = dict(protocol_version=2, session_id=a["session_id"],
                          lease_id=a["lease_id"], seq=1, op="arm")
            self.assertEqual(client.post(PREFIX + "/right/command", json=packet).status_code,409)
            self.assertEqual(client.get(PREFIX + "/left/state").json()["telemetry"]["machine_id"],"left")
            self.assertEqual(client.get(PREFIX + "/right/capabilities").json()["definition"]["machine_id"],"slide-machine")
            self.assertEqual(client.post(PREFIX + "/right/release",json={"session_id":b["session_id"]}).status_code,200)

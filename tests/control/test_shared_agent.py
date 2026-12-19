"""Shared agent tools exercise the same runtime without a model provider."""
from __future__ import annotations

import asyncio
import importlib.util
import unittest

from tests.control.test_shared_world import SharedWorldTests


@unittest.skipUnless(importlib.util.find_spec("mujoco"), "Requires robot-sim extra")
class SharedAgentTests(unittest.IsolatedAsyncioTestCase):
    """Check discovery, ownership and inspection without scripted motion."""

    async def test_tools(self) -> None:
        from forma_core.control.shared_agent import SharedTaskRunner
        from forma_core.control.runtime import ControlError

        fixture = SharedWorldTests("test_idle_physics")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        world = fixture.world
        ready = asyncio.Event()
        hold = asyncio.Event()

        class Agent:
            async def run(self, task: dict, invoke, progress) -> None:
                ready.set()
                await hold.wait()

        runner = SharedTaskRunner(world, Agent(), fixture.root / "agent-tasks")
        self.addAsyncCleanup(runner.close)
        info = runner.start("left", "Move a previously unseen object")
        await asyncio.wait_for(ready.wait(), 1)
        task = runner.tasks[info["task_id"]]
        self.assertEqual(task.record["tool_profile"], "shared-world-v1")
        discovery = await runner.tool(task, "discover_world", {})
        self.assertIn("payload", discovery["entities"])
        self.assertFalse(discovery["planning"]["shared_world_path_dispatch"])
        entity = await runner.tool(task, "inspect_entity", {"entity_id":"payload"})
        self.assertEqual(entity["frame_id"], "world")
        self.assertEqual(entity["world_sha256"], world.spec.sha256)
        action = await runner.tool(task, "inspect_action", {
            "action_id":"position", "parameters":{"target":20}})
        self.assertEqual(action["targets"], {"travel":20})
        self.assertFalse(action["collision_verified"])
        self.assertEqual(world.data.time, 0.)
        for name, args in (
            ("inspect_entity", {"entity_id":"missing"}),
            ("inspect_action", {"action_id":"position", "parameters":{"target":1000}}),
            ("inspect_action", {"action_id":"unknown", "parameters":{}}),
            ("inspect_entity", {"entity_id":"payload","unexpected":True}),
        ):
            with self.assertRaises(ControlError):
                await runner.tool(task, name, args)
        await runner.tool(task, "reserve_entity", {"entity_id":"payload"})
        self.assertIn("payload", world.reservations)
        runner.cancel("left")
        self.assertNotIn("payload", world.reservations)
        with self.assertRaises(ControlError):
            await runner.tool(task, "discover_world", {})

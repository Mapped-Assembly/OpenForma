"""Independent goal predicates and rejection of agent-only completion."""
from __future__ import annotations

import asyncio
import importlib.util
import unittest

from tests.control.test_shared_world import SharedWorldTests


@unittest.skipUnless(importlib.util.find_spec("mujoco"), "Requires robot-sim extra")
class GoalTests(unittest.IsolatedAsyncioTestCase):
    """Use native world observations and the existing task runner."""

    async def test_predicates_and_missing_contract(self) -> None:
        from forma_core.control.goal_verification import GoalContract, evaluate_goal, validate_goal
        from forma_core.control.shared_agent import SharedTaskRunner
        from forma_core.control.runtime import ControlError

        fixture = SharedWorldTests("test_idle_physics")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        world = fixture.world
        initial = world.snapshot()
        contract = GoalContract(world_sha256=world.spec.sha256, predicates=[
            dict(kind="position", entity_id="payload", target_mm=[0,0,50], tolerance_mm=5)])
        validate_goal(contract, world, "left")
        self.assertFalse(evaluate_goal(contract, world, initial, initial)["satisfied"])
        fixture.now += .02
        world.tick()
        current = world.snapshot()
        self.assertTrue(evaluate_goal(contract, world, current, initial)["satisfied"])
        wrong = contract.model_copy(update={"world_sha256":"0"*64})
        with self.assertRaises(ValueError):
            validate_goal(wrong, world, "left")
        missing = GoalContract(world_sha256=world.spec.sha256, predicates=[
            dict(kind="position",entity_id="missing",target_mm=[0,0,0],tolerance_mm=1)])
        with self.assertRaises(ValueError):
            validate_goal(missing,world,"left")
        current["entities"].pop("payload")
        self.assertFalse(evaluate_goal(contract,world,current,initial)["satisfied"])

        class Agent:
            async def run(self, task, invoke, progress):
                await asyncio.Event().wait()

        runner = SharedTaskRunner(world,Agent(),fixture.root/"goal-tests")
        self.addAsyncCleanup(runner.close)
        info = runner.start("left","unverified objective")
        task = runner.tasks[info["task_id"]]
        with self.assertRaisesRegex(ControlError,"goal_contract_required"):
            await runner.tool(task,"finish_task",dict(outcome="completed",summary="done",evidence_run_ids=[]))
        runner.cancel("left")

    async def test_host_rejects_false_completion(self) -> None:
        from forma_core.control.goal_verification import GoalContract
        from forma_core.control.shared_agent import SharedTaskRunner

        fixture = SharedWorldTests("test_idle_physics")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        world = fixture.world

        class Agent:
            async def run(self, task, invoke, progress):
                await asyncio.Event().wait()

        runner = SharedTaskRunner(world,Agent(),fixture.root/"goal-tests")
        self.addAsyncCleanup(runner.close)
        contract = GoalContract(world_sha256=world.spec.sha256,predicates=[
            dict(kind="displacement",entity_id="payload",minimum_mm=100)])
        info=runner.start("left","move payload",goal_contract=contract)
        task=runner.tasks[info["task_id"]]
        # Fixture receipt isolates the goal gate; it does not claim physical transfer.
        task.record["actions"].append(dict(run_id="fixture",evidence={"status":"completed"}))
        pending=asyncio.create_task(runner.tool(task,"finish_task",dict(
            outcome="completed",summary="false claim",evidence_run_ids=["fixture"])))
        await asyncio.sleep(.01)
        fixture.now += .02
        world.tick()
        result=await asyncio.wait_for(pending,1)
        self.assertEqual(result["status"],"failed")
        self.assertEqual(result["reason"],"host_goal_not_verified")
        self.assertFalse(task.record["goal_verification"]["satisfied"])

    async def test_host_accepts_fresh_sustained_goal(self) -> None:
        from forma_core.control.goal_verification import GoalContract
        from forma_core.control.shared_agent import SharedTaskRunner

        fixture = SharedWorldTests("test_idle_physics")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        world = fixture.world

        class Agent:
            async def run(self, task, invoke, progress):
                await asyncio.Event().wait()

        runner = SharedTaskRunner(world, Agent(), fixture.root / "goal-tests")
        self.addAsyncCleanup(runner.close)
        contract = GoalContract(world_sha256=world.spec.sha256, dwell_s=.02, predicates=[
            dict(kind="position", entity_id="payload", target_mm=[0,0,50], tolerance_mm=5)])
        info = runner.start("left", "Verify payload location", goal_contract=contract)
        task = runner.tasks[info["task_id"]]
        task.record["actions"].append(dict(run_id="fixture", evidence={"status":"completed"}))
        pending = asyncio.create_task(runner.tool(task, "finish_task", dict(
            outcome="completed", summary="Location checked", evidence_run_ids=["fixture"])))
        await asyncio.sleep(.01)
        for _ in range(4):
            fixture.now += .02
            world.tick()
            await asyncio.sleep(.01)
        result = await asyncio.wait_for(pending, 1)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["reason"], "host_goal_verified")
        self.assertGreaterEqual(task.record["goal_verification"]["dwell_s"], .02 - 1e-9)
        self.assertEqual(task.record["goal_verification"]["goal_sha256"], contract.sha256)

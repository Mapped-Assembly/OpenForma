"""Generic shared-world agent tools; all motion remains in MachineTaskRunner."""
from __future__ import annotations

import asyncio
from typing import Any
from .goal_verification import GoalContract, evaluate_goal, validate_goal
from pydantic import Field, FiniteFloat, ValidationError

from .models import ControlModel
from .runtime import ControlError
from .shared_world import SharedWorld
from .tasks import MachineTaskRunner, Task


class EntityQuery(ControlModel):
    """Resolve an exact stable entity ID, never a guessed coordinate."""

    entity_id: str = Field(min_length=1, max_length=128)


class ReservationQuery(EntityQuery):
    """Advisory ownership claim for a declared resource."""

    release: bool = False


class ActionQuery(ControlModel):
    """Inspect a registered action with bounded numerical parameters."""

    action_id: str = Field(min_length=1, max_length=128)
    parameters: dict[str, FiniteFloat]


class SharedTaskRunner(MachineTaskRunner):
    """Extend existing task authority with read-only discovery and resource claims."""

    def __init__(self, world: SharedWorld, agent: Any, directory: Any, **kwargs: Any) -> None:
        self.world = world
        super().__init__(world.registry, agent, directory, **kwargs)

    def start(self, machine_id: str, goal: str, *, goal_contract: GoalContract | None = None, **kwargs: Any) -> dict:
        """Record world identity and advertise only supported worker tools."""
        if goal_contract is not None:
            validate_goal(goal_contract, self.world, machine_id)
        initial = self.world.snapshot()
        result = super().start(machine_id, goal, **kwargs)
        task = self.tasks[result["task_id"]]
        task.record.update(tool_profile="shared-world-v1", world_sha256=self.world.spec.sha256)
        task.record.update(goal_contract=goal_contract.model_dump(mode="json") if goal_contract else None,
                           goal_sha256=goal_contract.sha256 if goal_contract else None,
                           initial_world=initial)
        self._save(task)
        return self.get(result["task_id"], full=False)

    def _finish(self, task: Task, status: str, reason: str, summary: str | None = None) -> None:
        """Release advisory reservations on every terminal path."""
        if status == "completed":
            if not task.record.get("goal_verification", {}).get("satisfied"):
                status, reason = "failed", "host_goal_not_verified"
            else:
                reason = "host_goal_verified"
        super()._finish(task, status, reason, summary)
        self.world.prune_reservations()

    def _entity(self, entity_id: str) -> dict:
        """Return declared geometry identity and actual native pose/velocity."""
        if entity_id not in self.world.spec.entities:
            raise ControlError("unknown_entity")
        spec = self.world.spec.entities[entity_id]
        state = self.world.snapshot()
        return {"entity_id": entity_id, **state["entities"][entity_id],
                "collision_geoms": spec.collision_geoms, "mass_kg": spec.mass_kg,
                "reserved_by": state["reservations"].get(entity_id),
                "world_sha256": state["world_sha256"], "world_sequence": state["sequence"],
                "time_s": state["time_s"], "frame_id": "world",
                "provenance": state["provenance"]}

    async def tool(self, task: Task, name: str, inputs: Any) -> Any:
        """Validate and journal typed tools; do not synthesize motion solutions."""
        machine = self._require_active(task)
        if name == "finish_task" and isinstance(inputs, dict) and inputs.get("outcome") == "completed":
            if not task.record.get("goal_contract"):
                raise ControlError("goal_contract_required")
            ids = inputs.get("evidence_run_ids")
            summary = inputs.get("summary")
            completed = {a["run_id"] for a in task.record["actions"] if a.get("evidence", {}).get("status") == "completed"}
            if not isinstance(summary, str) or not summary.strip() or len(summary) > 4000 or not isinstance(ids, list) or not ids or any(not isinstance(i, str) for i in ids) or not set(ids) <= completed:
                raise ControlError("invalid_task_result")
            if task.action_lock.locked():
                raise ControlError("task_completion_needs_evidence")
            async with task.action_lock:
                contract = GoalContract.model_validate(task.record["goal_contract"])
                task.record.pop("goal_verification", None)
                if contract.sha256 != task.record["goal_sha256"]:
                    raise ControlError("goal_contract_changed")
                # Disarm before verifying: held objects must survive release of control.
                self._command(task, "disarm")
                start = self.world.sequence
                since = None
                last = start
                deadline = asyncio.get_running_loop().time() + contract.dwell_s + 2
                while asyncio.get_running_loop().time() < deadline:
                    self._require_active(task)
                    snap = self.world.snapshot()
                    if snap["sequence"] > last:
                        last = snap["sequence"]
                        receipt = evaluate_goal(contract, self.world, snap, task.record["initial_world"])
                        if receipt["satisfied"]:
                            since = snap["time_s"] if since is None else since
                            if snap["time_s"] - since >= contract.dwell_s - 1e-9:
                                receipt["dwell_s"] = snap["time_s"] - since
                                task.record["goal_verification"] = receipt
                                self._event(task, "goal_verified", "Host verified goal after disarming.", evidence=receipt)
                                break
                        else:
                            since = None
                            task.record["goal_verification"] = receipt
                            self._event(task, "goal_rejected", "Host predicates not satisfied.", evidence=receipt)
                            self._finish(task, "failed", "host_goal_not_verified")
                            return self.get(task.record["task_id"], full=False)
                    await asyncio.sleep(.005)
                else:
                    self._finish(task, "failed", "fresh_goal_evidence_timeout")
                    return self.get(task.record["task_id"], full=False)
            return await super().tool(task, name, inputs)
        if name == "inspect_machine":
            result = await super().tool(task, name, inputs)
            result["goal_contract"] = task.record.get("goal_contract")
            return result
        if name not in {"discover_world", "inspect_entity", "reserve_entity", "inspect_action"}:
            return await super().tool(task, name, inputs)
        if not isinstance(inputs, dict):
            raise ControlError("invalid_task_tool_input")
        try:
            if name == "discover_world":
                if inputs:
                    raise ControlError("invalid_task_tool_input")
                snap = self.world.snapshot()
                member = self.world.members[task.record["machine_id"]]
                result = {
                    "world_sha256": snap["world_sha256"], "world_sequence": snap["sequence"],
                    "time_s": snap["time_s"], "frame_id": "world", "fault": snap["fault"],
                    "provenance": snap["provenance"],
                    "entities": {eid: {**state, "collision_geoms": self.world.spec.entities[eid].collision_geoms,
                                        "reserved_by": snap["reservations"].get(eid)}
                                 for eid, state in snap["entities"].items()},
                    "machines": list(snap["machines"]),
                    "own_native_names": {"bodies": member.instance.bodies, "geoms": member.instance.geoms,
                                         "sites": member.instance.sites},
                    "contacts": snap["contacts"],
                    "planning": {"shared_world_path_dispatch": False,
                                 "reason": "native shared-world path validation not implemented"},
                }
            elif name == "inspect_entity":
                query = EntityQuery.model_validate(inputs)
                result = self._entity(query.entity_id)
            elif name == "reserve_entity":
                query = ReservationQuery.model_validate(inputs)
                result = self.world.reserve(task.record["machine_id"], task.session,
                                            query.entity_id, release=query.release)
            else:
                query = ActionQuery.model_validate(inputs)
                from .models import ActionCommand
                packet = ActionCommand(protocol_version=2, session_id=task.session,
                    lease_id="inspection-only", seq=0, op="action",
                    action_id=query.action_id, parameters=query.parameters)
                action, move = machine.action_execution.prepare(packet, machine.adapter)
                result = {"action_id": action.action_id, "targets": move.targets,
                          "rates": move.rates, "completion": action.completion.model_dump(mode="json"),
                          "world_sequence": self.world.sequence, "world_sha256": self.world.spec.sha256,
                          "dispatchable": True, "collision_verified": False,
                          "execution_verified": False}
        except ValidationError:
            self._event(task, "tool_rejected", name, inputs=inputs, reason="invalid_task_tool_input")
            raise ControlError("invalid_task_tool_input") from None
        except ControlError as error:
            self._event(task, "tool_rejected", name, inputs=inputs, reason=error.reason)
            raise
        self._event(task, "tool_result", name, inputs=inputs, result=result)
        return result

"""Generic shared-world agent tools; all motion remains in MachineTaskRunner."""
from __future__ import annotations

from typing import Any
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

    def start(self, machine_id: str, goal: str, **kwargs: Any) -> dict:
        """Record world identity and advertise only supported worker tools."""
        result = super().start(machine_id, goal, **kwargs)
        task = self.tasks[result["task_id"]]
        task.record.update(tool_profile="shared-world-v1", world_sha256=self.world.spec.sha256)
        self._save(task)
        return self.get(result["task_id"], full=False)

    def _finish(self, task: Task, status: str, reason: str, summary: str | None = None) -> None:
        """Release advisory reservations on every terminal path."""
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

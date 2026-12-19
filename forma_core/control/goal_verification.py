"""Host-owned, declarative predicates over fresh native world observations."""
from __future__ import annotations

import math
from typing import Annotated, Literal, Any

from pydantic import Field, FiniteFloat, model_validator

from .models import ControlModel
from .package import digest
from .contact_evidence import contact_between


class PositionGoal(ControlModel):
    """Entity origin must enter a specified world-frame region."""

    kind: Literal["position"]
    entity_id: str
    target_mm: tuple[FiniteFloat, FiniteFloat, FiniteFloat]
    tolerance_mm: Annotated[FiniteFloat, Field(gt=0)]
    frame_id: Literal["world"] = "world"


class DisplacementGoal(ControlModel):
    """Require actual movement relative to the host-captured initial pose."""

    kind: Literal["displacement"]
    entity_id: str
    minimum_mm: Annotated[FiniteFloat, Field(gt=0)]


class SettledGoal(ControlModel):
    """Require bounded native translational and angular velocity."""

    kind: Literal["settled"]
    entity_id: str
    maximum_linear_mm_s: Annotated[FiniteFloat, Field(ge=0)]
    maximum_angular_rad_s: Annotated[FiniteFloat, Field(ge=0)]


class ContactGoal(ControlModel):
    """Require positive native contact between two declared entities."""

    kind: Literal["contact"]
    entity_id: str
    other_entity_id: str
    minimum_force_n: Annotated[FiniteFloat, Field(gt=0)]


class ReleasedGoal(ControlModel):
    """Require separation from all collision geoms of the selected machine."""

    kind: Literal["released"]
    entity_id: str
    machine_id: str


class AxisGoal(ControlModel):
    """Require native simulated axis arrival, not command arrival."""

    kind: Literal["axis"]
    machine_id: str
    axis_id: str
    target: FiniteFloat
    tolerance: Annotated[FiniteFloat, Field(gt=0)]
    unit: Literal["mm", "degree"]


Predicate = Annotated[PositionGoal | DisplacementGoal | SettledGoal | ContactGoal |
                      ReleasedGoal | AxisGoal, Field(discriminator="kind")]


class GoalContract(ControlModel):
    """An immutable conjunction supplied by the operator before task dispatch."""

    format: Literal["forma.world-goal"] = "forma.world-goal"
    version: Literal[1] = 1
    world_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    predicates: list[Predicate] = Field(min_length=1, max_length=32)
    dwell_s: Annotated[FiniteFloat, Field(ge=0.02, le=10)] = .1

    @property
    def sha256(self) -> str:
        """Fingerprint the goal independently of the agent's reasoning."""
        return digest(self.model_dump(mode="json"))


def validate_goal(contract: GoalContract, world: Any, machine_id: str) -> None:
    """Reject unresolved identities, invalid units, and cross-machine axis claims."""
    if contract.world_sha256 != world.spec.sha256:
        raise ValueError("Goal world hash mismatch.")
    for p in contract.predicates:
        if isinstance(p, AxisGoal):
            if p.machine_id != machine_id:
                raise ValueError("Goal axis must belong to the assigned machine.")
            axis = world.members[machine_id].axes.get(p.axis_id)
            if axis is None or axis.unit != p.unit or not axis.minimum <= p.target <= axis.maximum:
                raise ValueError("Unknown axis, incompatible unit or out-of-range goal.")
            continue
        if p.entity_id not in world.spec.entities:
            raise ValueError("Unknown goal entity.")
        if isinstance(p, ContactGoal):
            if p.other_entity_id == p.entity_id or p.other_entity_id not in world.spec.entities:
                raise ValueError("Unknown or identical contact counterpart.")
        if isinstance(p, ReleasedGoal):
            if p.machine_id != machine_id or not world.members[machine_id].instance.geoms:
                raise ValueError("Release requires assigned machine geom bindings.")
        if isinstance(p, DisplacementGoal) and world.spec.entities[p.entity_id].mobility != "free":
            raise ValueError("Displacement requires a declared free entity.")


def evaluate_goal(contract: GoalContract, world: Any, snapshot: dict,
                  initial: dict) -> dict:
    """Evaluate current native evidence; malformed or missing observations fail closed."""
    results = []
    for p in contract.predicates:
        value: Any = None
        satisfied = False
        try:
            if isinstance(p, AxisGoal):
                axis = snapshot["machines"][p.machine_id]["axes"][p.axis_id]
                value = axis["simulated"]
                satisfied = axis["unit"] == p.unit and math.isfinite(value) and abs(value-p.target) <= p.tolerance
            else:
                entity = snapshot["entities"][p.entity_id]
                if isinstance(p, PositionGoal):
                    value = math.dist(entity["position_mm"], p.target_mm)
                    satisfied = math.isfinite(value) and value <= p.tolerance_mm
                elif isinstance(p, DisplacementGoal):
                    value = math.dist(entity["position_mm"], initial["entities"][p.entity_id]["position_mm"])
                    satisfied = math.isfinite(value) and value >= p.minimum_mm
                elif isinstance(p, SettledGoal):
                    value = {"linear_mm_s": math.hypot(*entity["linear_velocity_mm_s"]),
                             "angular_rad_s": math.hypot(*entity["angular_velocity_rad_s"])}
                    satisfied = (value["linear_mm_s"] <= p.maximum_linear_mm_s
                                 and value["angular_rad_s"] <= p.maximum_angular_rad_s)
                elif isinstance(p, ContactGoal):
                    value = contact_between(snapshot["contacts"], set(world.spec.entities[p.entity_id].collision_geoms),
                                            set(world.spec.entities[p.other_entity_id].collision_geoms),
                                            minimum_force_n=p.minimum_force_n)
                    satisfied = bool(value)
                elif isinstance(p, ReleasedGoal):
                    own = set(world.members[p.machine_id].instance.geoms.values())
                    target = set(world.spec.entities[p.entity_id].collision_geoms)
                    value = [c for c in snapshot["contacts"]
                             if ((c["geom1"] in own and c["geom2"] in target)
                                 or (c["geom2"] in own and c["geom1"] in target))]
                    satisfied = not value
        except (KeyError, TypeError, ValueError, OverflowError):
            satisfied, value = False, None
        results.append({"predicate": p.model_dump(mode="json"), "satisfied": bool(satisfied), "observed": value})
    valid = (snapshot.get("world_sha256") == contract.world_sha256 and
             snapshot.get("provenance") == "simulated-ground-truth" and
             snapshot.get("fault") is None and
             snapshot.get("sequence", -1) > initial.get("sequence", -1))
    return {"goal_sha256": contract.sha256, "world_sha256": snapshot.get("world_sha256"),
            "world_sequence": snapshot.get("sequence"), "time_s": snapshot.get("time_s"),
            "provenance": snapshot.get("provenance"), "predicates": results,
            "satisfied": bool(valid and all(r["satisfied"] for r in results))}

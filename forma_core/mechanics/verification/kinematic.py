"""Expose ideal-workcell relationships as assumptions, never inferred contact forces."""
from __future__ import annotations

from typing import Any
from .models import CausalityEvidence, ForceSource


def audit_workcell(spec: Any, frames: list[dict[str, Any]], configuration_sha256: str) -> CausalityEvidence:
    """Inventory declared axes and observed relationships without scene-specific IDs."""
    sources = {"axis:"+axis.axis_id: ForceSource(source_id="axis:"+axis.axis_id, kind="prescribed",
        basis="Ideal kinematic axis; position feedback contains no actuation-force evidence.") for axis in spec.machine.definition.axes}
    if spec.interactions:
        for entity in spec.interactions.entities:
            if entity.initial_retention:
                key = "retention:"+entity.body_id
                sources[key] = ForceSource(source_id=key, kind="retention", entities=[entity.body_id],
                    basis="Declared initial kinematic retention; no fastening force model.")
    for frame in frames:
        interaction = frame.get("interactions") or {}
        for body, relation in interaction.get("relationships", {}).items():
            kind = relation["kind"]
            kind = "retention" if kind == "retained" else kind
            if kind not in {"grasp", "support", "retention"}:
                continue
            key = f"{kind}:{relation['parent']}:{body}"
            if key not in sources:
                sources[key] = ForceSource(source_id=key, kind=kind, entities=[relation["parent"], body],
                    basis="Kinematic anchor/parent relationship; contact forces, friction and attachment capacity are not evaluated.")
            source = sources[key]
            time = float(frame["time_s"])
            source.first_active_s = time if source.first_active_s is None else source.first_active_s
            source.last_active_s = time
            source.observations += 1
    return CausalityEvidence(configuration_sha256=configuration_sha256, provenance="ideal-kinematics",
        sources=list(sources.values()), inventory_complete=True,
        duration_s=float(frames[-1]["time_s"]) if frames else 0.,
        gaps=["Kinematic backend supplies no forces, physical capacity, impulse or energy ledger."])

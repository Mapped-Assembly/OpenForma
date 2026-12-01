"""Structured execution findings extending the shared domain diagnostic contract."""
from __future__ import annotations

from typing import Literal
from pydantic import Field, JsonValue
from forma_core.domains.base import Finding

Classification = Literal["missing", "invalid", "infeasible", "unsupported", "unavailable", "unverified", "error"]


class ExecutionFinding(Finding):
    """Identify an owning contract, affected native IDs and bounded remediation."""

    classification: Classification
    owner: str
    component_refs: list[str] = Field(default_factory=list)
    blocking: bool = True
    remediation: str
    method: Literal["declaration", "native-initialization", "simulation", "not-run"] = "declaration"
    evidence: dict[str, JsonValue] = Field(default_factory=dict)


class ExecutionContractError(ValueError):
    """Carry a machine-readable finding without parsing human exception strings."""

    def __init__(self, finding: ExecutionFinding) -> None:
        """Preserve ordinary ValueError compatibility for existing callers."""
        self.finding = finding
        super().__init__(f"{finding.code}: {finding.message}")


class PhysicalStateError(RuntimeError):
    """Preserve runtime fault semantics while exposing the implicated physical state."""

    def __init__(self, finding: ExecutionFinding) -> None:
        """Retain the structured witness through initialization and runtime faults."""
        self.finding = finding
        super().__init__(f"{finding.code}: {finding.message}")

"""Versioned declarations; assumptions cannot masquerade as mechanism evidence."""
from __future__ import annotations

from typing import Literal
from pydantic import Field, model_validator
from forma_core.domains.base import DomainModel, Text, fingerprint

Classification = Literal["supported", "assumed", "inconsistent", "unresolved"]
CheckId = Literal["force-source-coverage", "mechanism-and-reaction-path", "attachment-justification",
                  "force-and-torque-capacity", "momentum-balance", "energy-accounting", "state-discontinuity"]
CHECKS: tuple[CheckId, ...] = ("force-source-coverage", "mechanism-and-reaction-path", "attachment-justification",
                             "force-and-torque-capacity", "momentum-balance", "energy-accounting", "state-discontinuity")


class Check(DomainModel):
    """Select a built-in, versioned check; no executable expressions."""
    id: CheckId
    version: Literal[1] = 1


class CausalityPolicy(DomainModel):
    """Choose checks and acknowledge exact source IDs without granting exemptions."""
    format: Literal["forma.physical-verification-policy"] = "forma.physical-verification-policy"
    version: Literal[1] = 1
    policy_id: Text = "physical-causality-v1"
    completion: Literal["audit", "require-supported"] = "audit"
    checks: list[Check] = Field(default_factory=lambda: [Check(id=c) for c in CHECKS], min_length=1)
    assumptions: dict[Text, Text] = Field(default_factory=dict)
    configuration_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def unique_checks(self) -> CausalityPolicy:
        """Reject duplicate rules; a skipped rule cannot count toward full verification."""
        if len({c.id for c in self.checks}) != len(self.checks):
            raise ValueError("Duplicate physical verification check.")
        return self


class ForceSource(DomainModel):
    """A backend-discovered source, with optional sampled scalar effort limits."""
    source_id: Text
    kind: Literal["actuator", "equality", "external", "prescribed", "grasp", "retention", "support", "gravity", "contact", "passive"]
    entities: list[Text] = Field(default_factory=list)
    basis: Text
    first_active_s: float | None = Field(default=None, ge=0)
    last_active_s: float | None = Field(default=None, ge=0)
    observations: int = Field(default=0, ge=0)
    effort_range: tuple[float, float] | None = None
    observed_effort_range: tuple[float, float] | None = None
    effort_unit: Literal["actuator-native"] | None = None

    @model_validator(mode="after")
    def ordered_ranges(self) -> ForceSource:
        """Keep force bounds and sampled intervals finite and ordered."""
        for bounds in (self.effort_range, self.observed_effort_range):
            if bounds and bounds[0] > bounds[1]:
                raise ValueError("Effort interval must be ordered.")
        if self.last_active_s is not None and (self.first_active_s is None or self.last_active_s < self.first_active_s):
            raise ValueError("Invalid source activity interval.")
        return self


class StateChange(DomainModel):
    """A mutation detected between controlled integration steps."""
    time_s: float = Field(ge=0)
    field: Text
    reason: Text


class CausalityEvidence(DomainModel):
    """Backend observations and explicit coverage gaps, independent of scene names."""
    configuration_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    provenance: Literal["simulated-live", "recorded-model-audit", "ideal-kinematics"]
    sources: list[ForceSource]
    inventory_complete: bool
    state_changes: list[StateChange] = Field(default_factory=list)
    state_monitor_complete: bool = False
    physics_steps: int = Field(default=0, ge=0)
    duration_s: float = Field(default=0, ge=0)
    gaps: list[Text] = Field(default_factory=list)
    input_hashes: dict[Text, Text] = Field(default_factory=dict)

    @model_validator(mode="after")
    def unique_sources(self) -> CausalityEvidence:
        """A source identity must have one consistent observation record."""
        if len({s.source_id for s in self.sources}) != len(self.sources):
            raise ValueError("Duplicate source identity.")
        return self


class CausalityFinding(DomainModel):
    """A reproducible per-check finding, with source and time when available."""
    check_id: CheckId
    classification: Classification
    reason: Text
    source_id: Text | None = None
    entities: list[Text] = Field(default_factory=list)
    time_s: float | None = Field(default=None, ge=0)


class CausalityReport(DomainModel):
    """Keep successful choreography separate from physical justification."""
    format: Literal["forma.physical-verification-report"] = "forma.physical-verification-report"
    version: Literal[1] = 1
    policy_id: Text
    policy_sha256: str
    evidence_sha256: str
    configuration_sha256: str
    classification: Classification
    physically_verified: bool
    findings: list[CausalityFinding]
    counts: dict[str, int]
    scope: str = "Model causality audit; no experimental or hardware certification."


def evidence_digest(evidence: CausalityEvidence) -> str:
    """Bind findings to the exact serialized observations and coverage claims."""
    return fingerprint(evidence)

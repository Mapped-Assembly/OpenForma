"""Evaluate generic rules without trusting author-provided success flags."""
from __future__ import annotations

from forma_core.domains.base import fingerprint
from .models import (CHECKS, CausalityEvidence, CausalityFinding, CausalityPolicy,
                     CausalityReport, CheckId, Classification, ForceSource, evidence_digest)

ABSTRACT = {"actuator", "equality", "external", "prescribed", "grasp", "retention", "support"}


def evaluate(policy: CausalityPolicy, evidence: CausalityEvidence) -> CausalityReport:
    """Classify coverage and contradictions; unimplemented physical proofs stay unresolved.

    V1 intentionally cannot certify mechanism strength, momentum or energy balance.
    A declared idealization changes missing provenance to assumed, never supported.
    """
    findings: list[CausalityFinding] = []
    selected = {c.id for c in policy.checks}

    def add(check: CheckId, status: Classification, reason: str,
            source: ForceSource | None = None, time_s: float | None = None) -> None:
        """Append a check result only when selected by this policy."""
        if check in selected:
            findings.append(CausalityFinding(check_id=check, classification=status, reason=reason,
                source_id=source.source_id if source else None, entities=source.entities if source else [],
                time_s=time_s if time_s is not None else source.first_active_s if source else None))

    if policy.configuration_sha256 and policy.configuration_sha256 != evidence.configuration_sha256:
        raise ValueError("Policy configuration hash does not match the observed scene.")
    unknown = set(policy.assumptions) - {s.source_id for s in evidence.sources}
    for source_id in sorted(unknown):
        add("force-source-coverage", "unresolved", f"Declared source has not been observed: {source_id}. An unused declaration cannot justify a different source.")
    add("force-source-coverage", "supported" if evidence.inventory_complete else "unresolved",
        "Backend enumerated model and runtime sources." if evidence.inventory_complete else
        "Runtime force-source coverage is incomplete: " + "; ".join(evidence.gaps))
    for source in evidence.sources:
        if source.kind not in ABSTRACT:
            continue
        assumption = policy.assumptions.get(source.source_id)
        status: Classification = "assumed" if assumption else "unresolved"
        reason = f"Declared idealization: {assumption}" if assumption else "No justified physical mechanism or declared assumption for this source."
        add("force-source-coverage", "supported" if assumption else "unresolved",
            "Source is explicitly accounted for as an assumption; this is not physical justification." if assumption else reason, source)
        add("mechanism-and-reaction-path", status, reason, source)
        if source.kind in {"equality", "grasp", "retention", "support"}:
            add("attachment-justification", status, reason, source)
        if source.kind == "actuator":
            if source.effort_range is not None and source.observed_effort_range is not None:
                lo, hi = source.effort_range
                observed_lo, observed_hi = source.observed_effort_range
                tolerance = 1e-8 * max(1., abs(lo), abs(hi))
                exceeds = observed_lo < lo - tolerance or observed_hi > hi + tolerance
                add("force-and-torque-capacity", "inconsistent" if exceeds else "supported",
                    f"Sampled actuator-native effort {source.observed_effort_range}; native bounds {source.effort_range}. Hardware capacity remains unverified.", source)
            else:
                add("force-and-torque-capacity", "unresolved", "Missing native force limits or sampled effort; commands alone are not force evidence.", source)
    if not any(s.kind in ABSTRACT for s in evidence.sources):
        add("mechanism-and-reaction-path", "unresolved", "No abstract sources found, but mounting and reaction-path capacity are not established by this inventory.")
    if not any(s.kind in {"equality", "grasp", "retention", "support"} for s in evidence.sources):
        add("attachment-justification", "supported", "No equality or kinematic attachment sources in the enumerated model; contact capacity is a separate obligation.")
    add("force-and-torque-capacity", "unresolved", "V1 checks native actuator bounds only; physical actuator, contact, fastening and reaction-path capacities require additional evidence.")
    add("momentum-balance", "unresolved", "V1 does not implement a time-aligned linear/angular impulse balance; solving forward dynamics at a replay frame is not trajectory evidence.")
    add("energy-accounting", "unresolved", "No complete source, storage, dissipation and boundary-work ledger is available in V1.")
    for change in evidence.state_changes:
        add("state-discontinuity", "inconsistent", f"{change.field}: {change.reason}", time_s=change.time_s)
    if not evidence.state_changes:
        complete = evidence.state_monitor_complete and evidence.physics_steps > 0
        add("state-discontinuity", "supported" if complete else "unresolved",
            "No state changes outside the monitored integration steps." if complete else
            "No continuous state-mutation monitor was present; sampled poses cannot establish absence of teleportation.")
    counts = {status: sum(f.classification == status for f in findings) for status in ["supported", "assumed", "inconsistent", "unresolved"]}
    classification: Classification = next((s for s in ["inconsistent", "unresolved", "assumed"] if counts[s]), "supported")
    return CausalityReport(policy_id=policy.policy_id, policy_sha256=fingerprint(policy), evidence_sha256=evidence_digest(evidence),
        configuration_sha256=evidence.configuration_sha256, classification=classification,
        physically_verified=selected == set(CHECKS) and classification == "supported", findings=findings, counts=counts)

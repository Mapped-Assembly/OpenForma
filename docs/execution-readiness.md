# Execution readiness

`forma-core machine readiness INPUT` checks a CAD build request, a native
`forma.mujoco-joints` configuration, or a `forma.machine-package` with a pinned
MuJoCo sidecar. It aggregates independent declaration/file blockers before
initializing the existing native backend. It never claims a lease, arms a machine,
steps physics, completes an action, or publishes a generated bundle.

```bash
forma-core machine readiness request.json --output readiness.json
forma-core machine readiness request.json --static-only --human
forma-core machine readiness request.json --require-free-body payload \
  --require-observation body:payload:x_mm --output readiness.json
forma-core machine readiness package.json --require-action deliver --human
```

Python uses `forma_core.control.readiness.execution_readiness` and
`render_readiness`. Exit code 0 means ready **for the requested preflight scope**;
exit code 2 means blocked, with a report still written. `--static-only` does not
import CAD/MuJoCo backends and cannot establish native readiness. Backend errors
remain errors; unavailable backends are not substituted with ideal execution.

## Scope and findings

Reports use the existing project readiness status vocabulary and extend the
shared domain `Finding` contract with:

- `classification`: missing, invalid, infeasible, unsupported, unavailable,
  unverified or error;
- `owner`, `location`, native `component_refs`, `blocking`, and `remediation`;
- `method` and quantitative `evidence`, where the owning checker supplies it.

IDs are the actual source occurrence, axis, joint or body IDs, not inferred names.
For example, an underpowered neutral-axis diagnostic carries its axis/component,
required effort, declared range and N/Nm units. Geometry/contact failures retain
implicated occurrence IDs and measured intersection/penetration. These records
originate in the validators; the preflight does not classify exception prose
with regular expressions. Unknown backend errors do not become infeasibility.

Schema errors, missing mappings, absent drives, invalid mobility/density, invalid
numerical declarations, topology and files are checked through existing schemas
and one shared CAD input checker used by both build and readiness. Native checks
remain dependency-ordered and may stop at their first failure. A report is not an
exhaustive search for every possible physical defect.

Requirements are explicit. `--require-free-body` does not infer payload intent
from names. `--require-observation` checks the installed adapter contract.
`--require-action` requires an actual MachinePackage action. The report lists
unsupported capabilities rather than inventing an action or implementation.

A successful native report confirms bindings, integrity and the evaluated initial
state. It does **not** prove motion feasibility, support throughout a trajectory,
calibrated contact, numerical convergence, electrical ratings, task completion,
or hardware validity. `execution_verified` is always false. Default density and
absent physical guards remain unverified findings. Native configurations without
a physical policy can initialize, but do not gain a physical-validity claim.

Requesting `--require-evidence task-completion` or `hardware-verification` blocks
because this operation does not produce that evidence. Run the owning action or
verification workflow instead. The proposed automatic conveyor support-loss
explanation from issue #72 is not implemented by this initial-state preflight.

## Evidence and integration

The input fingerprint binds request bytes, referenced artifact hashes, requested
scope/requirements, backend versions and validator source hashes. Missing inputs
are retained as missing. Paths outside the input directory are not read. Changes
noticed during inspection block the report and invalidate its native pass. A
later input change requires a new report; no persistence or project revision is
invented by this API. This is detection, not a filesystem locking transaction.

CAD builds occur in a temporary directory and are deleted. Native configurations
and packages use the existing artifact loaders and exact adapter contract. Static
inspection does not perform native external-reference compilation; use native
preflight before claiming complete model dependency resolution.

`validation_report_draft(report)` adapts results into the existing workspace
`ValidationReportDraft`. The existing validation service must attach genuine
project/revision IDs; this adapter never synthesizes them. Unsupported/unverified
checks project to skipped findings while retaining blocking/severity metadata.

## Prior-contract audit for #72

Audited against merged #73 (`aaceac89632e53a8b5ac944c97b5be1fcec9264c`) and the
current issue descriptions. Issue text is intent; implementation claims below
are based on inspected source.

| Issue / contract | Existing implementation inspected | Reuse or boundary |
|---|---|---|
| #21 semantic/geometric bindings | `control/package.py`: OpenCADIdentity, native joint/component bindings | Keep exact occurrence IDs; no new identity graph |
| #23 orchestration / readiness | `workspaces/readiness/{models,evaluator,service}.py`; `workspaces/projects/design_lifecycle.py` | Keep project/brief readiness and lifecycle ownership; add a standalone execution report using its status vocabulary |
| #55 project decomposition | Existing domain validation, project lifecycle and compiler seams | No new planner, recursive design engine or dependency scheduler |
| #56 ElectricalIR contracts | `electronics/contracts.py`, `electronics/validation.py`, including RuntimeBinding and VerificationEvidence | Preserve domain ownership; no fabricated driver/power qualification from a native initialization |
| #57 assembly verification | CAD compiler exact initial intersections and native initialization | No swept insertion, tool accessibility or assembly-process proof |
| #59 revision-bound evidence | `workspaces/validation/models.py`, shared domain fingerprints, package artifact hashes | Reuse findings/report draft projection; content-bound execution report, not a replacement verification lifecycle |
| #62 HumanIR | Human/domain identities remain upstream of machine declarations | No human capability or medical/safety inference |
| #63 execution adapters | `processes/execution/{models,runtime,adapters}.py`, existing MachineRuntime | Do not acknowledge human work or execute processes in preflight |
| #65 workcell execution | Existing phase/action completion, interaction and inventory gating | Leave task completion and material effects in those runtimes |

The shared diagnostic base is `domains/base.py:Finding`; execution exceptions
carry an extended finding while preserving ValueError/RuntimeError compatibility.
Portable CAD declarations moved to `control/cad_contract.py` to permit preflight
without importing optional kernels. Existing imports from `cad_mujoco` remain valid.

## Tests

`python -m pytest tests/control/test_readiness.py -q` covers aggregated independent
errors, no physics stepping/output publication, unavailable backends, required
mobility/observations/actions, missing and malformed inputs, stale/transitive
assets, concurrent changes, package contracts, structured gravity witnesses,
backend errors and human/JSON CLI output. Existing physical/task regression tests
remain authoritative for actual execution. No repository-specific fixture names
appear in readiness code.

## Optional mechatronic envelope

`--mechatronics SIDECAR` requires the [declared DC drive-chain checks](mechatronic-coherence.md)
after native initialization. The sidecar and electrical evaluator sources join
the report fingerprint; changing them invalidates the checked result. Without the
flag, mechatronic compatibility remains explicitly unverified. Discover the
contract through `machine mechatronics-schema`.

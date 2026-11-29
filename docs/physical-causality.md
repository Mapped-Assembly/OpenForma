# Physical causality policy V1

The policy distinguishes a completed task from justified physical behavior. It
audits actual backend sources rather than accepting a list of author-approved
objects. JSON selects registered checks and acknowledges exact idealized sources;
the Python evaluator contains no scene IDs, robot names or task-specific outcomes.

## Implemented scope

- Native model inventory: every actuator and equality, mocap bodies, native
  gravity/contact/passive terms, and the articulated joint tree/world anchors.
- Live collection of direct `qfrc_applied` and `xfrc_applied` inputs, active
  equalities, native scalar actuator effort and model force limits.
- Continuous boundary checks for changes to `qpos`, `qvel`, activation state and
  simulation time outside wrapped integration steps. Selected force-defining
  model parameters (including gravity, mass, gains and force limits) are checked
  for changes without a new configuration receipt.
- Source-specific `supported`, `assumed`, `inconsistent` and `unresolved` findings,
  bound to policy, configuration and evidence hashes. Event times are observation
  times, not inferred exact event times between recorded frames.
- The existing kinematic workcell bridge inventories its axes and observed
  grasp/support relationships. It does not manufacture forces from pose traces.
- An offline NPZ audit for existing native recordings. It does not re-run forward
  dynamics and present newly calculated forces as historical measurements.

Native actuator effort bounds are in MuJoCo's scalar actuator coordinate, before
transmission mapping. They are not motor datasheet ratings or universal Nm/N
limits. Mechanism, contact, mounting and fastener capacity remain unverified.

## Explicit limits

V1 does **not** implement complete linear/angular impulse balance, energy balance,
physical mechanism evidence evaluation, frictional grasp feasibility or strength
analysis. Their registered checks emit `unresolved`, never a fabricated pass.
Consequently V1 cannot grant complete `physically_verified: true`. A subset of
checks may be supported, but omitting requirements cannot grant full verification.

A label such as "motor" or "bolted base" in an assumptions map grants no physical
proof. It classifies the exact source as assumed. It does not suppress a detected
pose mutation or force-limit contradiction. Missing observations stay unresolved.
The aggregate prioritizes inconsistent, then unresolved, then assumed, then
supported; the report retains all per-source findings.

The live monitor assumes a trusted host wraps each integration step. Native plugins
or callbacks present at initialization mark coverage incomplete. It is not an
adversarial sandbox, cannot observe changes made and reverted between callbacks,
and does not inventory every mutable engine parameter. Equality activation and
retargeting remain idealized sources, not implicitly verified fasteners. Recreate
the adapter/monitor for an authorized reset or force-model revision.

## Declarative integration

`MujocoJointConfiguration.physical_policy` and
`VirtualWorkcell.physical_policy` accept the same `CausalityPolicy` contract.
Existing declarations without that optional field retain their prior execution
behavior. Native feedback diagnostics expose `physical_verification`; workcell
results include the full report and evidence alongside task completion status.

`completion: "audit"` allows the existing demonstration to execute and reports
its physical gaps. `completion: "require-supported"` performs conservative
preflight and rejects execution when required proof is unavailable, before
dispatch or inventory effects. V1 intentionally cannot authorize that mode;
it is not implemented as a late, post-effect rejection.

An optional policy `configuration_sha256` pins the physical input independent of
the policy itself. Native adapters hash their configuration without
`physical_policy`; workcells hash their specification without that field. The
offline reader pins the XML input and separately records the NPZ hash. That offline
XML hash does not certify referenced mesh hashes or historical model mutations.

```bash
python -m forma_core.mechanics.verification --schema
python -m forma_core.mechanics.verification \
  --model /path/to/puppet-toy-car-v1/task.xml \
  --recording /path/to/puppet-toy-car-v1/rollout.npz \
  --policy examples/physical_verification/toy-car-assumptions.json \
  --output /tmp/car-physical-verification.json
```

The supplied example assumptions are declarations of known shortcuts, not
exemptions or source-name logic in the validator. A newly introduced source is
discovered independently and remains unresolved until accounted for.

## Two-scene comparison

Base: `e18adfcafbe63bcb4385027e45849a147e8a9c55` (main, PR #69).
Full evidence: [physical-causality-v1.json](evals/physical-causality-v1.json).

| Scene | Existing result | V1 policy result |
|---|---|---|
| Toy-car assembly | Standalone recorded verifier passes contact carriage, seating and roll checks | 72 abstract actuators (68 puppet/glove, 4 fixture); 3 ideal equality attachments; joint-tree/mounting assumption. No historical continuous force/state monitor. Physical verification unresolved. |
| Rigid block transfer | Main runtime completes; interaction evidence explicitly says kinematic anchors only; physical verification not run | Same sampled positions, relationships and inventory. 96 prescribed axes, 1 grasp relationship, 2 support relationships acknowledged as idealizations. Force/capacity/impulse/energy evidence unresolved. |

The car baseline is **not** an OpenForma main force-verification feature: it is
the existing standalone task verifier for that recorded trial. The branch audits
the same model and recording; it does not re-simulate the car or replace its
controller. The block benchmark executes through the actual shared workcell
runtime on both main and the branch. Policy hashes intentionally change receipts,
but motion and inventory match exactly.

Per-check finding counts (not unique defects): car 76 supported, 80 assumed,
77 unresolved, 0 detected inconsistencies; block 100 supported, 102 assumed,
4 unresolved, 0 detected inconsistencies. Supported coverage findings mean that
an assumption was explicitly recorded, not that the mechanism was validated.
Zero detected inconsistencies in these recordings is not proof of physical
coherence; absent force history remains a gap.

The existing car package is required to reproduce the offline comparison; no
large puppet/mesh archive is duplicated into the repository. Its original saved
deliverable is `puppet-toy-car-v1.zip`.
The comparison JSON records the exact XML, rollout and original verifier hashes.

After producing a main-branch `process_runtime_tool` result for the unchanged
`examples/process_runtime/rigid-block-transfer/request.json`, run:

```bash
PYTHONPATH=. python examples/physical_verification/compare.py \
  --car-directory /path/to/puppet-toy-car-v1 \
  --baseline-workcell-result /path/to/main-block-transfer.json \
  --output /tmp/physical-causality-comparison.json
```

## Regression coverage

Validation on Python 3.12: 54 relevant tests passed with the repository-pinned
MuJoCo 3.3.7; the 26 native-adapter and causality tests also passed with MuJoCo
4.0.1, used by the saved car scene. Existing dependency deprecation warnings do
not affect the results.

The tests use unrelated native object names and the existing block-transfer
topology. They inject hidden body/generalized forces, direct pose writes, a gravity
parameter change, an equality activation and contradictory effort evidence.
They also confirm that legitimate gravity-driven motion is not labeled a teleport,
assumptions cannot conceal contradictions, old recordings do not gain fabricated
force histories, and strict preflight has no dispatch/inventory effects.

```bash
OPENBLAS_NUM_THREADS=1 python -m pytest \
  tests/control/test_physical_causality.py \
  tests/control/test_mujoco_joints.py \
  tests/projects/test_interactions.py \
  tests/projects/test_workcell_execution.py \
  tests/projects/test_human_workcell_benchmarks.py -q
```

# Declarative process execution

`ProcessRuntime` executes the intended steps in existing ProcessIR. Its sidecar
`ProcessExecutionPlan` pins that process, explicit step bindings and an optional
frozen `ExperimentPlan`. No additional scientific IR, robot or CAD document is
required. The runtime rejects a process that differs from the empirical plan.

## What it tracks

Each native step progresses from pending to running, then completed, failed or
cancelled. Missing evidence leaves it running with an explicit unknown or
unsupported attempt result. Dependencies are checked before start; only one step
is active per run, with one selected adapter per runtime instance. Mixed-adapter
scheduling is not implemented in this initial version. Operations roll up all their steps, so repeated measurement
steps on one operation are not collapsed into one premature completion.

Bindings declare conditions checked **before adapter dispatch**, completion
readings, required material streams/lot observations, required scientific criteria,
model evaluations and optional machine actions. Native textual preconditions need
explicit confirmations. The runtime does not pretend to parse prose into physics.
Readings preserve instrument, calibration, resolution and uncertainty. Compatible
units are converted with the existing dimension-aware converter; temperature
uncertainty never receives a Celsius/Kelvin offset. Missing uncertainty blocks
requirements that demand it. Entire uncertainty intervals must fit the bounds.

MaterialBatch records retain stable lot IDs, stream IDs, quantities, prior-lot
ancestry and evidence. They are append-only observations: they do **not** implement
inventory reservation, consumption accounting, yield inference or conservation.
Actual material balance remains unknown until a separate supported evaluation.

Each attempt is retained, including blocked attempts. Completed step observations
can be exported as an existing ExperimentRun and compared against the original
prediction. Runtime completion itself always reports physical verification as
`not_evaluated`. Synthetic trials never contribute physical verification coverage.

## Adapters

| Adapter | Authority | Completion evidence |
| --- | --- | --- |
| ManualAdapter | Explicit human acknowledgement | Attributed measured records and all declared gates |
| VirtualProcessAdapter | Existing versioned domain evaluator registry | Explicit illustrative scenario records; scientific predictions remain separate receipts |
| MachineProcessAdapter | Existing ControlClient / MachineRuntime | Pinned action receipt with matching parameters, package, adapter and feedback provenance |

The virtual adapter does not invent missing measurements. A step without a model
is a logical scenario acknowledgement; it is not a simulation of its physics.
Model unknown/unsupported/failure statuses block virtual step completion.

For machine execution the host supplies an already authorized client and owns
claiming, arming, heartbeat traffic and watchdog servicing. The process adapter
never discovers device URLs or automatically claims/arms machinery. It dispatches
an action once, stores the returned run ID and polls action evidence on subsequent
submissions. An ambiguous dispatch failure is not automatically retried. Reconcile
with the machine before making any new execution attempt. Do not reuse an adapter
instance between runs. Cancellation requests Hold before recording cancellation;
if Hold fails, the call fails rather than claiming the machine stopped.

Motion completion is not proof that fluid transferred or a chemical reaction
completed. Declare additional observations/conditions for those claims. Machine
bindings are exact package hashes and declared action IDs; changed packages must
be reviewed and repinned. This layer does not bypass MachineRuntime limits or
feedback checks, or add autonomous planning.

## Public interfaces and examples

```python
from forma_core.processes.execution import ProcessExecutionPlan, ProcessRuntime, ManualAdapter

plan = ProcessExecutionPlan.model_validate_json(plan_json)
runtime = ProcessRuntime(plan, "trial-001", adapter=ManualAdapter())
ready = runtime.ready_steps()
runtime.start(ready[0])  # No physical command is sent by start.
# runtime.submit(step_id, StepSubmission(...)) uses actual operator evidence.
state = runtime.snapshot()
```

Use `VirtualProcessAdapter(registry)` for a synthetic scenario or
`MachineProcessAdapter(control_client, machine_id)` in an authorized live host.
Both are supplied to the same ProcessRuntime constructor.

`python -m forma_core domains process-runtime request.json --output result.json`
and MCP `forma.opencode.domains` with operation `process-runtime` share the same
schema/dispatch. `{"action":"schema"}` returns the request schema. A `run`
request contains `plan`, `run_id`, `mode` (`manual` or `virtual`) and explicit
`start`, `submit`, `cancel` commands. It is **stateless transcript replay**, not a
new hosted job service or durable resume mechanism. Never replay a physical action
history; machine execution is deliberately unavailable through that operation.

See [the two executable JSON examples](../examples/process_runtime/README.md).
Their reports demonstrate software behavior only. The CLI exits nonzero for a
failed or cancelled process; unknown/waiting steps remain inspectable in JSON.

## Events and limits

Snapshots expose steps, operation rollups, ready steps, recorded batches and
hash-linked events with run/plan identity, timestamps, sequence and provenance.
Viewers must consume this state, not drive process state from animation callbacks.
Hashes detect accidental edits; they are not digital signatures or operator
identity verification. Hosts must authenticate operators, serialize runtime calls,
secure uploads and persist records. Within-run concurrent/distributed scheduling, crash-safe
machine dispatch recovery, automatic retry, process cancellation compensation,
physical inventory balances and reaction kinetics are not implemented.
The optional [virtual workcell bridge](virtual-workcells.md) adds conservative
virtual inventory and feedback-driven GIF export; it does not provide those physics.

No physical trials were performed. Physical provenance checks enforce declared
record types; software cannot prove the truth of an operator's submitted readings.

## Host-local composition and shared resources

Use `CompositeProcessAdapter` for one process containing steps on multiple machines
and manual steps. A step with `machine` always routes to the explicitly supplied
`MachineProcessAdapter` with that machine ID. A step without `machine` routes to
`ManualAdapter` and requires attributed measured-form operator evidence. There is
no fallback from a missing machine to a manual acknowledgement.

Declare shared resource IDs in `ProcessExecutionPlan.resources` and the subset
needed by each step in `StepBinding.resources`. Supply the **same**
`ResourceReservations` instance to every process run in the host that can use those
resources. IDs refer to actual shared resources across those runs; aliases are not
resolved automatically. Machine-bound steps also reserve `machine:<machine_id>`;
explicit resources use a separate `resource:<resource_id>` namespace.

```python
from forma_core.processes.execution import (
    CompositeProcessAdapter, MachineProcessAdapter, ProcessRuntime, ResourceReservations,
)

reservations = ResourceReservations()  # One shared authority for this host.
# plan is a validated ProcessExecutionPlan; clients are explicitly authorized
# ControlClients whose sessions/arming/heartbeats remain the host's responsibility.
adapter = CompositeProcessAdapter({
    machine_id: MachineProcessAdapter(client, machine_id)
    for machine_id, client in clients.items()
})
runtime = ProcessRuntime(plan, "trial-001", adapter=adapter, reservations=reservations)
```

`start()` atomically reserves all of the step's resources or none before changing
step state. Starting still sends no device command. `ready_steps()` includes
resource availability, but it is advisory: `start()` rechecks atomically. The
snapshot includes the authority's current reservations with owner run/step IDs;
the started event records the acquired resource keys. Duplicate run IDs within
one authority and adapter reuse between runs are rejected.

| Outcome | Resource and dependency behavior |
| --- | --- |
| Action still running, missing process readings, or unknown dispatch result | Keep reservations; no dependent step starts; never redispatch the action |
| Machine receipt and all process completion gates pass | Complete the step and release its reservations |
| Machine failure/interruption/timeout | Fail the step, stop further scheduling in that run, retain reservations |
| Cancellation | Request Hold on the active machine only; retain reservations after cancellation |
| Hold transport failure | Raise the failure; do not claim cancellation or release resources |

A host/operator must reconcile a failed or cancelled step before its resources can
be reused. Call `reconcile_resources(step_id, submission)` with an explicit,
attributed acknowledgement and measured-form evidence documenting that the device
is stopped and the resources are safe to reuse. This produces a hash-linked
`resources_released` event. It does not complete, resume, retry or physically verify
the failed process. Repeated identical reconciliation IDs are idempotent; changed
content under an existing ID is rejected. Unknown active work must first be
cancelled successfully; it cannot be released merely because a timeout elapsed.

This first slice remains **one active step per process run**. Independent runs can
progress concurrently through the shared authority; acquisition is atomic and
has no automatic expiry. Step completion releases ownership rather than promising
an uninterrupted fixture reservation across several steps. There is no fairness
queue, cross-run dependency graph, distributed lock, persistent reservation
recovery, multi-step transaction or compensation engine. Hosts must serialize
calls on each runtime, persist evidence, and reconcile live machines after a host
restart before admitting new work. This authority coordinates cooperating process
runs, not arbitrary external device clients; MachineRuntime remains responsible
for leases, watchdogs and command ownership.

The [composition benchmark](../examples/process_runtime/composition/README.md)
uses two actual MachineRuntime instances with ideal virtual feedback, one shared
fixture and a manual record fixture. It validates orchestration, not physical
fixture occupancy, grasp, material transfer or real human work. Live composition
is an injected-host API; the portable CLI/MCP transcript command does not acquire
resource authorities or discover physical clients.

## Portable workcell evidence (P0)

[workcell-v1.json](../tests/projects/fixtures/workcell-v1.json) freezes OpenForma
execution behavior for [FormaRust #110](https://github.com/Mapped-Assembly/FormaRust/issues/110).
A consumer can pin this JSON by commit and digest without running OpenForma. The
`source.revision` identifies the baseline execution code on which the exporter
was built. Run the generator from the checkout containing the fixture. Each case
starts independently at `opening`. Apply `steps[].command` in order and compare
the corresponding `receipt` and post-command `state` at every boundary.

| Case | Evidence |
| --- | --- |
| `shared-fixture` | Two runs of the composition plan compete for the loader and fixture. A separate multi-key acquisition includes a free key. Watchdog interruption and cancellation retain ownership until an attributed release. Repeating a release adds no event. |
| `exact-aliquot` | Direct ledger calls test overdraw, proportional transfer of 1 g of unseen constituents, duplicate application and overflow. This case makes no motion claim. |
| `complete` | The reduced virtual example reserves the fixture per step, commits after simulated feedback, retries a receipt, rejects a changed submission and records a child lot at the receiving operation. |
| `missing-feedback` | The test drops the evidence field on a completed transfer receipt. The step stays active, the fixture remains reserved and the transfer stays unapplied. |

The two workcell cases use `small_case()` from the existing workcell test. Their
request hashes include the added resource bindings. The commands contain each
submitted record, including the additional receiving lot. `advance_s` advances the
ideal machine before a poll. `omit_evidence` models transport loss on that poll.
OpenForma retains ProcessIR interpretation, adapter dispatch and evidence checks.
All records are software fixtures, including the measured-form release
acknowledgements. The older workcell uses `legacy-unverified` choreography.
These traces establish no physical readiness, measurement or MuJoCo result.

Compare JSON values exactly, including sequence order, units, provenance and
rejections. Object-key order is immaterial. Ledger grams are reduced rational
strings (`"2/3"` or `"2"`). Keep batch and scientific readings in their own
declared units. No rounding, density conversion or numerical tolerance applies.
The exporter maps specific validation errors to fixture codes and propagates
unknown errors. Machine identity uses the package hash, action and per-run
command sequence. Session UUIDs, wall times, event hashes and continuous pose
samples are outside this logical projection. The duplicate submission is also
checked against its full original receipt within the live test.

With the domain CI dependencies installed, reproduce and compare from the repo root.

```bash
python -m tests.projects.workcell_trace > /tmp/workcell-v1.json
cmp tests/projects/fixtures/workcell-v1.json /tmp/workcell-v1.json
python -m pytest -q tests/projects/test_process_runtime.py tests/projects/test_workcell_execution.py
```

Review any divergence before changing the baseline. Keep v1 available if the
contract changes. The source suite includes
`test_mcp_dispatch_uses_process_runtime`, which imports `apps.api.opencode_mcp`.
To check the installed wheel separately, use a clean directory with the
following test inputs, outside the source tree. Start in the checkout with a
Python environment containing the installed OpenForma wheel, pytest and Pillow.
Unset any source-tree imports.

```bash
scratch=$(mktemp -d)
mkdir -p "$scratch/tests/projects" "$scratch/examples"
cp tests/__init__.py "$scratch/tests/"
cp -r tests/control "$scratch/tests/"
cp -r tests/projects/{__init__.py,fixtures,workcell_trace.py,test_process_runtime.py,test_runtime_composition.py,test_workcell_execution.py} "$scratch/tests/projects/"
cp -r examples/process_runtime "$scratch/examples/"
(
  cd "$scratch" || exit 1
  unset PYTHONPATH
  python -c 'import forma_core; print(forma_core.__file__)'
  python -m pytest -q tests/projects/test_process_runtime.py tests/projects/test_workcell_execution.py \
    --deselect tests/projects/test_process_runtime.py::test_mcp_dispatch_uses_process_runtime
)
```

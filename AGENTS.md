# Agent workflow for OpenForma

## Asset storage and revisions

Use **OpenForma to build assets**, through its supported CLI, Python APIs, MCP
tools and managed adapters. Author asset declarations against OpenForma schemas,
then use OpenForma to validate, build/export and execute them as applicable. For
CAD, use OpenForma's managed OpenCAD/formacad adapter. Saving an independently
built asset into `/forma-workspace` does not satisfy this workflow. If a required
build operation is unsupported, report the capability gap before substituting a
custom generator or bypassing the OpenForma pipeline.

All coding-agent asset projects belong under `/forma-workspace/<project-id>/v0`
on initialization. Use `python -m forma_core.asset_workspace` (or the portable
skill's `scripts/create_project.py`) to allocate the directory. Retain that project
ID across iterations. Before editing, run `python -m forma_core.asset_workspace
--project-id ID --next` and put the revised sources and generated outputs in the
returned `vN` directory. Copy needed inputs explicitly; new versions start empty.
Never overwrite earlier versions or create another identity for the same asset.
Store declarations, CAD, meshes, images, traces and evidence in that version.
The allocator uses atomic directory creation to avoid concurrent version collisions.
An explicit workspace override is for configured hosts/tests; no implicit fallback.

## Author systems as declarations

When a user asks to make or operate a system, first use existing schemas, tools and
runtimes. Author the instance as JSON. Do not add case-specific Python, an evaluator,
a renderer, a repository example or a PR merely to fulfill a design request.
Only change infrastructure when the user asks for implementation or explicitly
approves a reported capability gap. Do not open a PR unless requested.

Before claiming a capability is absent, inspect the source and current registry.
If the user says to stop at issues, report the exact failing contract or unsupported
operation; do not silently substitute a custom implementation.

## Ownership: use the right runtime

- **OpenForma ProcessIR** owns process topology, material streams and manual steps.
- **OpenForma ProcessRuntime**, `forma_core/processes/execution/`, owns process-step
  state, dependencies, conditions, lot records, observations and completion events.
- **Execution adapters** acknowledge human work, evaluate a virtual scenario, or
  delegate a bound action to **OpenForma MachineRuntime**, `forma_core/control/`.
  MachineRuntime owns motion, leases, watchdogs, action completion and feedback.
- **OpenCAD** supplies geometry, assembly identities and geometric calculations.
  It is not the authority for chemical/process execution. A turntable is a geometry
  preview, not a GIF of a system executing end to end.
- A viewer consumes OpenForma state/events. Completing an animation does not
  complete an operation, prove material transfer or produce measured evidence.

A manually operated workcell does not implicitly have motors, a robot or a physical
execution adapter. Do not invent actuators to make an animation appear autonomous.

## Example path: chemical process with a workcell

Start with **`examples/process_runtime/vinegar-bicarbonate-declarative.json`** and
**`examples/process_runtime/README.md`**. The independent thermal example is
`examples/process_runtime/water-mixing.json`. Both use exactly the same runtime.
These examples contain explicitly synthetic inputs, not experimental measurements.

1. Discover native domain schemas and `experiment` catalog/schema through
   `forma.opencode.domains`, or the Python/CLI equivalents.
2. Author ChemicalIR/ProcessIR (or the applicable other domains). Add MechanicalIR
   and `uses_equipment` links only when a workcell is requested. Geometry remains
   optional for process execution.
3. Prepare the empirical plan with named, versioned evaluators. Freeze original
   predictions, assumptions, input requirements and acceptance criteria.
4. Declare a `forma.process-execution` sidecar over that exact ProcessIR with one
   binding per ProcessStep. This is an execution contract, not another engineering IR.
   Declare pre-action conditions, completion readings, lot/evidence obligations,
   evaluator references and optional pinned machine/action bindings.
5. Choose the adapter explicitly. Manual means actual attributed human records;
   virtual means illustrative scenario inputs and supported model receipts;
   machine means a host-supplied ControlClient bound to an exact machine package.
6. Start only dependency-ready steps. Submit records with provenance, units,
   uncertainty, instrument resolution and confirmed preconditions. Missing or
   unsupported facts remain unknown/unsupported and block completion.
7. Use runtime events/state to drive UI and any visualization. Check the active
   OpenForma adapter before investigating OpenCAD preview/export capabilities.
8. Export completed observations to the existing empirical comparator. Workflow
   completion and schema/geometry validity are not physical verification. Keep
   original plans and append a new revision when refining the design.

CLI example (agent executes it; do not require the user to install/run locally):

```bash
python -m forma_core domains process-runtime \
  examples/process_runtime/vinegar-bicarbonate-declarative.json \
  --output /tmp/chemical-process-run.json
```

MCP uses `forma.opencode.domains`, operation `process-runtime`, with the same JSON
payload. `{"action":"schema"}` discovers the execution contract. The portable
`run` operation replays manual/virtual transcripts only; it must never replay a
physical command history. Inject machine adapters in an authorized live host.

Read **`docs/process-runtime.md`** for adapter boundaries and remaining limits.
For visible workcell execution, use `examples/process_runtime/workcell/request.json`:
`process-runtime` action `simulate` runs declared phases through MachineRuntime and
ProcessRuntime, then exports feedback frames and conservative virtual inventory.
Run `python -m forma_core.processes.execution.render REQUEST TRACE SCENE OUTPUT.gif`
to render that evidence. The viewer checks geometry/plan/trace hashes and uses
sampled feedback positions. It never completes steps or generates measurements.
Read `docs/virtual-workcells.md` before authoring new workcells. The example's
motions represent virtual human manipulation; no physical actuator is designed.
Fluid dynamics, collision checking, mixing homogeneity and reaction kinetics are
not supplied by this bridge. Do not confuse its inventory accounting with chemistry.

## Declarative robot joint execution

For imported robot joints, read `docs/declarative-mujoco-joints.md`. Use
`forma.mujoco-joints` JSON for named axes, native joint/actuator mappings, gains
and pinned assets instead of adapting SO-101-specific code. Discover the schema
with `machine mujoco-schema` and verify bindings with `machine validate-mujoco`.
MachineRuntime owns execution and observed completion. This adapter supplies
scalar-joint contact physics, not IK, balance, locomotion or grasp verification.


## Strict workcell interaction evidence

New virtual workcells default to strict interaction validation. Use
`examples/process_runtime/rigid-block-transfer/request.json` as the minimal human
handling benchmark. Declare every motion body and inventory location, capabilities,
support surfaces and each transfer's payload entity. Missing interaction data must
fail before execution; do not remove guards to make a workflow complete.
The older chemical choreography explicitly uses `legacy-unverified`; its inventory
completion does not prove grasp, support or physical transfer. Read the strict
migration section of `docs/virtual-workcells.md` before reusing it.

## CAD-to-runtime physical readiness

Generated CAD bundles use substep penetration/joint-limit guards, initial CAD
interference checks and a neutral gravity/drive check. Treat failures as evidence;
do not remove the policy, disable contacts or loosen bounds to complete a task.
Declare loose root components with `free_bodies` and occurrence material densities
with `density_kg_m3`. Unlisted roots are fixed; do not claim payload transport from
roller motion. Bind task completion to native body position/contact observations
where relevant. Unsupported concave collision requires explicitly convex source
occurrences; do not silently replace a hole by a solid hull. Read the physical
execution section of `docs/declarative-mujoco-joints.md` for scope and limitations.

## Unified execution preflight

Discover machine actions with `machine capabilities PACKAGE.json` before authoring
new operations. Preserve declared action IDs and native component relationships.
Derived entries are unregistered authoring templates: review and adopt them into a
new package revision before dispatch. Require needed actions/handlers/observations
explicitly; never infer grasp, transfer or sealing from an axis or component name.
Discovery does not establish readiness or task completion. Read
`docs/capability-discovery.md` for the supported derivation and API boundaries.


For static fully bound native joint machines, `machine plan-joints CONFIG REQUEST`
can search a sampled collision-aware joint path using OMPL and the pinned MJCF.
Inspect `machine plan-joints-schema` and `docs/native-motion-planning.md` first.
Preserve the request's exact configuration hash, start/goal, units and resolution.
For runtime dispatch, use `op=path` with one registered parameterized all-axis
position action and explicit start/tracking tolerances. Do not manually register
one temporary action per waypoint. Read `docs/runtime-path-dispatch.md`; maintain
external heartbeats and treat interruptions as terminal until explicitly replanned.
Search failure is not proof of infeasibility. A returned path is not a controller
or execution receipt: dispatch through registered actions, retain leases and
fresh feedback, and rerun physical/readiness checks. Do not apply planner query
poses to a live model or infer grasp/transfer from a planned joint path.

For a tool goal, use `machine plan-tool CONFIG REQUEST` and its schema. Name an
actual native MJCF site, world position in mm and unit quaternion in w,x,y,z order.
Do not assume a robot's joint count, invent a tool site or reuse SO-101 workspace
limits. Send the returned joint request/plan with `tool_target` through `op=path`
so native tool position and orientation gate completion. Numerical search failure
is unverified, not proof of unreachability. Read `docs/tool-pose-planning.md`.

Before attempting native machine execution, use `machine readiness INPUT` (JSON
output by default, `--human` for a readable report). Declare needed loose roots,
observations and actions with `--require-free-body`, `--require-observation` and
`--require-action`; do not infer task completion from a ready initialization.
Resolve findings by owner/classification and preserve their exact component IDs.
`--static-only` is declaration inspection, not native readiness. Unknown physical
ratings, unsupported capabilities and unexecuted outcomes remain explicit.
Read `docs/execution-readiness.md`; do not add duplicate validators or planners.

## Mechatronic envelope checks

For claims about actuator/transmission/driver/power compatibility, discover
`machine mechatronics-schema` and require `machine readiness INPUT --mechatronics
SIDECAR`. Reuse ElectricalIR part facts and runtime bindings; declare sourced
transmission links and every driven axis. Unknown ratings and unsupported drives
must block the relevant claim. Native initialization alone does not establish
mechatronic compatibility. Do not change native unit-gear semantics to insert a
physical gearbox twice. Read `docs/mechatronic-coherence.md` for the supported
brushed-DC rotary and screw/belt linear envelopes and remaining trajectory, thermal
and hardware limits. Linear axes require explicit lead/pitch-radius, efficiency,
force rating, input-shaft speed and travel bounds; never treat native newtons as
newton-metres or assume that a screw is self-locking.

## Runtime composition

For processes spanning multiple machines and manual work, use the existing
`ProcessRuntime` with `CompositeProcessAdapter` and host-shared
`ResourceReservations`. Declare resources on the execution plan and each step;
use dependencies and actual completion evidence for handoffs. MachineRuntime
retains leases, watchdogs and action ownership. Never substitute manual success
for an unavailable machine route. Failed, cancelled and ambiguous steps retain
resources until explicit reconciliation; do not add timeout-based releases or
implicit motion retries. Read `docs/process-runtime.md` and
`examples/process_runtime/composition/README.md` for the bounded host-local scope.

# Declarative MuJoCo joints

`forma.mujoco-joints` version 1 binds a native MuJoCo model to the existing
MachineDefinition, MachineRuntime and MachinePackage contracts. Axis counts,
robot names, joint names and actuator names are declarations, not adapter code.
SO-101's specialized IK and grasp scoring remain in its own adapter.

## Contract

A configuration contains `definition`, `model`, hash-pinned `artifacts` and
`bindings`. `definition` is the existing machine schema (virtual backend).
Every defined axis maps to exactly one unique scalar joint and actuator. All
model actuators must be mapped explicitly. Unactuated free bodies remain free.

A binding example (inside `bindings`, indexed by a declared axis ID):

```json
{
  "wrist": {
    "joint": "left_wrist_yaw_joint",
    "actuator": "left_wrist_yaw_joint",
    "control": "pd_torque",
    "kp": 40.0,
    "kd": 2.0,
    "effort_limit": 5.0
  }
}
```

These are illustrative inspection gains, not a manufacturer's controller.
`position` instead uses the native position servo and its MJCF gains; it forbids
software PD fields. `pd_torque` requires a unit-gain motor and positive declared
kp/effort_limit. PD uses radians/metres and joint velocity in SI, producing Nm/N.
Axis API values remain degrees for hinges and millimetres for slides. Native
joint ranges and position-servo control ranges bound operational ranges. Native
force limits remain active; PD output is also clipped by declared effort limits
and native control limits. No control values are relabelled as measured feedback.

V1 supports direct unit-gear hinge/slide transmission, fixed actuator gain and
no activation dynamics. Ball/free joints cannot bind to scalar axes. Tendon,
non-unit gear and nonlinear actuator bindings fail explicitly. The native model
still owns link frames, hierarchy, inertia, collision, gravity and constraints.
No simplified CAD joint tree is substituted for physics.

## Integrity and loading

Each artifact has the existing `path`, `sha256` and `role` fields. `model` names
one pinned MJCF artifact. Inputs must remain under the package directory and
fit a cumulative 128 MiB budget. Every external mesh/texture/hfield file must
be pinned. Verified bytes are loaded into a virtual filesystem; model loading
does not fetch URLs or run downloaded Python. V1 rejects includes, plugins,
embedded models and unsupported file attributes. This deliberately bounded
format can be extended later without silently ignoring dependencies.

```bash
python -m forma_core machine mujoco-schema --output joints.schema.json
python -m forma_core machine validate-mujoco joints.json
```

Schema discovery requires no MuJoCo import. Native validation requires the
`robot-sim` extra and compiles the model, checks binding semantics and initializes
neutral positions. It does not run a task or verify motion feasibility.

Hosts instantiate `MujocoJointAdapter(configuration, package_root, clock=clock)`
and pass the adapter, its definition and the same clock to MachineRuntime.
Its `describe()` returns `forma.mujoco-joints`, configuration hash, concrete
actuator identities, `move` handler and `contact-physics` evidence provenance.
The existing MachinePackage's adapter contract must match exactly. A changed
model hash, axis limit or gain changes the contract fingerprint.

Control Studio accepts a machine package with exactly one artifact whose role
is `mujoco-joints`. That artifact's configuration is verified transitively; its
definition must match the package. The adapter is discovered by ID. No robot
name check is needed. Existing claim/arm/lease/rate/action-completion handling
stays in MachineRuntime. This does not automatically register a viewer asset.

## Execution semantics and scope

Neutral positions initialize a new virtual model once. Subsequent movement
uses controls and actual MuJoCo integration; qpos is not overwritten to achieve
targets. PD is reevaluated every physics timestep. Host time is capped by
`maximum_advance_s` (default 20 ms) so a delayed host cannot trigger unbounded
catch-up. Simulation may run slower than wall time.

Disarm pauses this virtual simulation and zeros actuator controls; it is not a
real-world power-removal model. Solver warnings or nonfinite state raise an
adapter fault handled by MachineRuntime. Body poses and joint feedback carry
simulated provenance. Completion waits for observed qpos and the existing
completion dwell, rather than assuming the command plan proves arrival.

This layer does not implement orientation-constrained IK, collision-free planning, free-base balance,
walking, grasp recognition, food transfer, washing physics or task policies.
A pelvis-supported G1 joint test is joint execution evidence, not a walking or
kitchen benchmark. The offline ProcessRuntime workcell runner remains explicitly
limited to its ideal adapter; this change does not relax that boundary.

## Regression checks

`python -m pytest tests/control/test_mujoco_joints.py -q` runs a mixed hinge/slide
fixture unrelated to G1/SO-101. It checks physics convergence through a declared
action, units, bounds, disarm, authority, malformed targets, artifact tampering,
missing dependencies, unique mappings, supported actuator semantics, complete
actuator coverage, package identity and host discovery.


## Build from FormaCAD parts

With the robot-sim extra installed, run:

```bash
forma-core machine build-cad-mujoco request.json --output build/run-1
forma-core machine validate-mujoco build/run-1/machine.json
```

The request contains `machine_id`, `name`, `mechanical` (the JSON produced by
`machine import-opencad`), `step_files`, and `drives`. For example, two entries
in `step_files` can map distinct geometry occurrence IDs to the same
`parts/bracket.step`. Each file contains one solid authored in its component's
local millimetre frame. Component transforms place these solids relative to
their parents. Joint pivots and directions use the parent component's frame.
Every native joint must follow an immediate edge of the component tree.

Each axis in `mechanical.axis_joints` needs a position drive, for example
`"turn": {"kp": 2, "kv": 0.1, "effort_limit": 1, "max_rate": 120}`.
Gains and effort limits use SI. Axis rates and optional neutral positions use
degrees or millimetres. Native CAD limits determine travel. Bodies use component
IDs; geoms retain geometry occurrence IDs. The generated mesh uses MuJoCo's
default density and convex mesh collision for every occurrence. Physical inertia, contact calibration,
and task-specific acceptance criteria require separate evidence.

The command compiles the bundle before publishing it to a new output directory.
The resulting machine.json works with the existing joint adapter and validator.

## Physical CAD execution guards

CAD builds now disable native parent-body collision filtering and include a
`physical_limits` policy: 0.2 mm penetration, 0.2 mm linear limit excursion and
0.2 degree angular limit excursion. Checks run after each physics substep, not
only at feedback samples. Violations latch an adapter fault and zero controls;
MachineRuntime fails the active action. Reset requires a fresh adapter. Existing
hand-authored configurations without this policy retain their previous behavior;
regenerate adapter contracts/packages when adopting this version's observations.

Compilation checks initial native contact and exact STEP intersection at the
initialized neutral poses (rejecting common volume above 1e-6 mm³). Coincident or
welded geometry therefore cannot evade initial checks through native filtering.
Concavity is screened by tessellated convex-hull versus CAD solid volume, with
0.1% relative and 1e-6 mm³ absolute tolerance. A failed screen reports
`unsupported_concave_collision`; provide separate convex CAD occurrences. This
numerical screen is not a general collision-fidelity certificate, and small
features below its tolerance remain a limitation. Runtime checking is discrete
per physics step, not a continuous swept-volume proof.

The initial gravity bias at each driven scalar joint must fit its native force
range. This is a neutral-pose static check only: no workspace-wide load guarantee,
acceleration/transmission efficiency, driver rating, power or thermal assessment
is implied. Density defaults remain 1000 kg/m³; override them explicitly per
occurrence with `density_kg_m3`, for example `{"geom_payload": 7800}`. MuJoCo derives
mass and inertia from the mesh and density. Values are declarations, not measured
or vendor-qualified ratings.

`free_bodies: ["payload_component_id"]` gives named assembly roots native free
joints without actuators. Roots absent from this list remain fixed. This is a
compiler mobility declaration, not a fake driven axis or new OpenCAD joint type.
Non-root, duplicate and unknown IDs fail validation. Native contact/gravity owns
payload motion; callers must explicitly declare which roots are loose.

The adapter exposes simulated observations for completion conditions:

- `body:<body-name>:x_mm`, `y_mm`, `z_mm`: absolute world coordinates.
- `body:<body-name>:travel_mm`: displacement magnitude since adapter initialization
  (not distance along a conveyor, cumulative path length, or per-action travel).
- `geom:<geom-name>:normal_force_n`: sum of compressive native contact-normal forces
  incident on that geom, not a directional press-force or material-quality metric.
- `max_penetration_mm`: maximum penetration among current native contacts.

Use directional position/height conditions to distinguish delivery from falling.
Neither a force reading nor successful joint motion proves deformation, seal
quality, grasp stability or hardware feasibility. Task-space IK and full process
policies remain outside this adapter.

### Numerical resolution and contact compliance

CAD requests may declare `timestep_s` (0.00005–0.002 s; default 0.002) and
`contact_time_constant_s` (default 0.02 s, damping ratio 1). These are emitted into
native MJCF and bound by artifact hashes. The contact time constant must be at
least twice the timestep; otherwise the builder rejects the request instead of
allowing MuJoCo to silently clamp it. Neither parameter changes the physical
acceptance limits. Defaults are retained for compatibility, not endorsed for
every model's mass, geometry or gains.

When a task faults, check support geometry, then compare integration resolutions
and explicitly declared contact compliance. Record all attempted settings and
compare outcome conditions as well as final positions. A pass at a coarse step
alone is insufficient evidence of numerical convergence. Contact settings are
simulation assumptions until calibrated against physical measurements.

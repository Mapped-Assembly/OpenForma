# MJCF-backed workcell execution

Workcell simulation defaults to `execution_requirement: "contact-physics"`.
It fails closed unless the package binds `forma.mujoco-joints` and supplies a
matching `workcell.physics.configuration`. Explicit `"kinematic-preview"`
selects the old ideal adapter. This is a deliberate migration: archived ideal
examples now opt in; physics-required tasks cannot downgrade during execution.
The generic capability requirement applies to arbitrary scenes, not robot names.
AGENTS.md requires explicit user authorization before choosing a robot preview.

## Declaration and host boundary

`physics.configuration` uses the existing `forma.mujoco-joints` v1 contract:
MachineDefinition, pinned MJCF/artifacts and unique joint/actuator bindings.
`physics.bodies` maps every interaction entity to a native body name plus an
optional rigid `body_from_geometry_mm` transform (identity by default).
Initial native and declared poses must agree. Actors must bind to their native
joint bodies; fixed entities cannot bind below dynamic joints. Movable payloads
require free joints, and every moving entity requires enabled collision geometry.

`physics.grippers` maps each grasp actor to at least two native finger bodies.
`allowed_contact_pairs` lists permitted native body-name pairs. Unlisted
penetrating contact is a fault. Even allowed contacts cannot exceed
`maximum_penetration_mm` (default 2 mm). This does not design a collision-free
path: it detects prohibited contact during execution. Model geometry and
contact-policy completeness remain engineering responsibilities.

The local file CLI provides the request's parent directory as the trusted package
root. Remote tool JSON and stdin cannot select a filesystem root; a trusted host
must pass `package_root` to `process_runtime_tool`. Existing asset verification
rejects changed hashes, escaping paths, unpinned dependencies, includes and plugins.
No downloadable Python or adapter code is evaluated.

```bash
python -m forma_core domains process-runtime \
  examples/process_runtime/mujoco-rotor/request.json --output /tmp/rotor-trace.json
```

## Execution and evidence

MachineRuntime retains ownership, leases, target rates, completion dwell and
actual feedback gating. The existing MuJoCo adapter receives controls and steps
the model; no post-initialization qpos assignments implement motion. A step
observer checks observed operational joint bounds, speed, and declared contact
policy at each solver step. Limits have explicit small numeric tolerances;
MuJoCo constraint compliance is not represented as an absolute hardware stop.

Sequential phase targets that rotate a joint more than
`maximum_target_rotation_degree` (default 180 degrees) are rejected before
arming. `nearest_revolute_target` helps authors choose the closest equivalent
angle inside declared stops; execution does not silently rewrite commands.
This guard detects the V1 -112 to +209 degree regression. Intentional longer
turns require a declared policy change and suitable native travel limits.
Acceleration/jerk planning is not supplied by this runner.

The interaction ledger reads all poses from MuJoCo, including free payloads.
Grasp requires geometric anchors and force-bearing contact with two declared
finger bodies. Carried payloads must maintain declared translation/rotation
slip tolerances and finger contacts. Release requires receiving support anchors
and force-bearing contact. Symbolic grasp/release does not create a weld or
change body poses. Native transmissions replace synthetic kinematic mechanisms;
initial ideal retention is unsupported. These tests are necessary evidence, not
a complete grasp-stability or fastening-strength proof.

Traces carry adapter/configuration identity, artifact hashes, engine version,
solver-step count, native poses and contact data. Faults stop the process and
preserve the failed state and reason. A low-effort stall cannot become a completed
action. The renderer checks required fidelity and exact execution provenance in
addition to the existing request/trace/geometry hashes. Hashes provide integrity,
not cryptographic attestation against a malicious producer.

`physical_verification: "not_run"` refers to real-world experiments. The separate
fidelity and interaction fields describe the simulation actually run. Native
physics is not certification, model validation, anatomical validation, balance,
fastener design, or proof of physical task completion.

## Tests

`tests/projects/test_physics_workcell.py` exercises a generic rotor fixture,
independent of the exosuit. It covers fail-closed adapter selection, native pose
feedback, receipt rejection, trusted roots, tampering, angle wrapping, bounded
joints, actuator stalls, collision faults, collision-geometry removal, mismatched
body bindings, and unsupported grasp claims. Existing process, interaction,
rigid-transfer and MuJoCo adapter tests remain applicable to explicit previews.

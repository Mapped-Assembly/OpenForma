# Native joint motion planning

The first #72 motion-planning slice wraps **OMPL 2.0.1 RRTConnect** and the existing
declarative MuJoCo adapter. It searches a joint-space polyline in an isolated,
hash-pinned rigid scene and checks native contacts. It does not execute the result.

```bash
pip install 'openforma[motion-planning]'
python -m forma_core machine plan-joints-schema
python -m forma_core machine plan-joints bundle/machine.json request.json --output path.json
```

For source checkouts, install `pip install -e '.[motion-planning]'`. The feature is
optional; schema inspection does not import OMPL or MuJoCo. Missing backends return
structured `unavailable` findings. Native CI currently exercises Linux/Python 3.12.

## Request and result

Supply the exact normalized `MujocoJointConfiguration.sha256`, complete `start` and
`goal` coordinate maps, and a positive `resolution` per axis. Coordinates and
resolution use each MachineDefinition axis unit (mm or degree). `timeout_s` and
`max_checks` bound search; the check budget includes independent output validation.

The CLI returns JSON and exit 0 for `status=planned`, or exit 2 with structured
findings. `plan_joint_path(configuration_path, JointPlanRequest)` is the Python API.
Reports include native joint IDs, units, input/request fingerprints, backend
versions, checked-state count, a source-bound result hash and sparse waypoints.
Only exact OMPL solutions are considered. Every returned segment is independently
resampled at no more than the requested spacing in each axis before publication.

The planner uses normalized bounded joint coordinates so mixed mm/degree axes do
not share raw numerical distances. It uses native operational joint bounds and
reuses the existing adapter's artifact, actuator, unit and native-range checks.
OMPL's discrete validation is configured conservatively for the requested spacing.
Extremely fine spacing outside the bounded implementation is explicitly rejected.

## Collision and model scope

Supported scenes have only explicitly bound scalar hinge/slide joints and static
rigid obstacles. Unbound/free joints, mocap, equality constraints, flex and tendons
are unsupported. This excludes free payload manipulation and moving environments.
Disabled native contact checking or absent active mask coverage is rejected.

Validity queries use a separate `MjData` and `mj_fwdPosition`, with no `mj_step`,
feedback reads, actuator commands or live runtime access. Native contacts at or
inside their configured inclusion margin are forbidden. Existing MJCF masks,
parent-body filtering and explicit exclusions remain authoritative and visible in
the report's scope; the planner adds no exclusions. Collision-invisible geometry
and intentionally excluded pairs are not checked. Review that native collision
model before making a physical claim. Mesh collision fidelity remains MuJoCo's.

This is **sampled geometric checking**, not continuous collision detection. A
thin obstacle can fit between samples. Per-axis resolution is not a Cartesian
clearance guarantee. Nonzero native contact margins may help protect a planned
route from tracking error, but are not proof of dynamic clearance. Forces, speed,
acceleration, torque, braking distance, contact tasks and human safety are outside
this planner's claim. `execution_verified` and `continuous_collision_verified`
remain false even for a planned path.

No exact solution within the budget yields `unverified`, not "infeasible".
Native start/goal contact yields an endpoint-specific infeasibility finding.
Stale requests, invalid limits, tampered assets and changed input revisions block
publication. Requests are reparsed to reject mutations that bypassed validation.

## Execution handoff

The path is a proposal. Before adoption, verify the actual current state matches
the start, retain the same scene/configuration revision, run applicable readiness
and mechatronic checks, choose rates/completion criteria, and author waypoint
actions into a new MachinePackage. Execute through ordinary MachineRuntime leases,
arming, native controls, watchdogs and fresh feedback. Do not send the final goal
alone when the path detours. A host must detect state/scene changes and replan.

The runtime now accepts `op=path` through the ordinary v2 command protocol. It
references one existing parameterized position action rather than registering
temporary actions for each waypoint. See [runtime path dispatch](runtime-path-dispatch.md)
for authority, starting-state, revision, tracking and completion requirements.
The original planner regression also preserves explicit waypoint authoring as an
alternative. Neither establishes feasibility of every returned geometric path.

OMPL search is randomized and time-bounded; identical inputs need not return an
identical polyline. Preserve the actual path receipt for replay. Native libraries
and the temporary OMPL log-level change are process-global resources; serialize
planning calls or isolate them in separate worker processes. No live host endpoint
is added here.

## Audit and remaining roadmap work

Existing `control/actions.py` and `runtime.py` already own command interpolation,
authority and observed completion. They are unchanged. Existing SO-101 IK has a
robot-specific bounded workspace; rover kinematics/fleet exclusion are also scoped
to their adapters. Neither supplies a general planner for arbitrary MJCF machines.
The OpenCAD assembly adapter remains the geometry/binding owner. This module adds
an optional planner adapter and request/result artifacts, not a replacement IR or
new case-specific controller.

Generic endpoint site-pose IK is available through [tool planning](tool-pose-planning.md).
Pose constraints along the whole path, contact-aware manipulation, time parameterization,
and dynamic obstacles remain future work. The initial planner implementation was
independent of capability-discovery PR #77 and extended main #76.

References: [OMPL state validity and discrete motion checks](https://ompl.kavrakilab.org/core/stateValidation.html),
[OMPL Python bindings](https://ompl.kavrakilab.org/core/python.html),
[existing execution readiness](execution-readiness.md).

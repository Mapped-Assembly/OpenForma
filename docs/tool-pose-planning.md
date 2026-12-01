# Generic native tool-pose planning

`machine plan-tool` accepts a native site name, world position and orientation,
solves bounded joint targets with SciPy, then requests a contact-checked path from
the existing OMPL planner. Its output feeds the existing path dispatcher.

```bash
pip install -e '.[motion-planning,control]'
python -m forma_core machine plan-tool-schema
python -m forma_core machine plan-tool bundle/machine.json tool-request.json --output tool-plan.json
```

The typed Python API is `plan_tool_pose(configuration, ToolPlanRequest)` in
`forma_core.control.tool_planning`. Schema inspection does not load numerical
backends. SciPy is declared in the optional motion-planning extra; the runtime's
final native pose check itself does not import the optimizer.

## Explicit native inputs

Use the exact configuration SHA, complete joint `start` and per-axis `resolution`
maps from joint planning. `target` contains:

- `site`: an existing named MJCF site, resolved in the pinned model.
- `frame`: `world` only in this version.
- `position_mm`: three finite world coordinates.
- `quaternion_wxyz`: four finite components with unit norm; no guessed Euler order.
- `position_tolerance_mm`: Euclidean translation-error limit.
- `orientation_tolerance_degree`: shortest rotation-error magnitude limit.

The two signs of a unit quaternion represent the same orientation. Invalid
quaternions, missing sites, incomplete axes, invalid starts and stale revisions
remain explicit blockers. A site must be declared in the native model; this change
does not invent CAD tool frames, add sites automatically or modify adapter handlers.

## Solver and planning behavior

The implementation uses `scipy.optimize.least_squares(method='trf')` with bounded,
normalized operational joint coordinates. Forward kinematics and quaternion errors
come from MuJoCo. Translation and rotation residuals are scaled by their declared
tolerances. This is generic over supported scalar hinge/slide layouts and native
site transforms; no robot name, axis order, link length or workspace is hardcoded.

The first seed is the declared start. Additional seeds use a local NumPy generator
and explicit `random_seed`. `seeds`, `max_evaluations`, `timeout_s`, `path_timeout_s`
and `max_checks` bound the searches. The evaluation counter includes finite-difference
residual calls. Model loading/validation overhead is outside solver time budgeting.
OMPL still has its independently randomized search; pin the returned path for replay.

A converged optimizer result is checked against both actual pose tolerances, then
passed to the existing `plan_joint_path`. A colliding endpoint, invalid start or
failed path is never promoted to a successful tool plan. Other seeds may be tried
within the same total budget. Attempts preserve pose errors and path findings.
Final artifact/configuration checks prevent publication after input changes.

Failure to find a solution is `unverified`: a bounded local numerical search cannot
prove a pose globally unreachable. This includes unsupported orientations of an
underactuated mechanism and budgets that are too small. Findings distinguish invalid
inputs, missing backends, native physical contract failures and unsuccessful search.

Only isolated `MjData` is modified for queries. No `mj_step`, live joint-pose
override, action registration, ownership acquisition or implicit actuation occurs.

## Native execution handoff

For a `planned` report, send its `joint_request`, `joint_plan` and `target` through
the existing explicit owner/lease protocol:

```python
receipt = client.tool_path_and_wait(
    "position",
    tool_plan,
    tracking_tolerance=axis_tracking_limits,
)
```

The named all-axis parameterized position action already belongs to the package.
The caller explicitly claims and arms before this call and selects appropriate
rates, joint completion and tracking requirements. The helper maintains ordinary
external heartbeats; interruption remains terminal.

Admission independently checks the final native site pose against `tool_target`.
After all waypoint actions complete, the dispatcher checks actual native site
position and orientation using the same final feedback sample. `tool_evidence`
records the observed world pose, both errors, provenance and feedback sequence.
If either tolerance fails, the path fails with `path_tool_feedback_mismatch` even
when every joint action completed. Tight tool tolerances may require tighter joint
completion criteria and suitable settling time; the dispatcher never loosens them.

Omitting `tool_target` deliberately retains ordinary joint-path semantics and makes
no tool-pose completion claim. Preserve it when the user's requirement is a pose.

## Scope and evidence

The same static, fully bound rigid-scene restrictions as joint planning apply.
Free payloads, dynamic obstacles, grasping, contact manipulation, loop constraints,
hardware actuation and force/torque feasibility are outside this slice. Position
and orientation are endpoint requirements, not Cartesian straight-line or whole-path
orientation constraints. A path remains discretely sampled, not continuously safe.

Tests cover a mixed linear/rotary XY-yaw stage and a distinct three-revolute serial
arm, unreachable translation, unattainable orientation, colliding targets, absent
sites, revisions, invalid quaternion data, search budgets and quaternion sign.
The stage traverses a native obstacle detour and completes with final tool feedback;
a stricter goal fails despite completed joint actions. Saved evidence is under
`docs/evidence/issue-72-tool-pose/`.

Implementation audit: the old SO-101 IK remains scoped to that adapter; generic
tools use explicit model sites. Existing action resolution, OMPL collision queries,
path authority and completion remain their owners. This adds no controller or domain IR.

References: [SciPy bounded least squares](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.least_squares.html),
[MuJoCo quaternion and kinematic functions](https://mujoco.readthedocs.io/en/stable/APIreference/APIfunctions.html).

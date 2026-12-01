# Runtime path dispatch

`op=path` connects the #78 native joint planner to the existing MachineRuntime.
An owner submits one path command naming one registered position action. The
runtime maps every waypoint onto that action's parameters and advances only after
its existing fresh native feedback, dwell and observation conditions complete.
It does not register actions, create another controller, claim control or arm.

## Required package and command

The installed adapter must be the supported `MujocoJointAdapter`. The registered
action must use `move`, cover every machine axis through one parameter per axis,
have no fixed targets, and require simulated position completion. Its parameter
bounds, units, rates, completion tolerance, observations, dwell and timeout remain
authoritative. Declare this reusable action once in the normal MachinePackage.

After explicit claim and arm, use the existing command transport:

```python
result = client.path_and_wait(
    "position", request_json, report_json,
    tracking_tolerance={"a": 1.0, "b": 1.0},
    start_tolerance=0.0001,
    timeout=120.0,
)
```

Axis names and tolerances above are illustrative; use the actual machine's axis
units and requirements. The equivalent packet uses `op="path"`, `action_id`,
`request`, `report`, `tracking_tolerance`, `start_tolerance`, and the ordinary v2
session/lease/sequence fields. Acceptance returns `path_run_id`.

For a planned tool pose, also pass `tool_target` from `machine plan-tool` and its
`joint_request`/`joint_plan`. Admission checks that the last waypoint satisfies
that native site pose. Completion then independently checks the actual native site
position and orientation after the final fresh joint-action receipt. A tool mismatch
fails the path even if all joint actions completed. See [tool pose planning](tool-pose-planning.md).

Read `/api/control/v2/machines/{machine_id}/paths/{run_id}`, `client.path_result`,
or the additive telemetry `path` field. The receipt includes original plan/model/
package fingerprints, validated-state count, waypoint progress and each ordinary
action receipt. `completed` requires every waypoint's native completion evidence.
No successful route is inferred merely from command interpolation finishing.

## Acceptance checks

- Parse and revalidate request, report, package and action bindings.
- Require a complete exact path, unchanged request/report fingerprints, matching
  native configuration, joint IDs and units, and exact requested endpoints.
- Rebuild a separate native model from pinned assets and compare its compiled
  model hash with the installed model. This catches live obstacle/drive mutations.
- Independently sample every submitted segment against native contacts/margins.
  Recomputing an unkeyed report hash cannot bypass collision checks. Hashes provide
  integrity/provenance, not authentication of an external planner.
- Validate all waypoints against existing action parameters and operational limits.
- Require commanded position and fresh simulated feedback at the path start.
  `start_tolerance` is positive and at most 0.1 in each axis's declared unit.
- Require one positive tracking tolerance per axis, no larger than that axis's
  planning sample resolution. This remains an explicit acceptance parameter, not
  a proof of continuous clearance.
- Refresh feedback, watchdog and lease after validation. Expensive checking cannot
  renew expired authority. Reports are limited to 1,000 points and validation to
  100,000 samples or the lower declared budget.

The fingerprint includes validator sources. Replan after relevant source upgrades;
old reports are deliberately not accepted merely because their endpoints match.
Validation happens on the serialized host control loop; larger models may exceed
lease/watchdog budgets and be rejected. A future offline admission cache could
reduce this cost without weakening the final live-state checks.

## Execution and interruption

Every segment uses the same existing `ActionExecution.prepare`, coordinated move
interpolation, native adapter control and `ActionExecution` completion rules.
The accepted command sequence is retained on the child receipts; the dispatcher
does not invent external sequence numbers or lease renewals.

Clients must continue heartbeats. The standard client helper does this while
waiting, just like `act_and_wait`; the runtime itself never manufactures traffic.
Read-only polling does not renew a lease or watchdog. A client timeout sends hold.

Hold, disarm, manual move/jog/action, release and takeover interrupt the route.
Native faults, watchdog loss, changed compiled model/configuration/package/action
bindings, or tracking deviation stop future dispatch. During tracking checks,
observed joint positions must remain within the explicit bounds around commanded
positions. No automatic resume, skipped waypoint or replan occurs. Current native
fault and hold semantics remain authoritative; geometric planning does not create
a new physical stopping guarantee.

The guard compares the compiled in-memory model, not files on disk on every tick.
Pinned artifacts are checked at admission; an edited disk file does not hot-reload
the active simulation. Replacing an adapter still requires release/disarm and a
new explicit command. Host restarts retain no active route to resume.

## Scope

Static, fully bound scalar-joint native simulations only. Dynamic
obstacles, free payload manipulation, continuous collision guarantees, hardware
execution and process resource scheduling remain separate work. Planning may still
fail dynamically, so native guards and observed completion cannot be omitted.

Tests exercise native detour completion without registry changes, malformed and
forged paths, starting-state and model mismatches, control interruptions, watchdogs,
tracking/adapter faults, action timeout, expired validation authority and the actual
HTTP command/readback interface. See the saved evidence under
`docs/evidence/issue-72-path-dispatch/`.

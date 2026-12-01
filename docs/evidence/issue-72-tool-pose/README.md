# Generic tool-pose evidence

Base: merged #79 (`dcd80e7`). This slice connects world-frame native site poses to
bounded IK, the existing joint-path planner and the existing runtime dispatcher.
No robot-specific controller or live pose override is introduced.

## Saved results

| Case | Verified scope | Recorded outcome |
| --- | --- | --- |
| XY-yaw stage | Tool pose → IK → obstacle detour → registered action → native tool feedback | Five waypoints completed; translation error 0.000536 mm; orientation error below 0.000001 degree |
| Three-revolute serial arm | Different joint topology; endpoint position/orientation and native checked path | Planned pose (168.904891, 36.942721, 0) mm, yaw 30 degrees |
| Strict tool goal | Joint completion cannot substitute for the declared tool tolerance | All four joint actions completed, but path failed: 0.000517 mm native error exceeded 0.000001 mm tool tolerance |

Stage target: (70, 0, 0) mm and yaw 30 degrees. Positive tool tolerances are 0.1 mm
and 0.1 degree. These are numerical native-model results, not physical accuracy
claims. The serial arm case is kinematic planning evidence only, not dynamic arm
execution. Randomized paths differ between runs; no timing or speed comparison is
made between the positive and strict-goal cases.

Each folder retains its hash-pinned MJCF/configuration and result. Stage result
files include the original request, combined IK/path report, actual path receipt,
all child-action receipts and native tool evidence. The final feedback sequence
links tool completion to the runtime's observed state.

Reproduce from the repository root with `.[motion-planning,control]` and pytest:

```bash
PYTHONPATH="$PWD" python3 docs/evidence/issue-72-tool-pose/evaluate.py
```

The evidence harness uses existing declarations and runtime commands from the
integration tests; it does not introduce production task logic. Reproduction
replaces saved reports with new randomized path results.

## Validation

Python 3.12.14, SciPy 1.17.0, OMPL 2.0.1, MuJoCo 3.3.7, pytest 9.2.0.

```bash
PYTHONPATH="$PWD" python3 -m pytest tests/control \
  tests/projects/test_process_runtime.py tests/projects/test_workcell_execution.py -q -ra
```

Broad run: **231 passed, six optional SO-101 skips, 11 subtests passed**. After
adding the client wrapper and its obligation-preservation test, the final tool/client
selection passed **17 tests and two subtests**. Total distinct passing tests across
those runs: **232**. Exact logs are included. The AnyIO warning is unchanged.

Fourteen new cases cover independent topologies, unreachable translation,
unattainable orientation, colliding endpoints, absent sites, stale revisions,
invalid quaternion data, solver budget, no stepping/actuation during planning,
native completion, a final tool mismatch despite joint completion, equivalent
quaternion signs, CLI output and preserving tool obligations in the client.

The first native execution attempt exposed unstable gains on the fixture's small
rotary inertia. The declared rotary servo gains were corrected; physical guards
were retained. No production validator or failure threshold was loosened.

## Remaining scope

Endpoint pose constraints only. No Cartesian straight-line guarantee, whole-path
orientation constraint, collision continuity, free-payload manipulation, dynamic
obstacle planning, hardware certification or global unreachability proof. Numeric
search exhaustion remains unverified. Native sites must already be declared; CAD
tool-frame generation is not added by this change.

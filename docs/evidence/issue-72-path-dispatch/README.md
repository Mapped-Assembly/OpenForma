# Native runtime path-dispatch evidence

Base: merged #78, `97741d6` (the full parent SHA is retained in git history).
The previous planner required the author to turn its output into separate actions.
This change dispatches one route through a single already-registered parameterized
position action, preserving native feedback and runtime authority.

## Recorded native result

The same pinned XY obstacle fixture used for #78 was replanned against the current
validator sources. `inputs/` contains the scene, configuration, reusable package
and request. `plan.json` contains the actual randomized route; `execution.json`
contains the path receipt, each native waypoint action receipt and sampled feedback.

- One accepted `path` command; one registered action (`position`).
- Six waypoint executions completed with fresh native feedback.
- Goal: (70, 0) mm. Final observed position: (70.00394, 0.02649) mm.
- Completion tolerance: 0.1 mm; native elapsed time: 20.52 s.
- Package hash and registered action set unchanged throughout execution.
- External test-client heartbeats maintained authority. The dispatcher did not
  acquire ownership, arm, generate heartbeat traffic or override native poses.

These are simulated positioning results, not hardware or material-transfer claims.
The route differs from the original #78 receipt because OMPL search is randomized.
No speed comparison is claimed.

Reproduce from the repository root after installing `.[motion-planning,control]`
and `pytest httpx`:

```bash
PYTHONPATH="$PWD" python3 docs/evidence/issue-72-path-dispatch/evaluate.py
```

This evidence harness uses the public runtime command and declaration fixture from
the tests; it does not contain a second controller. Reproduction replaces the
saved plan/receipts with a fresh randomized run.

## Tests

Broad selection:

```bash
PYTHONPATH="$PWD" python3 -m pytest tests/control \
  tests/projects/test_process_runtime.py tests/projects/test_workcell_execution.py -q -ra
```

Result: **216 passed, six optional SO-101 skips, 11 subtests passed**.
Two additional cases were then added (waypoint timeout and authority expiry during
validation): final path suite **25 passed**. This is **218 distinct passing tests**
across the two runs. Logs are preserved alongside the inputs.

Coverage includes unchanged action registries, actual native completion, wrong
starts, altered report hashes, colliding paths with recomputed hashes, changed
configuration/model, invalid tracking bounds, absent actions, hold/disarm/manual
commands/release/takeover, watchdog loss, active model/package mutations, tracking
deviation, adapter failure, absent completion evidence, lease/sequence enforcement,
action timeout, slow validation, and the real HTTP command/receipt endpoints.

Environment: Python 3.12.14, OMPL 2.0.1, MuJoCo 3.3.7, pytest 9.2.0. The warning is
from the existing AnyIO pytest plugin. Native CI now requires planner/simulator
imports and exercises both planning and dispatch tests with HTTP dependencies.

## Limits

Static, fully bound native joint simulations only. Admission resamples the submitted
polyline; continuous collision clearance, dynamics and physical stopping guarantees
remain outside the path receipt. Tracking tolerances are explicit requirements,
not inferred safety margins. Large-model admission latency can expire authority;
the command then rejects rather than refreshing authority implicitly. Compiled-model
hashing on the control loop is conservative and has not been throughput-benchmarked.

Generic task-space IK, dynamic obstacles, hardware execution, process resource
coordination and automatic replanning/resume are not implemented by this change.

## CI follow-up: run 46628858705

The native planning job passed 41 tests but failed while constructing the fixture
for `test_active_failure_stops_dispatch[package]`. A fresh randomized planner call
returned `blocked`; the test never reached the package-mutation assertion. The
old assertion discarded findings, so that CI log cannot distinguish search-budget
exhaustion from independent path rejection. Two local runs totaling 2,300 searches did not reproduce
the blocked outcome; no production cause is asserted from that alone.

Dispatcher tests now replay the recorded native-valid route in
`tests/control/fixtures/xy-planned-route.json`. The dispatcher independently checks
the route against native geometry on admission, just as before. The test refreshes
the source fingerprint without changing the recorded coordinates. Actual randomized
search stays in the planning integration tests and in this evidence reproduction
script (`Harness(..., search=True)`); a failed search now prints its full report.
Fifty repeated package-mutation cases passed with the recorded fixture.

The same workflow also exposed a Windows readiness-report bug: transitive artifact
keys used `bundle\\mesh-0.stl` instead of portable `bundle/mesh-0.stl`. Generated
relative artifact and mechatronic-sidecar labels now use `Path.as_posix()`.
The existing native package readiness regression verifies the transitive key.

Affected local suites: **57 passed** (planning, path dispatch and readiness), saved
in `ci-fix-tests.txt`. Native Windows verification requires the GitHub runner;
local Linux results alone do not establish that outcome.

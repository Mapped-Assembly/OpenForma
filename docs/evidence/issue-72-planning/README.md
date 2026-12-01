# Matched native motion-planning evidence

Base: main #76, `aa38a460bc0e011a60a663cfb5354281d5611c31`.
This work is independent of the still-open capability-discovery PR #77.

Both trials use the identical pinned XY machine, obstacle, payload geometry,
native timestep, contact margin, physical guards, start/goal, rate limits and
completion rule. The only changed command sequence is the explicitly authored
OMPL waypoint route. Both trials use ordinary MachineRuntime actions and actual
native feedback; neither changes live poses directly.

| Trial | Outcome | Final native position (mm) | Native elapsed time |
| --- | --- | --- | --- |
| Straight command | Failed: adapter fault at obstacle | (-22.7987, 0) | 5.33 s |
| Planned detour | All five waypoint actions completed | (69.9999, 0.0264) | 17.30 s |

The goal is (70, 0) mm; completion tolerance is 0.1 in each axis. Times are
simulated elapsed times, not a speed comparison or performance benchmark.

![Actual native traces on the same fixture](matched-paths.svg)

`inputs/` preserves MJCF, its pinned native configuration and planning request.
`plan.json` preserves the actual randomized path, sampling resolution, source and
configuration fingerprints, backend versions and check count. `execution.json`
preserves both action receipts, faults and sampled native feedback traces.

Reproduce from the repository root after installing `.[motion-planning]`:

```bash
PYTHONPATH="$PWD" python3 docs/evidence/issue-72-planning/evaluate.py
```

Reproduction searches a new path and rewrites the JSON receipts; OMPL is randomized,
so its route and number of waypoints can differ. The SVG and table above describe
the committed receipts. `evaluate.py` is an evidence harness that explicitly authors
actions through existing contracts, not production path dispatch or a controller.

## Validation

Environment: Python 3.12.14, OMPL 2.0.1, MuJoCo 3.3.7, pytest 9.2.0.

- Broad control + process-runtime + workcell regression: **190 passed, six optional
  SO-101 skips, 11 subtests passed**.
- Final planning suite after three additional negative tests: **17 passed**.
- Total distinct selected tests passing across these runs: **193**.
- Native tests cover XY detouring and a separate serial hinge/slide topology with
  degree/mm units. Negative cases cover endpoint contact, bounds, incomplete axes,
  stale revisions, disabled contacts, free bodies, tampered assets, search/check
  budgets, unavailable OMPL, mutation bypasses and changed files during planning.
- A read-only test forbids `mj_step`, adapter `read` and `apply` during search.
  The resulting path is independently sampled more finely against native contacts.
- A positive test explicitly adopts waypoints into MachinePackage actions and
  requires native feedback completion through unchanged runtime authority checks.

Logs preserve exact commands' test outcomes. The warning comes from the existing
AnyIO pytest plugin's deprecated pytest API. Dedicated Linux CI installs both
backends and requires their imports before running planning tests.

## Limits

This verifies one simulated obstacle detour and generic contract/negative cases.
It does not establish a complete task-space planner, live path dispatcher, dynamic
obstacle policy, grasp/material transport, continuous collision guarantee, hardware
validity, or measured engineering-time/token savings. Native collision filters and
model fidelity remain authoritative. A geometric plan can still fail dynamically;
the runtime's guards and observed completion remain necessary.

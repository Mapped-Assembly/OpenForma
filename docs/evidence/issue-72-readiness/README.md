# Issue 72: Step 1 evidence

Baseline: merged #73, `aaceac89632e53a8b5ac944c97b5be1fcec9264c`.
Implementation: source tree containing this report; reports bind validator source and artifact hashes.

The full control suite passed **91 tests, 6 skipped, 11 subtests**. Fifteen new tests cover the preflight contract. See `control-tests.log`.

Replayed initialization checks on 64 preserved cases: **41 ready, 22 blocked, 1 not applicable**. The inapplicable original case did not produce a CAD declaration. These are initialization results, not action results; dynamic failures can legitimately initialize. The five named reports additionally show the original baseline machines; the conveyor report explicitly requires a free payload and blocks its fixed declaration.

`results.json` retains all findings, requirements, scope, dependency versions, content fingerprints and measured per-case wall times. `evaluate.log` records aggregate wall time (about five seconds in this environment, including first import). No authoring/token savings or time-to-successful-task claim is made.

Independent missing mapping/file/drive declarations now produce three diagnostics in one report before native work. Previously the CAD build raised its first ValueError. Native physical checks retain their existing dependency order; this does not discover every defect simultaneously. Existing physics guards and actual task regressions remain enabled.

## Reproduce

Use the baseline archives linked in [Step 0](https://github.com/Mapped-Assembly/OpenForma/blob/9767b594942772d1525357fed66acdce2ef6d77f/docs/evidence/issue-72/README.md). Extract their stress71 and correction folders into a common working directory. Install this PR source with the native dependencies at the versions recorded in results.json. Copy evaluate.py into an evidence directory in that working directory and run it with this source on PYTHONPATH. The script reads preserved request/STEP inputs and writes reports beside itself; it does not rerun actions.

Run `python -m pytest tests/control -q` from the repository for the deterministic contract and existing execution regressions.

## Blocking diagnostics observed

Counts can exceed blocked cases when independent defects coexist.

| Code | Count |
|---|---:|
| `drive_missing` | 1 |
| `drive_unknown` | 1 |
| `joint_topology` | 1 |
| `neutral_gravity_effort` | 2 |
| `physical_penetration` | 7 |
| `schema.extra_forbidden` | 1 |
| `schema.float_type` | 1 |
| `schema.greater_than` | 1 |
| `schema.value_error` | 1 |
| `step_file_missing` | 1 |
| `step_mapping_missing` | 1 |
| `step_path_invalid` | 1 |
| `unsupported_concave_collision` | 3 |

See [execution-readiness.md](../../execution-readiness.md) for prior-contract audit, API and limitations.

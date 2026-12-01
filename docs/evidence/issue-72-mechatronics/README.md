# Issue 72: first mechatronic coherence checks

Baseline: merged #74, `c13465b2262634eb9f4d89558a6747889b7834a5`.

This experiment compares **native-only versus explicitly required mechatronic
checks on identical native inputs**, using the new evaluator. It is not a speed
comparison against an old checkout. All 12 cases initialize; the new requested
scope passes the valid synthetic declaration and blocks all 11 negative controls.
No machine is stepped or actuated. A native-only ready result never claimed
hardware compatibility; the new scope detects errors that scope did not check.

| Declaration | Native initialization | Requested mechatronic scope | Primary blocker |
|---|---|---|---|
| valid | ready | ready | None |
| missing-chain | ready | blocked | drive_chain_missing |
| unknown-gear | ready | blocked | drive_rating_unknown |
| gear-overload | ready | blocked | transmission_torque |
| motor-overcurrent | ready | blocked | motor_continuous_current |
| motor-overspeed | ready | blocked | motor_speed |
| driver-overcurrent | ready | blocked | drive.motor_current |
| supply-overload | ready | blocked | electrical.power_overload |
| understated-load | ready | blocked | driver_load_understated |
| stale-machine | ready | blocked | machine_revision |
| unsupported-bldc | ready | blocked | drive_model |
| unsourced-motor | ready | blocked | motor_estimate_unknown |

`results.json` includes complete input declarations, MJCF, both reports, input and
validator hashes, dependency versions and combined inspection wall time per case.
The motor/driver/supply/transmission numbers and source references are synthetic.
No vendor document, load requirement, hardware performance or safety is verified.

Reproduce from this repository with its native dependencies:

```bash
PYTHONPATH="$PWD" python docs/evidence/issue-72-mechatronics/evaluate.py
python -m pytest tests/control tests/projects/test_electronics_engineering.py -q
```

The generator uses the native fixture in `tests/control/test_mechatronics.py` and
changes declarations only. Production behavior does not refer to fixture names.
The test suite additionally exercises two outputs sharing one supply, shorts,
missing return paths, nonfinite/unknown ratings, changed sidecars, schema and CLI
behavior. Final counts are in `tests.txt`.

[Supported model and limitations](../../mechatronic-coherence.md). The remaining
linear, BLDC, stepper, regeneration, transient thermal and hardware-validation
work is not closed by these results. No engineering-time or token savings were
measured; no demand was clipped and no physical guard was removed.

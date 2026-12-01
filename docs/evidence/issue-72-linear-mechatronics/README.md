# Issue 72: screw and belt drive compatibility

Baseline is merged #75 at `770e25051ae46b8c6ee0912c44ae3d6b6bfa58ab`, evaluated in a separate
Python process and checkout. Current reports bind evaluator-source and input
hashes. Both versions receive byte-identical native model and sidecar inputs.

All **22 native models initialize on the baseline**. Its old mechatronic schema
rejects the new linear-transmission declaration, so it reports no qualified
linear cases. This extension accepts the **two valid synthetic screw/belt
cases** and blocks **all 20 negative controls** with specific findings. This is
added declared-model support, not a claim that baseline physics accepted invalid
hardware or that motion has been verified.

| Case | Baseline requested scope | New requested scope | New primary blocker |
|---|---|---|---|
| screw-valid | blocked | ready | None |
| screw-missing-geometry | blocked | blocked | drive_rating_unknown |
| screw-force-overload | blocked | blocked | transmission_force |
| screw-input-overspeed | blocked | blocked | transmission_input_speed |
| screw-stroke-overrun | blocked | blocked | transmission_travel |
| screw-gearbox-overload | blocked | blocked | transmission_torque |
| screw-motor-overcurrent | blocked | blocked | motor_continuous_current |
| screw-motor-overspeed | blocked | blocked | motor_speed |
| screw-voltage-shortfall | blocked | blocked | transmission_input_speed |
| screw-low-efficiency | blocked | blocked | drive.bus_current |
| screw-unsourced-transmission | blocked | blocked | drive_rating_unknown |
| belt-valid | blocked | ready | None |
| belt-missing-geometry | blocked | blocked | drive_rating_unknown |
| belt-force-overload | blocked | blocked | transmission_force |
| belt-input-overspeed | blocked | blocked | transmission_input_speed |
| belt-stroke-overrun | blocked | blocked | transmission_travel |
| belt-gearbox-overload | blocked | blocked | transmission_torque |
| belt-motor-overcurrent | blocked | blocked | motor_continuous_current |
| belt-motor-overspeed | blocked | blocked | motor_speed |
| belt-voltage-shortfall | blocked | blocked | transmission_input_speed |
| belt-low-efficiency | blocked | blocked | drive.bus_current |
| belt-unsourced-transmission | blocked | blocked | drive_rating_unknown |

The complete native JSON, MJCF, electrical/transmission declarations and both
reports are preserved in `results.json`, along with versions and inspection wall
times. The ratings and supporting document references are **synthetic**. No
vendor/hardware evidence is supplied or verified. Neither benchmark version steps
physics. The full control suite independently retains its execution regressions.

Validation: **165 tests passed, 6 skipped, 17 subtests passed** across control and
electrical engineering; see `tests.txt`. Coverage includes hand calculations,
energy consistency, N/mm-to-Nm/rad conversion, independent gearbox/conversion
losses, shaft speed, force, travel, electrical headroom, unknown/nonfinite inputs,
a CAD-generated vertical carriage, mixed rotary/linear axes sharing a supply,
revision changes and no physics stepping during preflight.

Reproduce with the recorded dependencies and this checkout:

```bash
git worktree add --detach /tmp/openforma-75 770e25051ae46b8c6ee0912c44ae3d6b6bfa58ab
PYTHONPATH="$PWD" python docs/evidence/issue-72-linear-mechatronics/evaluate.py --baseline-source /tmp/openforma-75
python -m pytest tests/control tests/projects/test_electronics_engineering.py -q
```

The benchmark imports declaration builders from the tests and invokes public
preflight APIs; it adds no machine-specific controller or runtime. No time-to-task,
authoring-token savings, buckling, belt tension, braking, self-locking, thermal or
hardware validity is inferred. See [model scope](../../mechatronic-coherence.md).

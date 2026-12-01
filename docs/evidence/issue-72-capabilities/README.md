# Capability discovery evidence

Baseline: merged #76, `aa38a460bc0e011a60a663cfb5354281d5611c31`.
The five `inputs/*.json` files are unchanged action packages from the saved #76
native snapshot. Their raw and normalized package hashes are in `results.json`.
No geometry, action, actuator or payload redesign was made for this comparison.

| Package | Existing declared actions preserved | New unregistered position templates | Unsupported requests blocked |
| --- | ---: | ---: | ---: |
| Arm | 3 | 3 | 3 |
| Gantry | 3 | 3 | 3 |
| Packaging mechanism | 3 | 3 | 3 |
| Press | 3 | 1 | 3 |
| Three rollers | 1 | 3 | 3 |
| Total | 13 | 13 | 15 |

Each negative requests `grasp`, `seal`, and `transfer-material`. All remain
unsupported by these adapters. Axis/component names do not create capabilities.
The baseline already exposed declared actions through MachinePackage; the added
behavior is generic candidate derivation, prerequisite reporting and requested
capability diagnostics. No execution-time or motion improvement is claimed.

Reproduce the contract matrix from the repository root:

```bash
PYTHONPATH="$PWD" python3 docs/evidence/issue-72-capabilities/evaluate.py
```

These packages contain empty artifact lists. This matrix validates the saved
contracts, not their native mesh/XML files. Installed adapters are deliberately
unverified in this offline matrix. A separate test constructs a real mixed-unit
MuJoCo adapter, forbids `mj_step` and feedback reads during discovery, and checks
unchanged native time and joint positions. Another test proves a candidate cannot
dispatch until explicitly adopted into a new package, then completes through the
ordinary virtual runtime's lease and feedback protocol.

## Regression validation

Python 3.12.14, pytest 9.2.0, MuJoCo 3.3.7, NumPy 2.3.5, FormaCAD 0.2.5.

```bash
PYTHONPATH="$PWD" python3 -m pytest tests/control \
  tests/projects/test_electronics_engineering.py tests/projects/test_process_ir.py \
  tests/projects/test_process_runtime.py tests/projects/test_workcell_execution.py \
  tests/projects/test_interactions.py tests/projects/test_human_workcell_benchmarks.py \
  tests/projects/test_readiness_build.py -q -ra
```

The broad run passed 252 tests and 31 subtests, skipped six optional SO-101 tests,
and failed one MCP test because this fresh environment lacked `google-auth`.
After installing that dependency, the failed test plus all discovery and service
tests passed: **27 passed**. Thus all 253 selected tests passed across the two
runs; no source fix or test skip was used to hide the environment failure.
`broad-tests.txt` and `final-targeted-tests.txt` preserve both runs. The warning is
an existing AnyIO pytest-plugin deprecation under pytest 9.2.

The 20 discovery cases cover bootstrap without actions, exact native identities,
absent handlers/observations, adapter mismatch, IK presence without invocation,
physical versus simulated provenance, artifact tampering, revision changes,
candidate-ID collisions, explicit adoption, CLI output and native read-only behavior.
The service regression verifies the additive catalog without registering actions.
The control CI job includes the new discovery test file.

No human authoring-time, retry or token savings were measured. No hardware,
material-transfer, pressing-force, carton-sealing or planning result is established.
Those remain separate roadmap and task-verification obligations.

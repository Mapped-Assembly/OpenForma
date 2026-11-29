# Physical verification declarations

These files use one reusable policy schema. They do not add scene-specific checks.

- `audit.json`: all V1 checks, with no assumptions pre-acknowledged.
- `toy-car-assumptions.json`: explicitly acknowledges each abstract source in the
  existing saved toy-car model; pinned to its XML hash.
- `block-transfer-assumptions.json`: acknowledges prescribed axes and observed
  support/grasp relationships in the existing block-transfer workcell.
- `compare.py`: compares the same saved car trial and the unchanged block-transfer
  request against their baseline reports. It verifies that block motion and
  inventory do not change when the policy is added.

See [the scope, integration and comparison](../../docs/physical-causality.md).
V1 exposes missing physical justification; it does not fill it in or certify a
hardware mechanism. Momentum and energy balance remain unresolved.

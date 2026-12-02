# OpenForma 0.4.3

Release of current main, including changes through `5cd7ed9`.

## Install

```bash
pip install openforma==0.4.3
```

Requires Python 3.11 or newer. Python imports remain under `forma_core` and
`forma_cli`. FormaCAD 0.2.5 remains included by default.

For the packaged HTTP control host:

```bash
pip install 'openforma[control]==0.4.3'
openforma-control --machine-package /absolute/path/machine.json
```

## Highlights

- Packaged reusable control-v2 HTTP host and configurable `openforma-control` CLI.
- Negotiated state epochs and ordered full-state observations.
- Declarative shared physics worlds with pinned native instance bindings.
- CAD-to-MuJoCo bundles, execution readiness diagnostics, and rotary/linear
  mechatronic envelope checks.
- Read-only machine capability discovery, bounded native joint and tool-pose
  planning, and feedback-gated runtime path dispatch.
- ProcessRuntime composition of machine and manual steps with shared resource
  reservations.

Native simulation, planning, and declaration checks retain their documented
scope; they do not constitute physical verification.

## Packages

- Python: `openforma==0.4.3`.
- React GUI: `@isayahc/forma-gui@0.1.3` (independently versioned).

# OpenForma 0.4.4

Release of current main, including changes through `6653f0e`.

## Install

```bash
pip install openforma==0.4.4
```

Requires Python 3.11 or newer. FormaCAD 0.2.5 is included by default.

## Highlights

- Immutable local solid asset authoring with versioned declarations, native
  STEP/STL outputs, manifests, and integrity checks.
- Persistent passive workspaces with `forma start` and `forma status`.
- Pinned workspace component installation and agent connection configuration.
- Owner-authorized virtual runtime retirement and scene detach, including
  complete articulated assembly bindings and atomic guard removal.
- Project artifact version allocation and integrity regression coverage.

## Workspace requirements

The automatic workspace bundle targets Linux/WSL2 x86_64 with Python 3.12 and
Ubuntu 24.04-compatible system libraries. This release originally referenced a
separate FormaRust distribution. That path is superseded: current OpenForma
versions resolve their own version-specific release manifest and immutable
workspace archive. An explicitly reviewed manifest can also be supplied.
See [workspace installation](../workspace-installation.md).

Scene detach retains the documented virtual-only scope and physical-stop
verification requirements. See [scene runtime detach](../scene-runtime-detach.md).

## Packages

- Python: `openforma==0.4.4`.
- React GUI: `@isayahc/forma-gui@0.1.3` (independently versioned).

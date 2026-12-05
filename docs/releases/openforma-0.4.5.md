# OpenForma 0.4.5

Includes changes through `6834915`.

## Install

```bash
pip install --upgrade openforma==0.4.5
forma start --workspace ./my-project
```

The workspace bundle supports Linux/WSL2 x86_64, Python 3.12, and
Ubuntu 24.04-compatible native libraries.

## Highlights

- Unified release pipeline builds the Python package and workspace bundle from
  the same wheel, with pinned FormaRust and OpenIndustries revisions.
- Fresh-install, offline-cache, MCP scope, native asset, dashboard edit/save,
  and persistence acceptance checks gate workspace publication.
- Version-specific workspace components are published on the matching OpenForma
  release before the Python package is published to PyPI.
- Existing workspaces retain their component pins; new installations select
  the manifest matching their installed OpenForma version.
- The optional React GUI npm package now has a separate publishing workflow.

See [unified releases](../unified-release.md) and
[workspace installation](../workspace-installation.md) for details.

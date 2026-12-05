# General persistent workspace launcher

Epic: [#107](https://github.com/Mapped-Assembly/OpenForma/issues/107).

The first milestone adds the public `forma start --workspace PATH` and
`forma status --workspace PATH` entry points. They delegate lifecycle management
to the existing Rust-client supervisor; they do not add another scene store.

For the reviewed installed workspace bundle:

```sh
python3.12 forma-demo/run-forma.py start --workspace ./my-project
forma-demo/.forma-venv/bin/forma status --workspace ./my-project
```

The installed command infers its bundle when running from that bundle's Python
environment. Other installations use `--bundle PATH` or `FORMA_BUNDLE`. Automatic
binary/dashboard acquisition from `pip install openforma` is a later milestone.
Without the compatible client/components, the CLI reports how to install them.

Startup opens an empty scene or the exact saved workspace and automatically
connects its dashboard. CAD authoring remains available through the existing
job/publication APIs. No demonstration asset is generated, no machine control
host is started, and no lease is claimed or machine armed. Existing runtime guards
survive reopening and require explicit reconciliation before further execution.

Use **Save scene** for a durable checkpoint. Graceful shutdown also attempts a
revision-checked checkpoint; abrupt failure can lose unsaved layout edits. Invalid
or missing existing state fails without resetting the workspace. A duplicate start
returns the verified running workspace, while port conflicts never stop unrelated
services. `--no-browser`, `--port` and `--ui-port` are supported.

The initial target is Linux/WSL2 x86_64 with Python 3.12 and compatible native
libraries. The extracted archive, not a source checkout, is the acceptance target.
See the [FormaRust lifecycle contract](https://github.com/Mapped-Assembly/FormaRust/blob/main/docs/workspace-launcher.md)
for workspace layout and recovery limits. MCP/OpenCode auto-configuration is not
part of this first milestone.

See [automatic installation and MCP onboarding](workspace-installation.md) for the next milestone.

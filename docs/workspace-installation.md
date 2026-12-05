# Automatic workspace installation and agent connection

The installed CLI can acquire a reviewed Linux/WSL2 x86_64 Python 3.12 workspace
bundle without a git checkout, Rust toolchain, npm or a separately installed Node.
The bundle contains the native authoring environment, Rust service, dashboard and
existing OI Rust MCP adapter. System libraries must be compatible with Ubuntu 24.04.

```sh
forma start --workspace ./my-project
forma status --workspace ./my-project
forma agent-config --workspace ./my-project --write
```

The default distribution URL belongs to the installed OpenForma version's own
GitHub release: `openforma-v<VERSION>/workspace.json`. One OpenForma release builds,
tests and publishes the bundle before publishing the Python package. See
[the unified release guide](unified-release.md). No separate FormaRust release is
required. This pipeline takes effect with the first new release containing it;
OpenForma 0.4.4 retains its older URL.

Explicit reviewed distribution manifests remain available for development:

```sh
forma install --workspace ./my-project --manifest https://YOUR-DISTRIBUTION/workspace.json
```

Selection is pinned in `.forma/components.json`; completed installations are reused
from `~/.cache/forma/components/<sha256>`, including offline. `FORMA_COMPONENT_CACHE`
selects another cache location. Checksums are verified before extraction; unsupported
platform/Python, corruption and unsafe archive paths fail without activating a new
install. Downloads/bootstrap serialize across concurrent callers. Existing projects
never silently upgrade when a remote manifest changes. Use a new workspace to select
a different distribution in this first version; migration is not implemented.

`agent-config` prints an OpenCode V2 configuration fragment (`mcp.servers.forma`);
merge that entry into your existing configuration. It does not overwrite files.
See https://opencode.ai/docs/mcp-servers/ for the local server configuration. The
fragment uses the current interpreter and absolute workspace path. Keep that Python
environment installed. OpenCode V1 uses the server entry directly under `mcp`.

`forma mcp --workspace ./my-project` connects to an already-running verified workspace.
Each new MCP process resolves its current endpoint; reconnect the agent after a
workspace restart. It never starts a machine or downloads components. By default
writes are rejected. `--write` permits the existing scene/asset edit and save tools;
it grants no machine execution controls. The server exposes only the existing Rust
adapter, so agents and the dashboard share one scene authority. Agent configuration
is generated and protocol-tested; an actual OpenCode agent session is not automated.

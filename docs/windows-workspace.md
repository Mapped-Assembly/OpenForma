# Native Windows workspace

This change adds native Windows x86_64 with Python 3.12 to the same OpenForma
release flow. It requires a new release after the Windows PRs merge; 0.4.5 is
Linux-only. ARM Windows and the separate articulated demo are not supported yet.

In PowerShell, with Python 3.12 installed:

```powershell
py -3.12 -m pip install --upgrade openforma
forma start --workspace .\my-project
forma status --workspace .\my-project
forma stop --workspace .\my-project
```

No WSL, Rust compiler, npm or separate Node installation is required. `forma stop`
requests a checkpoint from the verified workspace launcher and waits for shutdown.
Ctrl-C also requests graceful shutdown. Force-closing a terminal does not promise
an unsaved checkpoint. Windows Job Objects contain service/authoring children;
closing a job terminates only its owned processes.

The installer selects `workspace-windows-x86_64.json` for Windows, retaining the
existing `workspace.json` Linux route. Each manifest pins its native archive by
checksum. Both platform bundles are built from the same Python wheel and must pass
fresh installation, MCP, native generation and dashboard persistence tests before
PyPI publication. Existing project component pins are not silently upgraded;
use a new workspace for the initial Windows release.

MCP onboarding remains `forma agent-config --workspace .\my-project --write`.
The generated command targets the same workspace as the dashboard; omit `--write`
for read-only access. Merge the printed configuration into OpenCode as documented
in workspace-installation.md.

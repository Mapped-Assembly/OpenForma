---
name: forma-hardware
description: Compile, validate, inspect, or generate safe low-voltage maker-electronics projects with Forma. Use for Hardware Intermediate Representation, BOMs, wiring, schematics, mechanical notes, and build instructions in Cursor, Grok Bot, OpenClaw, NemoClaw, OpenCode, Claude Code, or Codex.
---

# Forma Hardware

Use the host agent to author the design and Forma to normalize Hardware Intermediate Representation, apply deterministic electrical checks, and render diagrams. The host agent owns the conversation and the working project state; Forma owns accepted snapshots, deterministic validation, persistence, and display. None of the compile, validate, or render steps below transfer authoring ownership back to Forma — Forma never directs the agent's internal authoring steps. For CAD-capable workflows, use the Forma-owned OpenCAD adapter described in [references/cad.md](references/cad.md). Never replace a failed live generation with simulated output unless the user explicitly requests simulation.

## CAD dependency

When the user asks for a CAD model or STEP/STL export, prepare the managed
runtime before writing or running the model:

```bash
python <skill-directory>/scripts/cad.py setup
```

The setup command reuses compatible OpenCAD `0.2.4` installations only when native OCCT, rigid kinematics, spur gears, gear coupling, assembly identities and scene contracts are available. Otherwise it installs pinned OpenCAD commit `5cf1a47dda7b80fc6b5ac47a9f60f8d6030dba0f`. It verifies native OCCT before a generation job begins. Do not import OpenCAD from Forma's core package; use the adapter's
`build` command for model execution and export.

## Workspace

Use **OpenForma to build assets**, through its supported CLI, Python APIs, MCP
tools and managed adapters. Author asset declarations against OpenForma schemas,
then use OpenForma to validate, build/export and execute them as applicable. For
CAD, use OpenForma's managed OpenCAD/formacad adapter. Saving an independently
built asset into `/forma-workspace` does not satisfy this workflow. If a required
build operation is unsupported, report the capability gap before substituting a
custom generator or bypassing the OpenForma pipeline.

Initialize each new asset once. Allocate `/forma-workspace/assets/<asset-id>/v0`
with the helper below. It generates a UUID unless an explicit asset ID is supplied.
Keep the same asset ID for the entire asset lifecycle; never initialize a new
asset just because the user requests a revision.

```bash
PROJECT_DIR=$(python <skill-directory>/scripts/create_project.py)
ASSET_ID=$(basename "$(dirname "$PROJECT_DIR")")
```

Before editing an existing asset, reserve the next version:

```bash
PROJECT_DIR=$(python <skill-directory>/scripts/create_project.py --asset-id "$ASSET_ID" --next)
```

The allocator returns `v1`, `v2`, … using the highest existing numeric version plus
one, including failed attempts. Each directory starts empty: copy the needed source
inputs from the previous version, then author and regenerate outputs inside the new
`PROJECT_DIR`. Do not overwrite previous versions, link mutable files back to them,
or use names such as `final`, `fixed`, or `latest` as version directories. Keep JSON,
CAD source, meshes, renders, traces and validation evidence together in that version.
Use relative asset references within the version whenever supported.

For pip installations, the equivalent commands are `forma-workspace` and
`forma-workspace --asset-id "$ASSET_ID" --next` (also available via
`python -m forma_core.asset_workspace`). The default is the absolute root
`/forma-workspace`, not the current directory or `~/forma-workspace`. An explicit
`--workspace` override changes the workspace root; `assets/` is always appended.
It supports isolated tests or hosts requiring another root;
never silently fall back when permissions prevent writing the default root.

The directory asset ID is the stable local asset identity. A hosted compiler's
project/revision ID is separate linkage and must not rename or reinitialize the
local asset directory. Arbitrary agent shell writes are governed by these
instructions; the allocator does not sandbox the agent's filesystem access.

## Connect

Prefer the native `forma.*` MCP tools when available. Otherwise run the bundled standard-library client:

```bash
python <skill-directory>/scripts/forma.py tools
```

It reads `FORMA_MCP_URL`, defaulting to `http://127.0.0.1:8000/mcp`, and optional `FORMA_AUTH_TOKEN`. Read [references/configuration.md](references/configuration.md) if the server is not connected.

The bundled client also needs a running backend. When only local command execution
is available, follow [references/cli-only.md](references/cli-only.md) for local
validation, CAD builds, and migration planning instead of the MCP compile workflow.

## Author and compile

1. Keep the project within safe low-voltage educational or maker scope. Decline weapons, critical medical or life-support devices, mains AC, automotive control, and unsafe high-power battery requests.
2. Read [references/hardware-ir.md](references/hardware-ir.md), then author complete Hardware Intermediate Representation from the brief. Preserve stated power, dimensions, budget, environment, interfaces, and part preferences. Do not invent verified supplier availability or physical clearances.
3. Save the IR as `$PROJECT_DIR/forma-project.json`.
4. Call `forma.compile_project` with `project_ir` and the correct `authoring_agent` (`openclaw`, `nemoclaw`, `opencode`, `claude`, `codex`, or `other` for Cursor/Grok Bot). With the bundled client:

```bash
python <skill-directory>/scripts/forma.py compile "$PROJECT_DIR/forma-project.json" --authoring-agent openclaw --output "$PROJECT_DIR/compiled-project.json" --update-project
python <skill-directory>/scripts/forma.py compile "$PROJECT_DIR/forma-project.json" --authoring-agent nemoclaw --output "$PROJECT_DIR/compiled-project.json" --update-project
python <skill-directory>/scripts/forma.py compile "$PROJECT_DIR/forma-project.json" --authoring-agent opencode --output "$PROJECT_DIR/compiled-project.json" --update-project
```

When using the bundled client, add `--update-project` so the canonical local
manifest contains the returned compiled Intermediate Representation and can be uploaded later. The
client also writes `validation.json`, `wiring.mmd`, and `schematic.svg` beside
the manifest when those compiler artifacts are returned:

```bash
python <skill-directory>/scripts/forma.py compile "$PROJECT_DIR/forma-project.json" --authoring-agent opencode --output "$PROJECT_DIR/compiled-project.json" --update-project
```

When using a native MCP tool, replace the manifest's `project_ir` with the
returned `project_ir`, preserve the manifest wrapper and artifacts, and update
its `project_id` from the compiler response before uploading. Save returned
`validation`, `mermaid_code`, and `svg_schematic` values as local artifact
files and reference them from the manifest. Never leave the pre-compiled draft
as the uploadable project.

5. Fix practical agent-authored errors and compile again. Treat every `CRITICAL` finding as blocking.
6. Run `forma-oss status --path "$PROJECT_DIR"` before presenting the project.
7. Report artifact paths, power assumptions, major components, and remaining findings. Label the result as an AI-assisted prototype plan.

## Validate existing IR

Call `forma.validate_circuit`, or use:

```bash
python <skill-directory>/scripts/forma.py validate "$PROJECT_DIR/forma-project.json" --output "$PROJECT_DIR/validation.json"
```

## Optional server-side generation

Use `forma.generate_project` only when the user wants Forma's separately configured server-side LLM. Prefer host-authored IR plus `forma.compile_project` for normal OpenClaw, NemoClaw, and OpenCode work.

```bash
python <skill-directory>/scripts/forma.py generate "ESP32 plant monitor with an OLED" --output "$PROJECT_DIR/forma-project.json"
```

## Executable machines

When designing a controllable mechanism, also follow
[references/machine-packages.md](references/machine-packages.md). Author a
versioned `forma.machine-package` alongside the project: preserve native OpenCAD
component/joint identities, declare parameterized actions, bind a concrete
execution adapter, and specify observed completion criteria. Validate the package
and its referenced artifacts with `forma-core machine validate`. Exercise its
declared actions and retain runtime evidence before claiming operation is verified.
Static package validity, authored playback, ideal simulation, contact physics,
firmware SIL and hardware measurements are different evidence scopes.

## Firmware scaffold

After a project compiles, generate a deterministic PlatformIO firmware
scaffold — pin defines, bus initialization, driver stubs, and a build config
matched to the wiring. Call `forma.generate_firmware` with the same
`project_ir` you compiled (the optional `firmware` field pins the board;
otherwise the board is inferred from the controller part number), then write
each returned file under `$PROJECT_DIR/firmware/` beside the manifest,
preserving the returned paths:

```bash
python <skill-directory>/scripts/forma.py firmware "$PROJECT_DIR/compiled-project.json" --output "$PROJECT_DIR/firmware"
```

(With the native MCP tool, write `result.files` to disk yourself.) The tool
returns non-blocking `warnings` — report them, and treat every file as a
generated starting point for the host agent to extend, never finished control
logic. Regenerate instead of hand-editing.

The scaffold is also downloadable from the project's `/exports` manifest: the
`firmware` entry carries a `sha256` and a content-addressed
`/exports/firmware/{sha256}` URL for the single zip. The digest is stable for
the same IR, so re-downloading after unrelated project changes returns
identical bytes.

## Output integrity

Keep compiled JSON intact inside `PROJECT_DIR`. Do not expose credentials. Do not claim that diagrams, prices, availability, compatibility, or clearances were physically verified unless returned evidence establishes that.

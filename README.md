# OpenForma

**OpenForma is an open-source engineering workspace for designing machines and simulating how they work.** You and your AI agent can edit the same 3D scene, generate CAD, and run processes defined in JSON. Each run records the steps, observations, and material transfers you can inspect afterward.

[![PyPI](https://img.shields.io/pypi/v/openforma.svg)](https://pypi.org/project/openforma/)
[![License](https://img.shields.io/badge/license-MPL--2.0-blue.svg)][license]

[Quick start](#quick-start) · [Run an example](#run-a-block-transfer) · [Documentation][docs] · [Releases][releases]

[![A four-servo arm sorting a red block, with the simulated wrist camera view alongside the CAD assembly][arm-gif]][arm]

*In the [SG90 sorting example][arm], a simulated wrist camera locates the red block and the arm follows a scripted path to the tray.*

## Quick start

Use **Python 3.12** in a virtual environment on x86-64 Windows, Linux, or WSL2. Linux and WSL2 need Ubuntu 24.04-compatible libraries. The package handles runtime and dashboard setup without a repository checkout, Rust compiler, or separate Node.js installation.

```sh
python -m pip install --upgrade openforma
forma start --workspace ./my-project
```

The first launch downloads and verifies the components for your release, then opens an empty 3D scene in your browser. Use **Save scene** to checkpoint your edits. Run the same start command to reopen the project with its saved scene and pinned components.

Keep the launcher running. In a second terminal with the same environment and working directory, check the workspace or connect an agent.

```sh
forma status --workspace ./my-project
forma agent-config --workspace ./my-project
```

Copy the printed MCP server entry into your [OpenCode configuration][install]. Access is read-only by default. To allow scene and asset edits, generate the entry with `forma agent-config --workspace ./my-project --write`. Machine control requires a separate connection.

Try this prompt with write access enabled.

> Create a 1,200 × 600 mm worktable with four legs. Place two copies side by side, then widen only the second one to 1,600 mm. Save the scene and tell me which asset version each table uses.

When you're done, run `forma stop --workspace ./my-project`.

[Windows setup][windows] · [Installation and offline reuse][install] · [Web app and Docker setup][setup]

## Run a block transfer

A virtual operator moves a 300 g block from tray A to tray B and back. What happens if the hand opens too early? OpenForma checks for support before crediting the block to the destination. The [failed release test][negative] shows the full 300 g still in the hand.

| [Block transfer][block] | [Paper mould to felt][felt] |
| --- | --- |
| [![A virtual operator moving a block between two trays and back][block-gif]][block] | [![A virtual operator inverting a mould, releasing a sheet onto felt, and lifting the mould away][felt-gif]][felt] |
| The block returns to its original support. | The sheet stays on the felt as the mould lifts. |

Both replays come from the same process runtime. To run the first example yourself, save [request.json][request] in your current directory and use the installed CLI. You can run this without opening the dashboard or connecting a model.

```sh
forma-core domains process-runtime request.json --output trace.json
```

The trace includes every sampled frame. To check the outcome without opening the full file, run this in a Python shell.

```python
import json
from pathlib import Path

trace = json.loads(Path("trace.json").read_text(encoding="utf-8"))
print(trace["runtime"]["status"], len(trace["phase_receipts"]))  # completed 14
print(trace["frames"][-1]["interactions"]["relationships"]["block"])
# {'parent': 'tray-a', 'kind': 'support'}
```

Compare the result with the [verification summary][verification]. The simulation checks motion and inventory. The field `physical_verification` remains `not_run`.

## How the workspace fits together

- **OpenForma** generates [engineering designs][domains] and CAD. Its [process runtime][process] tracks dependencies, materials, and observations. Its [machine runtime][machines] executes registered actions and checks feedback, including [MuJoCo joint simulations][mujoco].
- **[FormaRust](https://github.com/Mapped-Assembly/FormaRust)** stores the committed scene, asset versions, placements, and revisions that the dashboard and agents share.
- **[OpenIndustries](https://github.com/Mapped-Assembly/OpenIndustries)** provides the browser dashboard for editing the scene and viewing runtime feedback.

## Explore the tools

Combine mechanical, electrical, fluidic, thermal, chemical, biological, and process models as needed. Each [domain][domains] has its own schema and validation rules. Existing [HardwareIR projects][hardware] remain supported.

| Goal | Start here |
| --- | --- |
| Turn a description into a design | [Unified generation][generation] · [Agent integrations][agents] · [Cursor plugin][cursor] |
| Build and revise a solid | [Local CAD authoring][cad] · [STEP export][step] |
| Check wiring and power budgets | [Electrical ratings and harnesses][electrical] · [Validation limits][validation] |
| Control a robot in simulation | [Installed motion example][motion] · [SO-101 pick and place][so101] · [Motion planning][planning] |
| Coordinate machines and manual steps | [Virtual workcells][workcells] · [Multi-machine example][composition] |
| Compare predictions with observations | [Water mixing case study][water] · [Empirical verification][empirical] |

OpenForma is an **alpha research project**. Review designs before fabrication and verify physical performance independently. A successful simulation alone cannot establish hardware safety.

[Contributing][contributing] · [Report an issue][issues] · [Release guide][release-guide] · [Mozilla Public License 2.0][license]

<details>
<summary>Cite OpenForma</summary>

```bibtex
@software{mapped_assembly_openforma_2026,
  author = {{Mapped Assembly}},
  title = {OpenForma},
  year = {2026},
  url = {https://github.com/Mapped-Assembly/OpenForma}
}
```

</details>

[agents]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/agent-clients.md
[arm]: https://github.com/Mapped-Assembly/OpenForma/blob/main/examples/sg90-library-arm/README.md
[arm-gif]: https://raw.githubusercontent.com/Mapped-Assembly/OpenForma/main/examples/sg90-library-arm/sg90-vision-review.gif
[block]: https://github.com/Mapped-Assembly/OpenForma/blob/main/examples/process_runtime/human-round-trip/README.md
[block-gif]: https://raw.githubusercontent.com/Mapped-Assembly/OpenForma/main/examples/process_runtime/human-round-trip/replay.gif
[cad]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/local-asset-authoring.md
[composition]: https://github.com/Mapped-Assembly/OpenForma/blob/main/examples/process_runtime/composition/README.md
[contributing]: https://github.com/Mapped-Assembly/OpenForma/blob/main/CONTRIBUTING.md
[cursor]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/cursor-plugin.md
[docs]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/README.md
[domains]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/domain-irs.md
[electrical]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/electronics-engineering.md
[empirical]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/empirical-verification.md
[felt]: https://github.com/Mapped-Assembly/OpenForma/blob/main/examples/process_runtime/mould-to-felt/README.md
[felt-gif]: https://raw.githubusercontent.com/Mapped-Assembly/OpenForma/main/examples/process_runtime/mould-to-felt/replay.gif
[generation]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/unified-generation.md
[hardware]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/hardware-ir.md
[install]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/workspace-installation.md
[issues]: https://github.com/Mapped-Assembly/OpenForma/issues/new/choose
[license]: https://github.com/Mapped-Assembly/OpenForma/blob/main/LICENSE
[machines]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/machine-packages.md
[motion]: https://github.com/Mapped-Assembly/OpenForma/blob/main/forma_core/workspace-motion.md
[mujoco]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/declarative-mujoco-joints.md
[negative]: https://github.com/Mapped-Assembly/OpenForma/blob/main/examples/process_runtime/human-round-trip/negative-checks.json
[planning]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/native-motion-planning.md
[process]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/process-runtime.md
[release-guide]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/unified-release.md
[releases]: https://github.com/Mapped-Assembly/OpenForma/releases
[request]: https://raw.githubusercontent.com/Mapped-Assembly/OpenForma/main/examples/process_runtime/human-round-trip/request.json
[setup]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/setup.md
[so101]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/so101-pick-place.md
[step]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/opencode-step-cad.md
[validation]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/validation.md
[verification]: https://github.com/Mapped-Assembly/OpenForma/blob/main/examples/process_runtime/human-round-trip/verification.json
[water]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/water-mixing-case-study.md
[windows]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/windows-workspace.md
[workcells]: https://github.com/Mapped-Assembly/OpenForma/blob/main/docs/virtual-workcells.md

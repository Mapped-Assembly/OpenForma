# Installed generate–edit–observe acceptance (FormaRust #16)

## Reproduce the published workspace

Use Python 3.12 on Linux/WSL2 x86_64 (Ubuntu 24.04-compatible libraries) or
Windows x86_64. The baseline public distribution is OpenForma 0.4.6.
The full #16 acceptance is for the next release containing FormaRust #48
and the extended installed browser test; do not claim that 0.4.6 contains
those later changes.

Linux/WSL2:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install openforma==0.4.6
forma start --workspace ./table-project
```

Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install openforma==0.4.6
.\.venv\Scripts\forma.exe start --workspace .\table-project
```

Use a new workspace for a later release: an existing workspace retains its
component checksum pin. No OI/OpenForma source checkout, Rust, npm, or manually
started service is required by the installed workspace. The first acquisition
requires public PyPI and GitHub access; subsequent starts use cached components.

## Deterministic scenario

The archive contains `fixtures/authoring/table.json`, a five-box solid
declaration (1200 × 600 mm tabletop plus four legs). Submit the full declaration
as a generation job, explicitly publish v0, and insert a second instance
using the exact registered v0 pin. Move the selected table to X = 2.5 m.
Create a child planning zone on the unchanged reference table. Submit an edit
with the exact v0 base and the full declaration, changing only
`operations[0].size.x_mm` to 1600. Explicitly publish to the selected instance.
The selected table must be v1, the reference table v0, and both native STL
widths must match their declared dimensions. No LLM/provider is required.

The current authoring adapter does not emit semantic surface correspondence.
Replacing the table that owns the child zone must therefore fail with
`UNDECLARED_ATTACHMENT`; it must not silently remap or discard that zone.
The successful edit targets the other table. This is a conservative planning
attachment, not a claimed geometry-to-surface semantic mapping.

Save, stop using `forma stop --workspace ./table-project`, then restart.
Verify exact pins, region dimensions, transforms, persisted runtime guard,
and artifact resolution using the dashboard and installed Python client.
A stale publication must fail before reapplying to the explicitly reviewed
revision; cancelled and invalid authoring jobs must not mutate the scene.

## Candidate release evidence

The OpenForma release workflow builds and tests the same archive intended for
publication on both Linux and Windows. Its full installed scenario requires
the recovery endpoints introduced in FormaRust #48. The immutable candidate
pins are recorded in `.github/workflows/publish-packages.yml` and the archive
manifest. CI uploads actual browser screenshots, execution reports and final
scene JSON as `workspace-release-evidence-<platform>`. Read the run associated
with the exact release tag, not a previous successful workflow.

The test runs outside source checkouts using installed native authoring and
the packaged dashboard. Browser automation itself is a CI-only dependency.
The separate physical execution assertions are retained; viewport observation
and CAD publication alone do not demonstrate a manufacturing process.

Release acceptance remains pending until the updated workflow passes on both
platforms. No claim of provider-driven generation or automatic semantic
attachment reconciliation is made.

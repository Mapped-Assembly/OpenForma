# Installed immutable solid authoring

`forma_core.assets.local_authoring` exposes a bounded deterministic API for local authoring clients (including FormaRust). Select the Rust compiler with `backend="rust"` on this branch. New assets retain the OCCT default pending migration of existing clients. Edits inherit the selected version's backend unless explicitly overridden. An error never switches kernels. It does not accept caller Python, substitute analytic geometry, or invent a table-specific generator.

## Rust authoring on this branch

Build the matching FormaRust branch with `cargo build --locked --bin forma-solid` and place its `target/debug` directory on the trusted worker's PATH. Released wheels predating this branch lack this option. From an OpenForma checkout, run the following against the plate fixture.

```python
import json
from pathlib import Path
from forma_core.assets.local_authoring import author_solid_asset, inspect_version

root = Path("forma-workspace")
spec = json.loads(Path("tests/assets/fixtures/plate.json").read_text())
origin = {"material": "aluminium", "source": "plate fixture"}
author_solid_asset(spec, workspace=root, asset_id="plate", backend="rust", provenance=origin)
inspect_version(root, "plate", 0)
edit = json.loads((root / "assets/plate/v0/specification.json").read_text())
edit["operations"][2]["center"]["z_mm"] = 9
author_solid_asset(edit, workspace=root, asset_id="plate", base_version=0, provenance=origin)
print(inspect_version(root, "plate", 1)["geometry"])
```

OpenForma validates and normalizes the declaration before sending JSON on stdin to `forma-solid` in a fresh temporary directory. The executable returns a `forma.solid-result/1` JSON receipt on stdout and writes STEP, binary STL and a Rust workbench load transaction (`model.tree.json`). OpenForma checks receipt fields and artifact framing before reserving the version. The v1 compatibility source `model.py` remains present but Rust authoring never executes it. Reopen the verified declaration for edits. Importing arbitrary STEP into an editable tree is outside this contract. Rust versions store a material label in `provenance.material`. Edits inherit it from the pinned version, even when branching from an older version. Pass a new material in the request to override it or `material=None` to clear it. The request record contains only the current caller’s metadata. The label does not define simulation properties.

### Initial migration inventory for FormaRust #175

| OpenForma surface | Disposition |
| --- | --- |
| `assets/local_authoring.py`, `mechanics/solid_cad.py` | Rust supports centred boxes, Z cylinders and supported exact add/cut sequences up to 32 operations. Unsupported topology, empty outcomes and axis labels fail. OCCT still handles existing declarations with up to 128 operations. |
| STEP and preview | Analytic sectional STEP is authoritative. STL approximates the surface for display. The Rust path checks native geometry and output framing without independently reimporting STEP. |
| `assets/validation.py`, `geometry_bindings/cad_adapter.py` | Foreign STEP checks and geometry inspection still load OCP or CadQuery. |
| `workspaces/projects/cad_generation.py`, `mechanics/gear_benchmark.py`, `mechanics/mechanism_benchmarks.py` | Generated CAD programs and assembly authoring still use OpenCAD. |
| `control/cad_mujoco.py`, `control/package.py`, `control/readiness.py` | Assembly identities, CAD conversion and readiness checks still rely on legacy contracts or packages. |
| `pyproject.toml`, `requirements.txt` | Full installation still pins formacad. Only this isolated Rust path can run without it. |

Run the integration test in an isolated Python 3.11+ environment from this checkout with Pydantic 2.12+ and the trusted compiler on PATH.

```bash
command -v forma-solid && python -m unittest discover -s tests/assets -p test_rust_authoring.py -v
```

The pinned 100 × 60 × 12 mm plate has a 10 mm diameter through-hole and a 20 × 16 mm pocket. Lowering the pocket cutter by 2 mm changes pocket depth from 4 to 6 mm. Compare volume against `72000 - 300π - 320 × depth` in mm³ to five decimal places. The outside bounds must stay unchanged. A full subtraction must reject the edit and preserve both versions. Without the executable the integration test skips, leaving only boundary checks.

## Legacy OCCT authoring

```python
from forma_core.assets.local_authoring import author_solid_asset, inspect_version

spec = {
    "schema_id": "forma.solid-asset/1",
    "operations": [{"shape": "box", "operation": "add",
                    "size": {"x_mm": 1200, "y_mm": 600, "z_mm": 50},
                    "center": {"x_mm": 0, "y_mm": 0, "z_mm": 725}}],
}
result = author_solid_asset(spec, workspace="./forma-workspace", asset_id="tabletop")
spec["operations"][0]["size"]["x_mm"] = 1600
edited = author_solid_asset(spec, workspace="./forma-workspace", asset_id="tabletop", base_version=0)
manifest = inspect_version("./forma-workspace", "tabletop", 1)
```

The full table regression fixture (top and four legs) is `tests/assets/fixtures/table.json`. A design is a complete declaration of 1–128 existing box/cylinder add/cut operations, starting with add. Dimensions/positions are in millimetres, right handed, Z up. Edits supply a complete replacement declaration against the explicit base; callers can load its `specification.json` and modify the intended operation. No implicit `latest` lookup or LLM provider is involved.

Files live at `<workspace>/assets/<asset-id>/v0`, then v1, v2, etc., allocated through the asset allocator from the existing `codex/project-asset-versions` work. Concurrent reservations cannot overwrite one another. Editing an earlier base after other edits reserves the next unused version and records the actual selected base. All previous version files remain unchanged.

Each successful version contains:

- `specification.json`: validated declaration.
- `model.py`: source produced only by OpenForma's declarative compiler.
- `model.step`: authoritative native solid geometry.
- `model.stl`: derived tessellation from that same shape.
- `model.tree.json`: native feature tree.
- `manifest.json`: final completion marker with stable asset/version, base pin, file SHA-256/byte counts, dimensions/bounds, solid count/volume, coordinates, package provenance and diagnostics.

`inspect_version` verifies identity and every required file's hash/size before reuse. The OCCT path independently reopens STEP to check positive-volume solids. A failed run retains its reservation without a usable completed manifest; never reuse or overwrite that number. A corrupt base fails before allocating a replacement. Missing native dependencies fail explicitly. Source labels/parts are not persistent surface selectors; binding reconciliation belongs to the consumer.

Calls are synchronous and must run in an isolated worker process. A host may terminate that process to cancel; partial files stay unreferenced, and a late manifest is not a scene commit. The API does not mutate scenes or provide physics/structural certification. Workspace power-loss recovery and garbage collection are separate from these append-only authoring semantics.

Validated from an installed wheel outside the checkout: Python 3.12, Debian 13 x86_64, formacad 0.2.5, CadQuery 2.8.0, cadquery-ocp 7.9.3.1.1. Four real native tests cover table generation/edit, unchanged historical bytes, invalid declarations, corrupt base rejection and failed native subtraction. LLM-dependent testing: none; this API is declarative.

## Reproduce the independent plate check

[Measured results](rust-plate-results.json) use the
[OpenForma adapter](https://github.com/Mapped-Assembly/OpenForma/commit/7cad5a6aa63f3e75ddc980f9a6d852e1191c52c4)
and [FormaRust compiler](https://github.com/Mapped-Assembly/FormaRust/commit/b24cbfff9c205ea422975bb7cd6636ffcee22813).
The compiler generated both versions in an isolated Python environment with
the OpenForma wheel and Pydantic installed without the legacy CAD packages.
A separate reader verified the file digests, solid counts, validity and
volumes. The reader is optional and has no role in publication.

From this checkout, use the isolated OpenForma interpreter with
`forma-solid` on PATH. Set `OCCT_PYTHON` to a separate interpreter
with `cadquery-ocp-novtk==8.0.1.1.0` installed.

```bash
workspace="$(mktemp -d)"
python -I tests/assets/audit_rust_plate.py generate "$workspace"
"$OCCT_PYTHON" -I tests/assets/audit_rust_plate.py audit "$workspace"
```

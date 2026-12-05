# Installed immutable solid authoring

`forma_core.assets.local_authoring` exposes a bounded deterministic API for local authoring clients (including FormaRust). It reuses OpenForma's `CadOperation`/`solid_cad_source` compiler and formacad's native OCCT runtime. It does not accept caller Python, substitute analytic geometry, or invent a table-specific generator.

This API is included in `openforma==0.4.4`, with the existing `formacad==0.2.5` dependency. Install with `python -m pip install openforma==0.4.4`, or build a wheel with `python -m pip wheel --no-deps . -w dist` and install that wheel normally. Runtime consumers need only the installed package, not a checkout or the repository's agent-skill scripts.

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

`inspect_version` verifies identity and every required file's hash/size before reuse. Native STEP import verifies valid positive-volume solids. A failed run retains its reservation without a usable completed manifest; never reuse or overwrite that number. A corrupt base fails before allocating a replacement. Missing native dependencies fail explicitly. Source labels/parts are not persistent surface selectors; binding reconciliation belongs to the consumer.

Calls are synchronous and must run in an isolated worker process. A host may terminate that process to cancel; partial files stay unreferenced, and a late manifest is not a scene commit. The API does not mutate scenes or provide physics/structural certification. Workspace power-loss recovery and garbage collection are separate from these append-only authoring semantics.

Validated from an installed wheel outside the checkout: Python 3.12, Debian 13 x86_64, formacad 0.2.5, CadQuery 2.8.0, cadquery-ocp 7.9.3.1.1. Four real native tests cover table generation/edit, unchanged historical bytes, invalid declarations, corrupt base rejection and failed native subtraction. LLM-dependent testing: none; this API is declarative.

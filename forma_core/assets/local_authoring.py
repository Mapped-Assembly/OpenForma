"""Installed, deterministic solid authoring with immutable local asset versions.

Only OpenForma's validated CadOperation compiler produces executable source. Caller
Python, arbitrary paths, analytic fallback and inferred geometry are not supported.
"""
from __future__ import annotations

import hashlib
from importlib.metadata import version as package_version
import json
from pathlib import Path
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from forma_core import __version__
from forma_core.asset_workspace import create_asset_directory, next_asset_version
from forma_core.mechanics.solid_cad import CadOperation, solid_cad_source


class SolidSpecification(BaseModel):
    """Bounded native OpenForma solid program; all lengths/positions are millimetres."""
    model_config = ConfigDict(extra="forbid")
    schema_id: str = Field(pattern=r"^forma\.solid-asset/1$")
    operations: list[CadOperation] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def first_operation_adds(self) -> SolidSpecification:
        """Prevent the solid compiler's first-shape behavior from ignoring a leading cut."""
        if self.operations[0].operation != "add":
            raise ValueError("The first operation must add a solid")
        return self


def _digest(path: Path) -> str:
    """Hash an artifact's actual bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, value: Any) -> None:
    """Write a newly reserved immutable version file."""
    with path.open("x", encoding="utf-8") as output:
        json.dump(value, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


def inspect_version(workspace: str | Path, asset_id: str, version: int) -> dict[str, Any]:
    """Resolve an exact published version and verify every declared file digest."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", asset_id):
        raise ValueError("Unsafe asset ID")
    if type(version) is not int or version < 0:
        raise ValueError("Version must be a non-negative integer")
    root = Path(workspace).expanduser().resolve()
    folder = root / "assets" / asset_id / f"v{version}"
    for path in [root / "assets", folder.parent, folder]:
        if path.is_symlink():
            raise ValueError("Asset/version symlinks are unsupported")
    manifest_path = folder / "manifest.json"
    if manifest_path.is_symlink():
        raise ValueError("Manifest symlinks are unsupported")
    manifest = json.loads(manifest_path.read_text())
    if manifest.get("schema_id") != "forma.authored-asset/1" or manifest.get("asset") != {"asset_id": asset_id, "version": version}:
        raise ValueError("Asset manifest identity/schema mismatch")
    required = {"specification.json", "model.py", "model.step", "model.stl", "model.tree.json"}
    descriptors = manifest.get("files", [])
    if {item.get("path") for item in descriptors} != required or len(descriptors) != len(required):
        raise ValueError("Asset manifest must declare the complete native geometry and source files")
    for descriptor in descriptors:
        path = folder / descriptor["path"]
        if path.is_symlink() or _digest(path) != descriptor["sha256"] or path.stat().st_size != descriptor["bytes"]:
            raise ValueError(f"Asset integrity failure: {descriptor['path']}")
    return manifest


def author_solid_asset(
    specification: dict[str, Any], *, workspace: str | Path,
    asset_id: str | None = None, base_version: int | None = None,
    provenance: dict[str, Any] | None = None,
    backend: Literal["occt", "rust"] | None = None,
) -> dict[str, Any]:
    """Generate v0 or author a complete replacement specification from a pinned base.

    Edits retain the base for provenance/verification; the supplied specification is
    the full new declarative design. Existing versions are never touched. A failed
    reservation is retained without a manifest and is not a usable asset result.
    Select "rust" for the staged forma-solid compiler. Edits inherit the pinned
    backend unless explicitly overridden. New assets retain the OCCT default.
    Rejected Rust inputs never fall back. Call from a dedicated worker.
    """
    spec = SolidSpecification.model_validate(specification)
    if asset_id is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", asset_id):
        raise ValueError("Unsafe asset ID")
    base = None
    material = (provenance or {}).get("material")
    if base_version is not None:
        if asset_id is None:
            raise ValueError("Editing requires asset_id and a pinned base_version")
        previous = inspect_version(workspace, asset_id, base_version)
        if backend is None:
            backend = previous["provenance"].get("backend", "occt")
        if backend == "rust" and "material" not in (provenance or {}):
            # Older manifests kept the label only in the original request.
            # Never attribute the base job ID, scope or other caller data to this edit.
            prior = previous["provenance"]
            material = prior.get("material", prior.get("request", {}).get("material"))
        base = {"asset_id": asset_id, "version": base_version}
    elif backend is None:
        backend = "occt"
    if backend == "rust":
        from forma_core.assets.rust_authoring import compile_solid

        if any(op.axis_labels for op in spec.operations):
            raise ValueError("FormaRust does not support axis_labels")
        receipt, artifacts = compile_solid(spec.model_dump_json())
    elif backend == "occt":
        from opencad.kernel.core.backend_factory import create_backend
        from opencad.runtime import RuntimeContext, use_default_context
        import cadquery as cq

        # Require the actual native kernel before reserving a version. No analytic substitute.
        context = RuntimeContext(backend=create_backend("occt", require_native=True))
    else:
        raise ValueError("Expected authoring backend 'rust' or 'occt'")

    folder = (next_asset_version(asset_id, workspace) if base is not None
              else create_asset_directory(workspace, asset_id=asset_id))
    asset_id = folder.parent.name
    asset_version = int(folder.name[1:])
    source = solid_cad_source(spec.operations)
    _write_json(folder / "specification.json", spec.model_dump(mode="json"))
    with (folder / "model.py").open("x") as output:
        output.write(source)
    if backend == "rust":
        # model.py stays in the v1 file contract for legacy readers only.
        for name, data in artifacts.items():
            with (folder / name).open("xb") as output:
                output.write(data)
        geometry = receipt.geometry.model_dump(mode="json")
        versions = {"formarust": receipt.kernel_version}
        diagnostic = "FormaRust generated the STEP and measured the solid."
    else:
        with use_default_context(context):
            exec(compile(source, "<openforma-validated-solid>", "exec"), {"__name__": "__openforma_solid__"})
            if not context.last_shape_id:
                raise RuntimeError("OpenForma solid authoring produced no native shape")
            context.export_step(context.last_shape_id, str(folder / "model.step"))
            context.export_stl(context.last_shape_id, str(folder / "model.stl"))
            context.save_tree_json(str(folder / "model.tree.json"))
        solids = cq.importers.importStep(str(folder / "model.step")).solids().vals()
        if not solids or any(not solid.isValid() or solid.Volume() <= 0 for solid in solids):
            raise RuntimeError("Exported STEP does not contain valid positive-volume native solids")
        shape = cq.Compound.makeCompound(solids)
        bounds = shape.BoundingBox()
        geometry = {
            "dimensions_xyz_mm": [bounds.xlen, bounds.ylen, bounds.zlen],
            "bounds_min_xyz_mm": [bounds.xmin, bounds.ymin, bounds.zmin],
            "bounds_max_xyz_mm": [bounds.xmax, bounds.ymax, bounds.zmax],
            "solid_count": len(solids), "volume_mm3": sum(solid.Volume() for solid in solids),
        }
        versions = {"formacad": package_version("formacad")}
        diagnostic = "Native STEP geometry validated."
    files = [{"path": name, "sha256": _digest(folder / name), "bytes": (folder / name).stat().st_size}
             for name in ["specification.json", "model.py", "model.step", "model.stl", "model.tree.json"]]
    manifest = {
        "schema_id": "forma.authored-asset/1", "asset": {"asset_id": asset_id, "version": asset_version},
        "base": base, "coordinates": {"units": "mm", "up_axis": "Z", "handedness": "right"},
        "geometry": {"authoritative": "model.step", "preview": "model.stl", "feature_tree": "model.tree.json",
                     **geometry},
        "files": files, "provenance": {"openforma": __version__, **versions, "backend": backend,
                                        "authoring_api": "forma_core.assets.local_authoring.author_solid_asset",
                                        "input_kind": "declarative", "request": provenance or {}},
        "diagnostics": [f"{diagnostic} No physical execution or structural-load verification is implied."],
    }
    if backend == "rust" and material is not None:
        manifest["provenance"]["material"] = material
    # Manifest is the final publication marker; incomplete versions are never returned.
    pending = folder / "manifest.json.tmp"
    _write_json(pending, manifest)
    pending.rename(folder / "manifest.json")
    inspect_version(workspace, asset_id, asset_version)
    return {"asset": manifest["asset"], "manifest_path": (folder / "manifest.json").relative_to(Path(workspace).expanduser().resolve()).as_posix(),
            "source_digest": "sha256:" + _digest(folder / "manifest.json")}

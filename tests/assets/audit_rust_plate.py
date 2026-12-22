"""Reproduce the #175 plate in one environment and audit it in another."""
from __future__ import annotations

import argparse
from hashlib import sha256
from importlib.metadata import version
from importlib.util import find_spec
import json
from math import pi
from pathlib import Path
from typing import Any


def generate(root: Path) -> None:
    """Publish both versions from the pinned declaration without native Python CAD."""
    if any(find_spec(name) for name in ("opencad", "cadquery", "OCP", "OCC")):
        raise RuntimeError("Use an isolated OpenForma environment without the legacy CAD stack")
    from forma_core.assets.local_authoring import author_solid_asset, inspect_version

    spec = json.loads(Path(__file__).with_name("fixtures").joinpath("plate.json").read_text())
    for index, center in enumerate((11, 9)):
        spec["operations"][2]["center"]["z_mm"] = center
        author_solid_asset(
            spec, workspace=root, asset_id="plate", backend="rust",
            base_version=0 if index else None,
        )
        inspect_version(root, "plate", index)
    inspect_version(root, "plate", 0)


def audit(root: Path) -> dict[str, Any]:
    """Check saved STEP geometry independently and return machine-readable evidence."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    tolerance = 1e-5
    cases = []
    for index, depth in enumerate((4, 6)):
        folder = root / "assets" / "plate" / f"v{index}"
        manifest = json.loads((folder / "manifest.json").read_text())
        if manifest["provenance"]["backend"] != "rust":
            raise ValueError("Expected Rust authoring")
        step = folder / "model.step"
        digest = sha256(step.read_bytes()).hexdigest()
        if not any(f["path"] == step.name and f["sha256"] == digest for f in manifest["files"]):
            raise ValueError(f"STEP digest mismatch in {folder}")
        reader = STEPControl_Reader()
        if reader.ReadFile(str(step)) != IFSelect_RetDone or reader.TransferRoots() != 1:
            raise ValueError(f"Expected one readable STEP root in {folder}")
        shape = reader.OneShape()
        solids = TopExp_Explorer(shape, TopAbs_SOLID)
        count = 0
        while solids.More():
            count += 1
            solids.Next()
        if count != 1 or not BRepCheck_Analyzer(shape).IsValid():
            raise ValueError(f"Expected one valid solid in {folder}")
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(shape, props)
        expected = 72000 - 300*pi - 320*depth
        rust = manifest["geometry"]["volume_mm3"]
        if not all(abs(v-expected) <= tolerance for v in (rust, props.Mass())):
            raise ValueError(f"Unexpected volume in {folder}")
        cases.append(dict(version=index, pocket_depth_mm=depth, step_sha256=digest,
                          valid_solids=count, analytic_mm3=expected, rust_mm3=rust, occt_mm3=props.Mass()))
    return dict(comparator=version("cadquery-ocp-novtk"), tolerance_mm3=tolerance, cases=cases)


def main() -> None:
    """Keep the independent reader out of the authoring process."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["generate", "audit"])
    parser.add_argument("workspace", type=Path)
    args = parser.parse_args()
    if args.action == "generate":
        generate(args.workspace)
    else:
        print(json.dumps(audit(args.workspace), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()

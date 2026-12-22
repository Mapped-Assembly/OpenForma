"""Run FormaRust's native solid compiler without loading Python CAD bindings."""

from __future__ import annotations

import json
from math import isclose
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SolidMeasurements(BaseModel):
    """Millimetre measurements returned by the Rust kernel for the exported solid."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    dimensions_xyz_mm: tuple[float, float, float]
    bounds_min_xyz_mm: tuple[float, float, float]
    bounds_max_xyz_mm: tuple[float, float, float]
    solid_count: int = Field(gt=0)
    volume_mm3: float = Field(gt=0)

    @model_validator(mode="after")
    def consistent_bounds(self) -> SolidMeasurements:
        """Reject inverted extents or inconsistent metadata before publication."""
        for low, high, size in zip(
            self.bounds_min_xyz_mm, self.bounds_max_xyz_mm, self.dimensions_xyz_mm
        ):
            if size <= 0 or high <= low or not isclose(high - low, size, abs_tol=1e-8):
                raise ValueError("Inconsistent FormaRust solid bounds")
        return self


class SolidResult(BaseModel):
    """Versioned receipt emitted on stdout by forma-solid."""

    model_config = ConfigDict(strict=True, extra="forbid")
    schema_id: Literal["forma.solid-result/1"]
    kernel_version: str = Field(min_length=1)
    geometry: SolidMeasurements


def compile_solid(specification_json: str) -> tuple[SolidResult, dict[str, bytes]]:
    """Stage a single trusted compiler invocation before reserving an asset version."""
    executable = shutil.which("forma-solid")
    if executable is None:
        raise RuntimeError("Rust authoring requires forma-solid on PATH")
    with TemporaryDirectory(prefix="forma-solid-") as directory:
        stage = Path(directory)
        process = subprocess.run(
            [str(Path(executable).resolve())],
            input=specification_json.encode("utf-8"),
            cwd=stage,
            capture_output=True,
            timeout=120,
            check=False,
        )
        if process.returncode:
            reason = process.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"forma-solid failed ({process.returncode}): {reason[:2048]}")
        result = SolidResult.model_validate_json(process.stdout)
        files: dict[str, bytes] = {}
        for name in ("model.step", "model.stl", "model.tree.json"):
            path = stage / name
            if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
                raise ValueError(f"Missing or invalid FormaRust output: {name}")
            files[name] = path.read_bytes()
        step = files["model.step"].strip()
        if not step.startswith(b"ISO-10303-21;") or not step.endswith(b"END-ISO-10303-21;"):
            raise ValueError("Incomplete FormaRust STEP output")
        stl = files["model.stl"]
        triangles = int.from_bytes(stl[80:84], "little")
        if not triangles or len(stl) != 84 + 50 * triangles:
            raise ValueError("Incomplete FormaRust binary STL preview")
        tree = json.loads(files["model.tree.json"])
        if not isinstance(tree, dict) or tree.get("op") != "load":
            raise ValueError("Invalid FormaRust feature tree")
        nodes = tree.get("nodes")
        if not isinstance(nodes, list) or not nodes or not all(isinstance(n, dict) for n in nodes):
            raise ValueError("Invalid FormaRust feature nodes")
        return result, files

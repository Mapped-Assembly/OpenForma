"""FormaRust authoring contract checks, with a separate real-kernel integration test."""

from __future__ import annotations

from copy import deepcopy
import json
from math import pi
from pathlib import Path
from shutil import which
from subprocess import CompletedProcess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from forma_core.assets.local_authoring import author_solid_asset, inspect_version
from forma_core.assets.rust_authoring import SolidResult

PLATE = json.loads((Path(__file__).parent / "fixtures/plate.json").read_text())


class RustAuthoringTests(unittest.TestCase):
    """Require explicit capability errors without publishing unsupported results."""

    def test_rejections_before_reservation(self) -> None:
        """Reject unsupported labels, missing compiler and unknown backend without OCCT."""
        with TemporaryDirectory() as root, patch("shutil.which", return_value=None):
            labelled = deepcopy(PLATE)
            labelled["operations"][0]["axis_labels"] = True
            with self.assertRaisesRegex(ValueError, "axis_labels"):
                author_solid_asset(labelled, workspace=root, backend="rust")
            with self.assertRaisesRegex(RuntimeError, "forma-solid"):
                author_solid_asset(PLATE, workspace=root, backend="rust")
            with self.assertRaisesRegex(ValueError, "backend"):
                author_solid_asset(PLATE, workspace=root, backend="automatic")  # type: ignore[arg-type]
            self.assertFalse((Path(root) / "assets").exists())

    def test_bad_receipt_or_missing_export_blocks_publication(self) -> None:
        """A nominally successful subprocess cannot publish incomplete or invalid output."""
        receipt = {
            "schema_id": "forma.solid-result/1",
            "kernel_version": "test",
            "geometry": {
                "dimensions_xyz_mm": [100, 60, 12],
                "bounds_min_xyz_mm": [-50, -30, 0],
                "bounds_max_xyz_mm": [50, 30, 12],
                "solid_count": 1,
                "volume_mm3": 1,
            },
        }
        SolidResult.model_validate_json(json.dumps(receipt))
        with TemporaryDirectory() as root, patch("shutil.which", return_value=sys.executable):
            for change, error in [
                ({}, "model.step"), ({"volume_mm3": -1}, "volume_mm3"),
                ({"solid_count": 0}, "solid_count"), ({"dimensions_xyz_mm": [1, 2, 3]}, "bounds"),
            ]:
                value = {**receipt, "geometry": {**receipt["geometry"], **change}}
                process = CompletedProcess([], 0, stdout=json.dumps(value).encode(), stderr=b"")
                with patch("subprocess.run", return_value=process), self.assertRaisesRegex(ValueError, error):
                    author_solid_asset(PLATE, workspace=root, backend="rust")
            self.assertFalse((Path(root) / "assets").exists())

    @unittest.skipUnless(which("forma-solid"), "real integration requires forma-solid on PATH")
    def test_material_follows_pinned_base_without_copying_its_request(self) -> None:
        """Inherit a material across edits, honor overrides and allow explicit removal."""
        with TemporaryDirectory() as root:
            for index, (base, request, label) in enumerate([
                (None, {"material": "aluminium", "job_id": "original"}, "aluminium"),
                (0, {"material": "brass"}, "brass"),
                (0, {"job_id": "branch"}, "aluminium"),
                (2, {}, "aluminium"),
                (3, {"material": None}, None),
                (4, {}, None),
            ]):
                author_solid_asset(
                    PLATE, workspace=root, asset_id="plate", backend="rust",
                    base_version=base, provenance=request,
                )
                saved = inspect_version(root, "plate", index)["provenance"]
                self.assertEqual(saved.get("material"), label)
                self.assertEqual(saved["request"], request)

    @unittest.skipUnless(which("forma-solid"), "real integration requires forma-solid on PATH")
    def test_plate_edit_and_rollback(self) -> None:
        """Reopen the immutable declaration, deepen its pocket and reject a bad edit."""
        with TemporaryDirectory() as root, patch.dict(
            sys.modules, {"cadquery": None, "opencad": None, "OCP": None}
        ):
            origin = {"material": "aluminium", "source": "plate fixture"}
            result = author_solid_asset(
                PLATE, workspace=root, asset_id="plate", backend="rust", provenance=origin
            )
            folder = Path(root) / "assets/plate"
            before = {p.name: p.read_bytes() for p in (folder / "v0").iterdir()}
            self.assertEqual(result["asset"], {"asset_id": "plate", "version": 0})
            edit = json.loads(before["specification.json"])
            edit["operations"][2]["center"]["z_mm"] = 9
            author_solid_asset(edit, workspace=root, asset_id="plate", base_version=0, provenance=origin)
            self.assertEqual(before, {p.name: p.read_bytes() for p in (folder / "v0").iterdir()})
            for number, depth in enumerate([4, 6]):
                manifest = inspect_version(root, "plate", number)
                self.assertEqual(manifest["provenance"]["backend"], "rust")
                self.assertEqual(manifest["provenance"]["request"], origin)
                self.assertTrue(manifest["provenance"]["formarust"])
                geometry = manifest["geometry"]
                self.assertEqual(geometry["bounds_min_xyz_mm"], [-50, -30, 0])
                self.assertEqual(geometry["bounds_max_xyz_mm"], [50, 30, 12])
                self.assertEqual(geometry["solid_count"], 1)
                expected = 100 * 60 * 12 - pi * 25 * 12 - 20 * 16 * depth
                self.assertAlmostEqual(geometry["volume_mm3"], expected, places=5)
            prior = inspect_version(root, "plate", 1)
            self.assertEqual(prior["base"], result["asset"])
            self.assertNotEqual(before["model.step"], (folder / "v1/model.step").read_bytes())
            edit["operations"].append({**edit["operations"][0], "operation": "cut"})
            with self.assertRaisesRegex(RuntimeError, "forma-solid"):
                author_solid_asset(edit, workspace=root, asset_id="plate", base_version=1)
            self.assertEqual(inspect_version(root, "plate", 1), prior)
            self.assertFalse((folder / "v2").exists())
            (folder / "v1/model.step").write_text("corrupt")
            with self.assertRaisesRegex(ValueError, "integrity"):
                author_solid_asset(PLATE, workspace=root, asset_id="plate", base_version=1)
            self.assertFalse((folder / "v2").exists())

"""Real installed OpenForma/OCCT authoring regression tests, without provider mocks."""
from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from forma_core.assets.local_authoring import author_solid_asset, inspect_version

SPEC = json.loads((Path(__file__).parent / "fixtures/table.json").read_text())


def hashes(folder: Path) -> dict[str, str]:
    """Capture all version bytes to prove an edit never touches its source."""
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir() if p.is_file()}


class LocalAuthoringTests(unittest.TestCase):
    """Validate real geometry and immutable source versions through the public API."""
    def test_native_table_and_pinned_edit_preserve_every_previous_byte(self) -> None:
        """Changing a tabletop width changes actual STEP geometry in a new version."""
        import cadquery as cq
        with tempfile.TemporaryDirectory() as root:
            first = author_solid_asset(SPEC, workspace=root, asset_id="table")
            folder = Path(root) / "assets/table/v0"
            original = hashes(folder)
            changed = copy.deepcopy(SPEC); changed["operations"][0]["size"]["x_mm"] = 1600
            second = author_solid_asset(changed, workspace=root, asset_id="table", base_version=0)
            self.assertEqual((first["asset"]["version"], second["asset"]["version"]), (0, 1))
            self.assertEqual(hashes(folder), original)
            for number, width in [(0, 1200), (1, 1600)]:
                manifest = inspect_version(root, "table", number)
                shape = cq.importers.importStep(str(Path(root) / f"assets/table/v{number}/model.step")).val()
                self.assertAlmostEqual(shape.BoundingBox().xlen, width, places=4)
                self.assertEqual(manifest["coordinates"], {"units": "mm", "up_axis": "Z", "handedness": "right"})
                self.assertTrue(manifest["geometry"]["volume_mm3"] > 0)
                self.assertTrue((Path(root) / f"assets/table/v{number}/model.stl").stat().st_size > 84)
            self.assertEqual(inspect_version(root, "table", 1)["base"], {"asset_id": "table", "version": 0})

    def test_invalid_declaration_does_not_reserve_an_asset(self) -> None:
        """Unsupported schema, empty/cut-only input and unsafe IDs fail closed."""
        with tempfile.TemporaryDirectory() as root:
            for invalid in [{"schema_id": "unknown", "operations": []}, {**SPEC, "extra": True}, {**SPEC, "operations": [{**SPEC["operations"][0], "operation": "cut"}]}]:
                with self.assertRaises(ValueError):
                    author_solid_asset(invalid, workspace=root, asset_id="table")
            with self.assertRaises(ValueError):
                author_solid_asset(SPEC, workspace=root, asset_id="../outside")
            self.assertFalse((Path(root) / "assets").exists())

    def test_corrupted_base_is_rejected_before_reserving_an_edit(self) -> None:
        """A pinned source with modified STEP bytes cannot be used as a valid base."""
        with tempfile.TemporaryDirectory() as root:
            author_solid_asset(SPEC, workspace=root, asset_id="table")
            (Path(root) / "assets/table/v0/model.step").write_text("corrupt")
            with self.assertRaises(ValueError):
                author_solid_asset(SPEC, workspace=root, asset_id="table", base_version=0)
            self.assertFalse((Path(root) / "assets/table/v1").exists())

    def test_failed_native_boolean_retains_unpublished_version(self) -> None:
        """A complete subtraction cannot be returned as a usable geometry result."""
        invalid = {"schema_id": "forma.solid-asset/1", "operations": [SPEC["operations"][0], {**SPEC["operations"][0], "operation": "cut"}]}
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(Exception):
                author_solid_asset(invalid, workspace=root, asset_id="empty")
            self.assertFalse((Path(root) / "assets/empty/v0/manifest.json").exists())

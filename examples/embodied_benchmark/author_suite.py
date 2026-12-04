"""Author deterministic benchmark inputs, not runtime policies or agent actions.

The local machine is taken from a pinned generic fixture. Only the native scene
and goal declarations differ between cases. Run before freezing a suite.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil

from forma_core.control.physics_world import load_physics_world


def write(path: Path, value: dict) -> None:
    """Write deterministic JSON."""
    path.write_text(json.dumps(value, indent=2, sort_keys=True)+"\n", encoding="utf-8")


def create_suite(source: Path, destination: Path) -> None:
    """Create two declarative layout variants from a validated Cartesian bundle."""
    import xml.etree.ElementTree as ET

    original = load_physics_world(source)
    if set(original.machines) != {"gripper"} or set(original.entities) != {"floor", "payload"}:
        raise ValueError("Expected the Cartesian transfer fixture bundle.")
    destination.mkdir(parents=True, exist_ok=False)
    cases = []
    for case_id, domain, item_id, start, target, mass, extra in (
        ("garden-transfer", "garden", "seedling-block", -60, 90, .05, "bed"),
        ("warehouse-transfer", "warehouse", "stock-block", 70, -100, .07, "shelf"),
    ):
        folder = destination / case_id
        folder.mkdir()
        raw = original.model_dump(mode="json")
        for artifact in original.artifacts:
            src = source.parent / artifact.path
            dst = folder / artifact.path
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
        model = folder / original.model
        xml = ET.parse(model)
        payload = xml.find(".//body[@name='payload']")
        if payload is None:
            raise ValueError("Missing fixture payload")
        payload.set("pos", f"{start/1000} 0 .025")
        payload.find("geom").set("mass", str(mass))
        worldbody = xml.find("worldbody")
        fixture = ET.SubElement(worldbody, "body", name=extra, pos="0 .22 .04")
        ET.SubElement(fixture, "geom", name=extra+"-geom", type="box",
                      size=".08 .035 .04")
        xml.write(model, encoding="unicode")
        raw["world_id"] = case_id
        entity = raw["entities"].pop("payload")
        entity["pose"]["position_mm"] = [start, 0, 25]
        entity["mass_kg"] = mass
        raw["entities"][item_id] = entity
        raw["entities"][extra] = dict(body=extra, mobility="fixed",
            pose=dict(frame_id="world", position_mm=[0,220,40], quaternion_wxyz=[1,0,0,0]),
            collision_geoms=[extra+"-geom"])
        for artifact in raw["artifacts"]:
            if artifact["path"] == original.model:
                artifact["sha256"] = hashlib.sha256(model.read_bytes()).hexdigest()
        manifest = folder / "world.json"
        write(manifest, raw)
        world_hash = load_physics_world(manifest).sha256
        contract = dict(world_sha256=world_hash, dwell_s=.1, predicates=[
            dict(kind="position", entity_id=item_id, target_mm=[target,0,25], tolerance_mm=8),
            dict(kind="displacement", entity_id=item_id, minimum_mm=100),
            dict(kind="settled", entity_id=item_id, maximum_linear_mm_s=5, maximum_angular_rad_s=.2),
            dict(kind="contact", entity_id=item_id, other_entity_id="floor", minimum_force_n=.1),
            dict(kind="released", entity_id=item_id, machine_id="gripper")])
        cases.append(dict(case_id=case_id, domain=domain, manifest=f"{case_id}/world.json",
            world_sha256=world_hash, machine_id="gripper",
            goal=f"Transfer the {item_id} to the location x={target} mm, y=0 mm on the support surface. Release it and leave it settled.",
            contract=contract))
    write(destination/"suite.json", dict(cases=cases))


def main() -> None:
    """Build the cases before agent evaluation; no task solutions are emitted."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    create_suite(args.source, args.destination)


if __name__ == "__main__":
    main()

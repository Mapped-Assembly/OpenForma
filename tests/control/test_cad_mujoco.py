"""Integration regressions for the declarative CAD-to-MuJoCo handoff."""

import importlib.util
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np


@unittest.skipUnless(
    all(importlib.util.find_spec(p) for p in ("mujoco", "opencad", "cadquery")),
    "Requires FormaCAD and robot-sim",
)
class CadHandoffTests(unittest.TestCase):
    """Exercise the public CLI, real STEP assets and the unmodified physics adapter."""

    def test_occurrences_after_asymmetric_revision(self) -> None:
        """Local frames survive STEP edits, parent rotations, and noncentral pivots."""
        import cadquery as cq
        from opencad.assembly import (
            AssemblyComponent,
            AssemblyTree,
            serialize_assembly_tree,
        )
        from opencad.kernel.core.models import RigidTransform
        from forma_core.cli.main import main
        from forma_core.control.mujoco_joints import (
            MujocoJointAdapter,
            load_mujoco_configuration,
        )
        from forma_core.control.package import import_opencad_identity

        rz90 = (0.0, 0.0, math.sqrt(0.5), math.sqrt(0.5))
        tree = AssemblyTree(
            id="pair",
            name="Pair",
            root_ids=["frame"],
            components=dict(
                frame=AssemblyComponent(
                    id="frame",
                    name="Frame",
                    geometry_refs=["fixed-copy"],
                    child_ids=["arm"],
                    transform=RigidTransform(
                        translation_mm=(100, 20, 0), rotation_quaternion_xyzw=rz90
                    ),
                ),
                arm=AssemblyComponent(
                    id="arm",
                    name="Arm",
                    geometry_refs=["moving-copy"],
                    transform=RigidTransform(
                        translation_mm=(30, 0, 0), rotation_quaternion_xyzw=rz90
                    ),
                ),
            ),
        )
        snapshot = json.loads(serialize_assembly_tree(tree))
        joint = dict(
            id="bearing",
            type="revolute",
            unit="radian",
            axis=[0, 0, 1],
            origin_mm=[10, 0, 0],
            lower_limit=-1.7,
            upper_limit=1.7,
            parent_shape_id="fixed-copy",
            child_shape_id="moving-copy",
        )
        identity = import_opencad_identity(snapshot, [joint], {"turn": "bearing"})
        request = dict(
            machine_id="fixture",
            name="Fixture",
            mechanical=identity.model_dump(mode="json"),
            step_files={"fixed-copy": "part.step", "moving-copy": "part.step"},
            drives={"turn": dict(kp=2, kv=0.1, effort_limit=1, max_rate=120)},
        )
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            declaration = root / "request.json"
            declaration.write_text(json.dumps(request))
            for length in (8, 14):
                # Extend only the +X end, keeping the STEP mount at the origin.
                part = cq.Workplane("XY").box(
                    length, 4, 4, centered=(False, True, True)
                )
                cq.exporters.export(part, str(root / "part.step"))
                output = root / str(length)
                self.assertEqual(
                    main(
                        [
                            "machine",
                            "build-cad-mujoco",
                            str(declaration),
                            "--output",
                            str(output),
                        ]
                    ),
                    0,
                )
                cfg = load_mujoco_configuration(output / "machine.json")
                now = 0.0
                adapter = MujocoJointAdapter(cfg, output, clock=lambda: now)
                self.assertEqual(adapter.model.nmesh, 1)
                np.testing.assert_allclose(
                    adapter.data.body("frame").xpos * 1000, [100, 20, 0], atol=1e-5
                )
                np.testing.assert_allclose(
                    adapter.data.body("arm").xpos * 1000, [100, 50, 0], atol=1e-5
                )
                np.testing.assert_allclose(
                    adapter.data.geom("moving-copy").xpos * 1000,
                    [100 - length / 2, 50, 0],
                    atol=1e-5,
                )
                fixed = adapter.data.geom("fixed-copy").xpos.copy()
                for _ in range(180):
                    adapter.apply({"turn": 90.0}, True)
                    now += 0.01
                    adapter.read()
                self.assertAlmostEqual(
                    adapter.read().axes["turn"].simulated, 90, delta=0.02
                )
                np.testing.assert_allclose(
                    adapter.data.body("arm").xpos * 1000, [80, 30, 0], atol=0.02
                )
                np.testing.assert_allclose(
                    adapter.data.geom("fixed-copy").xpos, fixed, atol=1e-10
                )
                adapter.close()

            joint.update(
                type="prismatic",
                unit="mm",
                axis=[1, 0, 0],
                lower_limit=0.0,
                upper_limit=20.0,
            )
            request["mechanical"] = import_opencad_identity(
                snapshot, [joint], {"turn": "bearing"}
            ).model_dump(mode="json")
            request["drives"]["turn"]["neutral"] = 12.0
            declaration.write_text(json.dumps(request))
            output = root / "slide"
            main(
                [
                    "machine",
                    "build-cad-mujoco",
                    str(declaration),
                    "--output",
                    str(output),
                ]
            )
            cfg = load_mujoco_configuration(output / "machine.json")
            adapter = MujocoJointAdapter(cfg, output)
            self.assertEqual(cfg.definition.axes[0].unit, "mm")
            np.testing.assert_allclose(
                adapter.data.body("arm").xpos * 1000, [100, 62, 0], atol=1e-5
            )
            self.assertTrue(np.all(adapter.model.geom_contype == 1))
            self.assertTrue(np.all(adapter.model.geom_conaffinity == 1))
            adapter.close()

            declaration.write_text(json.dumps({**request, "visual_only": ["fixed-copy"]}))
            rejected = root / "masked"
            self.assertEqual(main(["machine", "build-cad-mujoco", str(declaration),
                                   "--output", str(rejected)]), 2)
            self.assertFalse(rejected.exists())

            request["step_files"].pop("moving-copy")
            declaration.write_text(json.dumps(request))
            self.assertEqual(
                main(
                    [
                        "machine",
                        "build-cad-mujoco",
                        str(declaration),
                        "--output",
                        str(root / "invalid"),
                    ]
                ),
                2,
            )
            self.assertFalse((root / "invalid").exists())

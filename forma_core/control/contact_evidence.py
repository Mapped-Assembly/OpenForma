"""Native pairwise contact and rigid-body evidence, with no inferred custody."""
from __future__ import annotations

from typing import Any


def native_contact_evidence(model: Any, data: Any) -> list[dict[str, Any]]:
    """Report active native contacts, distinguishing contact from positive force.

    Normal points from geom1 toward geom2 in MuJoCo's contact frame.
    Forces are simulated contact-frame forces in newtons, not hardware readings.
    """
    import mujoco
    import numpy as np

    result = []
    for i, contact in enumerate(data.contact):
        if contact.efc_address < 0:
            continue
        wrench = np.zeros(6)
        mujoco.mj_contactForce(model, data, i, wrench)
        g1, g2 = int(contact.geom1), int(contact.geom2)
        result.append({
            "geom1": model.geom(g1).name, "geom2": model.geom(g2).name,
            "body1": model.body(int(model.geom_bodyid[g1])).name,
            "body2": model.body(int(model.geom_bodyid[g2])).name,
            "position_mm": (contact.pos * 1000).tolist(),
            "normal_world": contact.frame[:3].tolist(),
            "distance_mm": float(contact.dist * 1000),
            "normal_force_n": max(0., float(wrench[0])),
            "tangential_force_n": float(np.linalg.norm(wrench[1:3])),
        })
    return result


def body_evidence(model: Any, data: Any, body: str) -> dict[str, Any]:
    """Read position, orientation and velocities of one named native body."""
    import mujoco
    import numpy as np

    bid = model.body(body).id
    velocity = np.zeros(6)
    mujoco.mj_objectVelocity(model, data, mujoco.mjtObj.mjOBJ_BODY, bid, velocity, 0)
    return {
        "position_mm": (data.xpos[bid] * 1000).tolist(),
        "quaternion_wxyz": data.xquat[bid].tolist(),
        "linear_velocity_mm_s": (velocity[3:] * 1000).tolist(),
        "angular_velocity_rad_s": velocity[:3].tolist(),
    }


def contact_between(contacts: list[dict[str, Any]], first: set[str],
                    second: set[str], *, minimum_force_n: float = 0.) -> list[dict[str, Any]]:
    """Filter actual pairwise contact, without claiming grasp or stable support."""
    if minimum_force_n < 0:
        raise ValueError("Minimum contact force must be nonnegative.")
    return [c for c in contacts if c["normal_force_n"] > minimum_force_n
            and ((c["geom1"] in first and c["geom2"] in second)
                 or (c["geom2"] in first and c["geom1"] in second))]

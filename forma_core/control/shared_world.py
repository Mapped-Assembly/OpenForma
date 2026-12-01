"""Single-owner native world and machine-scoped adapters for the shared host."""
from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Callable, Mapping, Literal

from .contact_evidence import body_evidence, native_contact_evidence
from .models import AdapterDiagnostics, AxisFeedback, Feedback
from .package import AdapterContract, MachinePackage, load_machine_package
from .physics_world import MachineInstance, _compile_physics_world
from .runtime import MachineRegistry, MachineRuntime


class SharedWorld:
    """Own exactly one native model/data pair and advance it only from tick()."""

    def __init__(self, path: str | Path, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.spec, self.native, self.validation = _compile_physics_world(path, retain=True)
        self.clock = clock
        self.model, self.data = self.native.model, self.native.data
        self.registry = MachineRegistry()
        self.members: dict[str, ScopedAdapter] = {}
        self.reservations: dict[str, tuple[str, str]] = {}
        self.sequence = 0
        self.fault: str | None = None
        self.last_tick = clock()
        self.remainder = 0.
        try:
            for index, (mid, instance) in enumerate(self.spec.machines.items()):
                package = load_machine_package(Path(path).resolve().parent / instance.package)
                if package.sha256 != self.validation["machines"][mid]["package_sha256"]:
                    raise ValueError("Package changed after validation.")
                adapter = ScopedAdapter(self, instance, package, index)
                self.members[mid] = adapter
                self.registry.add(MachineRuntime(package.definition, adapter, package=package,
                                                 clock=clock, instance_id=mid))
        except BaseException:
            self.close()
            raise

    def tick(self) -> None:
        """Stage all runtime commands, integrate once, then refresh feedback.

        Call only on the owning event loop; HTTP reads and commands never step.
        Elapsed time is bounded rather than running an unlimited catch-up loop.
        """
        now = self.clock()
        elapsed = min(max(now - self.last_tick, 0.), .1)
        self.last_tick = now
        if self.fault:
            return
        for runtime in self.registry.all():
            runtime.tick()
        self.prune_reservations()
        self.remainder += elapsed
        try:
            dt = self.model.opt.timestep
            while self.remainder + 1e-10 >= dt:
                self.native._controls()
                for member in self.members.values():
                    member.mask_disabled()
                self.native._mj.mj_step(self.model, self.data)
                self.native._mj.mj_forward(self.model, self.data)
                self.native._check_physical_state()
                if (not self.native._np.isfinite(self.data.qpos).all()
                        or not self.native._np.isfinite(self.data.qvel).all()
                        or any(w.number for w in self.data.warning)):
                    raise RuntimeError("Native solver reported invalid state.")
                self.remainder = max(0., self.remainder - dt)
                self.sequence += 1
        except Exception as error:
            self.fault = f"{type(error).__name__}: {error}"
            for member in self.members.values():
                member.disable()
        for runtime in self.registry.all():
            runtime._output()

    def prune_reservations(self) -> None:
        """Release claims when machine ownership or active control is lost."""
        for entity, (mid, session) in list(self.reservations.items()):
            runtime = self.registry.get(mid)
            if (not runtime.owner or runtime.owner["session_id"] != session
                    or runtime.state in ("FAULT", "LINK_LOST")):
                del self.reservations[entity]

    def reserve(self, mid: str, session: str, entity: str, *, release: bool = False) -> dict:
        """Acquire or release an advisory resource claim scoped to machine ownership."""
        from .runtime import ControlError
        runtime = self.registry.get(mid)
        runtime._require_owner(session)
        self.prune_reservations()
        if self.fault or runtime.state in ("FAULT", "LINK_LOST"):
            raise ControlError("reservation_unavailable")
        if entity not in self.spec.entities:
            raise ControlError("unknown_entity")
        current = self.reservations.get(entity)
        if current is not None and current != (mid, session):
            raise ControlError("resource_reserved")
        if release:
            self.reservations.pop(entity, None)
        else:
            self.reservations[entity] = (mid, session)
        return {"entity_id": entity, "reserved_by": None if release else mid}

    def snapshot(self) -> dict:
        """Return actual world poses, not an inferred inventory state."""
        return {
            "world_id": self.spec.world_id, "world_sha256": self.spec.sha256,
            "sequence": self.sequence, "time_s": float(self.data.time),
            "fault": self.fault, "provenance": "simulated-ground-truth",
            "reservations": {e: owner[0] for e, owner in self.reservations.items()},
            "contacts": native_contact_evidence(self.model, self.data),
            "entities": {eid: {
                "body": entity.body, "mobility": entity.mobility,
                **body_evidence(self.model, self.data, entity.body),
            } for eid, entity in self.spec.entities.items()},
            "machines": {r.instance_id: r.snapshot() for r in self.registry.all()},
        }

    def close(self) -> None:
        """Disable each scoped output before disposing of the native owner."""
        for member in self.members.values():
            member.disable()
        self.native.close()


class ScopedAdapter:
    """Stage local axis commands into a shared native owner without stepping."""

    mode: Literal["virtual"] = "virtual"

    def __init__(self, world: SharedWorld, instance: MachineInstance,
                 package: MachinePackage, index: int) -> None:
        self.world, self.instance, self.package = world, instance, package
        self.enabled = False
        self.axes = {a.axis_id: a for a in package.definition.axes}
        self.mapping = {a.axis_id: f"m{index}-a{j}" for j, a in enumerate(package.definition.axes)}
        model = world.model
        self.actuators = [world.native._ids[k][2] for k in self.mapping.values()]
        self.gain = model.actuator_gainprm[self.actuators].copy()
        self.bias = model.actuator_biasprm[self.actuators].copy()
        self.disable()

    def describe(self) -> AdapterContract:
        """Preserve the source package's exact local adapter contract."""
        return self.package.adapter

    def disable(self) -> None:
        """Disable only owned actuator force, including position-servo bias."""
        self.enabled = False
        self.mask_disabled()

    def mask_disabled(self) -> None:
        """Zero scoped force coefficients; never clear peer controls."""
        if not self.enabled:
            self.world.model.actuator_gainprm[self.actuators] = 0
            self.world.model.actuator_biasprm[self.actuators] = 0
            self.world.data.ctrl[self.actuators] = 0

    def apply(self, commands: Mapping[str, float | None], enabled: bool) -> None:
        """Validate all local targets atomically, then stage without integrating."""
        if set(commands) != set(self.axes):
            raise ValueError("Commands must cover exact instance axes.")
        if not enabled or self.world.fault:
            self.disable()
            return
        targets = {}
        for aid, value in commands.items():
            axis = self.axes[aid]
            if value is None or isinstance(value, bool) or not math.isfinite(value) or not axis.minimum <= value <= axis.maximum:
                raise ValueError("Invalid axis target.")
            key = self.mapping[aid]
            targets[key] = value * self.world.native._ids[key][3]
        self.world.native._targets.update(targets)
        self.world.model.actuator_gainprm[self.actuators] = self.gain
        self.world.model.actuator_biasprm[self.actuators] = self.bias
        self.enabled = True

    def read(self) -> Feedback:
        """Read native feedback with local observation names and no side effects."""
        w = self.world
        obs = w.native.observation()
        for field, mapping in (
            ("body_travel_mm", self.instance.bodies),
            ("body_position_mm", self.instance.bodies),
            ("geom_normal_force_n", self.instance.geoms),
        ):
            obs[field] = {local: obs[field][native] for local, native in mapping.items()}
        obs.pop("bodies", None)
        obs["contacts_native"] = native_contact_evidence(w.model, w.data)
        obs["world_entities"] = {eid: body_evidence(w.model, w.data, entity.body)
                                 for eid, entity in w.spec.entities.items()}
        obs.update(world_sha256=w.spec.sha256, world_sequence=w.sequence,
                   configuration_sha256=self.package.adapter.configuration_sha256,
                   paused=False)
        axes = {}
        for aid, key in self.mapping.items():
            qadr, _, _, factor = w.native._ids[key]
            axes[aid] = AxisFeedback(simulated=float(w.data.qpos[qadr] / factor))
        return Feedback(mode="virtual", axes=axes, fault=w.fault,
                        diagnostics=AdapterDiagnostics(kind="mujoco-joints",
                            status="FAULT" if w.fault else "RUNNING" if self.enabled else "DISABLED",
                            output_enabled=self.enabled, details=obs))

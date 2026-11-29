"""Inventory native MuJoCo force sources and monitor controlled integration steps.

MuJoCo is optional and imported only by consumers. A recorded-state audit never
substitutes reconstructed forward-dynamics forces for missing historical forces.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any
import numpy as np

from .models import CausalityEvidence, ForceSource, StateChange


def _name(model: Any, kind: str, index: int) -> str:
    """Preserve native identities, with stable indexed fallbacks for unnamed items."""
    return str(getattr(model, kind)(index).name or f"@{index}")


def inventory(model: Any) -> list[ForceSource]:
    """Enumerate model sources independently of an author's assumptions list."""
    import mujoco
    sources: list[ForceSource] = []
    for i in range(model.nu):
        bodies = []
        if model.actuator_trntype[i] == mujoco.mjtTrn.mjTRN_JOINT:
            bodies = [_name(model, "body", int(model.jnt_bodyid[model.actuator_trnid[i, 0]]))]
        sources.append(ForceSource(source_id="actuator:"+_name(model, "actuator", i), kind="actuator", entities=bodies,
            basis="Native actuator transmission; this does not identify a designed motor, muscle, power supply or rated mounting.",
            effort_range=tuple(float(v) for v in model.actuator_forcerange[i]) if model.actuator_forcelimited[i] else None,
            effort_unit="actuator-native"))
    for i in range(model.neq):
        bodies = []
        if model.eq_type[i] in (mujoco.mjtEq.mjEQ_WELD, mujoco.mjtEq.mjEQ_CONNECT):
            bodies = [_name(model, "body", int(v)) for v in [model.eq_obj1id[i], model.eq_obj2id[i]] if v >= 0]
        sources.append(ForceSource(source_id="equality:"+_name(model, "equality", i), kind="equality", entities=bodies,
            basis="Native equality constraint; a solver relationship does not establish a fastening mechanism."))
    for i in range(1, model.nbody):
        if model.body_mocapid[i] >= 0:
            name = _name(model, "body", i)
            sources.append(ForceSource(source_id="mocap:"+name, kind="prescribed", entities=[name], basis="Prescribed mocap body pose."))
    if np.any(model.opt.gravity):
        sources.append(ForceSource(source_id="native:gravity", kind="gravity", basis="Native gravitational field acting on modeled mass."))
    sources.extend([
        ForceSource(source_id="native:contact", kind="contact", basis="Native contact/friction constraints; coefficients and compliance are model assumptions, not measured validation."),
        ForceSource(source_id="native:passive", kind="passive", basis="Native passive terms, joint/tendon springs, damping, fluid drag, joint limits and friction loss."),
        ForceSource(source_id="native:joint-tree", kind="support", basis="Joint-tree kinematic constraints and world anchors; physical mounting capacity is not established.")])
    return sources


class MujocoCausalityMonitor:
    """Observe a trusted host's steps; do not change controls or simulator state."""

    def __init__(self, model: Any, data: Any, configuration_sha256: str) -> None:
        """Bind to initialized state, after authorized setup and before execution."""
        self.model, self.data = model, data
        self.configuration_sha256 = configuration_sha256
        self.sources = {s.source_id: s for s in inventory(model)}
        self.changes: list[StateChange] = []
        self.steps = 0
        self.started = float(data.time)
        self.last_state = self._state()
        self.last_parameters = self._parameters()
        self._pending = False
        self.gaps: list[str] = []
        if getattr(model, "nplugin", 0):
            self.gaps.append("Plugin forces require an explicit instrumented adapter.")
        import mujoco
        for callback in ["control", "passive", "act_dyn", "act_gain", "act_bias"]:
            getter = getattr(mujoco, "get_mjcb_"+callback, None)
            if getter and getter() is not None:
                self.gaps.append(f"Native {callback} callback is outside this monitor's force attribution.")

    def _state(self) -> dict[str, np.ndarray]:
        """Snapshot dynamic state whose out-of-step modification needs a reset receipt."""
        return {"qpos": self.data.qpos.copy(), "qvel": self.data.qvel.copy(),
                "act": self.data.act.copy(), "time": np.array([self.data.time])}

    def _parameters(self) -> dict[str, np.ndarray]:
        """Track force-defining parameters whose edits need a new configuration receipt.

        Equality activation/data are deliberately excluded: they remain explicitly
        idealized sources, including when dynamically enabled or retargeted.
        """
        fields = ["body_mass", "body_inertia", "dof_damping", "dof_armature", "jnt_stiffness",
                  "actuator_gainprm", "actuator_biasprm", "actuator_gear", "actuator_forcerange",
                  "actuator_forcelimited", "geom_friction"]
        return {**{name: getattr(self.model, name).copy() for name in fields},
                "gravity": self.model.opt.gravity.copy()}

    def _active(self, source_id: str, time_s: float) -> None:
        """Accumulate observed activity without storing unbounded frame histories."""
        source = self.sources[source_id]
        source.observations += 1
        if source.first_active_s is None:
            source.first_active_s = time_s
        source.last_active_s = time_s

    def _inputs(self) -> None:
        """Discover direct generalized/body forces and active equality constraints."""
        now = float(self.data.time)
        for i, value in enumerate(self.data.qfrc_applied):
            if value != 0:
                key = f"external:dof:{i}"
                if key not in self.sources:
                    body = _name(self.model, "body", int(self.model.dof_bodyid[i]))
                    self.sources[key] = ForceSource(source_id=key, kind="external", entities=[body], basis="Direct qfrc_applied input; requires a physical source and reaction path.")
                self._active(key, now)
        for i in np.flatnonzero(np.any(self.data.xfrc_applied != 0, axis=1)):
            body = _name(self.model, "body", int(i)); key = "external:body:"+body
            if key not in self.sources:
                self.sources[key] = ForceSource(source_id=key, kind="external", entities=[body], basis="Direct xfrc_applied world-frame wrench; requires a physical source and reaction path.")
            self._active(key, now)
        for i in np.flatnonzero(self.data.eq_active):
            self._active("equality:"+_name(self.model, "equality", int(i)), now)

    def before_step(self) -> None:
        """Detect unreceipted state writes, then sample external inputs before integration."""
        if self._pending:
            raise RuntimeError("Missing after_step call.")
        current = self._state()
        for field, value in current.items():
            if not np.array_equal(value, self.last_state[field]):
                self.changes.append(StateChange(time_s=max(0., float(self.data.time)), field=field,
                    reason="Changed outside the monitored integration step; initialize a fresh monitor for an authorized reset."))
        for field, value in self._parameters().items():
            if not np.array_equal(value, self.last_parameters[field]):
                self.changes.append(StateChange(time_s=max(0., float(self.data.time)), field="model."+field,
                    reason="Force-defining model parameter changed without a new configuration receipt."))
        self._inputs()
        self._pending = True

    def after_step(self) -> None:
        """Record actually evaluated native effort and close one integration interval."""
        if not self._pending:
            raise RuntimeError("after_step requires before_step.")
        self.steps += 1
        now = float(self.data.time)
        self._inputs()
        for i, force in enumerate(self.data.actuator_force):
            key = "actuator:"+_name(self.model, "actuator", i)
            source = self.sources[key]
            value = float(force)
            old = source.observed_effort_range
            source.observed_effort_range = (min(old[0], value), max(old[1], value)) if old else (value, value)
            if value != 0:
                self._active(key, now)
        self.last_state = self._state()
        self.last_parameters = self._parameters()
        self._pending = False

    def evidence(self) -> CausalityEvidence:
        """Return immutable evidence; unimplemented balance/energy tests remain gaps."""
        if self._pending:
            raise RuntimeError("Cannot report an unfinished physics step.")
        return CausalityEvidence(configuration_sha256=self.configuration_sha256, provenance="simulated-live",
            sources=[s.model_copy(deep=True) for s in self.sources.values()], inventory_complete=not self.gaps,
            state_changes=list(self.changes), state_monitor_complete=not self.gaps, physics_steps=self.steps,
            duration_s=max(0., float(self.data.time)-self.started), gaps=list(self.gaps))


def audit_recording(model_path: Path, recording_path: Path) -> CausalityEvidence:
    """Inventory a native model and sampled NPZ without claiming historical force coverage."""
    import mujoco
    model = mujoco.MjModel.from_xml_path(str(model_path.resolve()))
    sources = {s.source_id: s for s in inventory(model)}
    with np.load(recording_path, allow_pickle=False) as frames:
        times = frames["time"]
        if times.ndim != 1 or len(times) == 0 or not np.isfinite(times).all() or times[0] < 0 or np.any(np.diff(times) <= 0):
            raise ValueError("Recorded times must be finite, nonnegative and strictly increasing.")
        for name, width in [("qpos", model.nq), ("qvel", model.nv), ("ctrl", model.nu), ("eq_active", model.neq)]:
            if frames[name].shape != (len(times), width) or not np.isfinite(frames[name]).all():
                raise ValueError(f"Invalid recorded {name} shape or values.")
        for i in range(model.neq):
            active = np.flatnonzero(frames["eq_active"][:, i])
            if len(active):
                source = sources["equality:"+_name(model, "equality", i)]
                source.first_active_s, source.last_active_s = float(times[active[0]]), float(times[active[-1]])
                source.observations = len(active)
        duration = float(times[-1]-times[0])
    hashes = {"model_xml": hashlib.sha256(model_path.read_bytes()).hexdigest(),
              "recording": hashlib.sha256(recording_path.read_bytes()).hexdigest()}
    return CausalityEvidence(configuration_sha256=hashes["model_xml"], provenance="recorded-model-audit",
        sources=list(sources.values()), inventory_complete=False, duration_s=duration, input_hashes=hashes,
        gaps=["Sampled replay lacks complete per-step external forces, effort and state-mutation evidence.",
              "XML hash identifies this audit input; offline replay does not certify external asset hashes or historical model parameter changes."])

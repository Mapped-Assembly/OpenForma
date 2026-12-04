"""Installed optional HTTP/WebSocket host; execution remains in MachineRuntime."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
from uuid import uuid4
from pathlib import Path
from typing import Literal, Any
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from tempfile import TemporaryDirectory

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, FileResponse
from starlette.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from forma_core.control import COMMAND_ADAPTER, ControlError, MachineRegistry, MachineRuntime
from forma_core.control.scene_detach import SceneDetach, SceneDetachBridge
from forma_core.control.package import MachinePackage, load_machine_package
from forma_core.control.capabilities import discover_capabilities, discover_declared_package
from forma_core.control.tasks import MachineTaskRunner, TaskAgent
from forma_core.firmware.sil.adapter import FirmwareSilAdapter

PREFIX = "/api/control/v2/machines"


class UnavailableTaskAgent:
    """Explicit absence of an agent; never substitutes a canned task policy."""

    def availability(self) -> dict[str, Any]:
        """Report the optional task-agent boundary to clients."""
        return {"available": False, "kind": "unconfigured", "message": "No task agent configured for this host."}

    async def run(self, task: dict[str, Any], invoke: Callable[..., Any], progress: Callable[..., Any]) -> None:
        """Reject invocation without a configured agent."""
        raise RuntimeError("No task agent configured for this host.")


class Claim(BaseModel):
    """Explicit ownership request; takeover defaults off."""
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["human", "agent", "joystick"] = "human"
    takeover: bool = False


class Session(BaseModel):
    """Private ownership credential, never an observer identity."""
    model_config = ConfigDict(extra="forbid", strict=True)
    session_id: str = Field(min_length=1, max_length=128)


class SimulationAction(Session):
    """Declared virtual fault injection or reset."""
    op: Literal["disconnect", "reconnect", "stall", "unstall", "limit_min", "limit_max", "clear_limits", "reset"]
    axis: str | None = None


class ToolTarget(BaseModel):
    """Read-only inverse-kinematics query in millimetres."""
    model_config = ConfigDict(extra="forbid", strict=True)
    target_mm: list[FiniteFloat] = Field(min_length=3, max_length=3)


class TaskGoal(BaseModel):
    """Goal for an explicitly configured task agent."""
    model_config = ConfigDict(extra="forbid", strict=True)
    goal: str = Field(min_length=1, max_length=2000)
    session_id: str | None = None
    reset: bool = False
    model: str | None = Field(default=None, min_length=3, max_length=200, pattern=r"^[^/\s]+/[^\s]+$")


def create_app(
    registry: MachineRegistry | None = None, *,
    package_paths: Sequence[str | Path] = (),
    task_agent: TaskAgent | None = None,
    task_directory: str | Path | None = None,
    web_root: str | Path | None = None,
    model_assets: dict[str, Path] | None = None,
) -> FastAPI:
    """Serve explicit machines with no example assets, agent, credentials or checkout required.

    Task history is ephemeral unless task_directory is supplied. Browser origins
    must match the host; authenticated remote access belongs in a trusted proxy.
    """
    model_assets = dict(model_assets or {})
    web_root = Path(web_root).resolve() if web_root is not None else None

    def bind_viewer(package: MachinePackage, root: Path, machine_id: str | None = None) -> None:
        """Bind the validated package viewer artifact without changing its identity."""
        assets = [a for a in package.artifacts if a.role == "viewer-scene"]
        if len(assets) > 1:
            raise ValueError("A machine package may have one viewer-scene artifact.")
        if assets:
            model_assets[machine_id or package.definition.machine_id] = (root/assets[0].path).resolve()

    if registry is None:
        registry = MachineRegistry()

    for path in package_paths:
        path = Path(path)
        package = load_machine_package(path)
        adapter = None
        if package.adapter.adapter_id == "forma.so101-mujoco":
            from forma_core.control.so101 import SO101Adapter
            scenes = [a for a in package.artifacts if a.role == "mujoco-scene"]
            if len(scenes) != 1:
                raise ValueError("SO-101 package requires exactly one hashed mujoco-scene artifact.")
            adapter = SO101Adapter(path.parent/scenes[0].path)
        elif package.adapter.adapter_id == "forma.mujoco-joints":
            from forma_core.control.mujoco_joints import MujocoJointAdapter, load_mujoco_configuration
            configurations = [a for a in package.artifacts if a.role == "mujoco-joints"]
            if len(configurations) != 1:
                raise ValueError("MuJoCo package requires exactly one hashed mujoco-joints artifact.")
            config_path = path.parent/configurations[0].path
            adapter = MujocoJointAdapter(load_mujoco_configuration(config_path), config_path.parent)
            if adapter.definition() != package.definition:
                raise ValueError("MuJoCo definition differs from the machine package.")
        elif package.adapter.adapter_id != "forma.ideal":
            raise ValueError("Register this adapter explicitly through MachineRegistry.add_package().")
        registry.add_package(package, adapter)
        bind_viewer(package, path.parent)

    task_agent = task_agent if task_agent is not None else UnavailableTaskAgent()
    temporary = TemporaryDirectory(prefix="openforma-control-") if task_directory is None else None
    tasks = MachineTaskRunner(registry, task_agent, task_directory if task_directory is not None else temporary.name)

    detach_bridge = SceneDetachBridge()
    retired: dict[str, tuple[str, dict[str, Any]]] = {}
    runtime_epoch = uuid4().hex
    observation_revisions: dict[str, int] = {}

    def observe(machine_id: str) -> dict[str, Any]:
        """Order full observations across HTTP and WS without inventing physical revisions."""
        machine = registry.get(machine_id)
        revision = observation_revisions.get(machine_id, 0) + 1
        if revision > 9007199254740991:
            raise ControlError("observation_sequence_exhausted")
        observation_revisions[machine_id] = revision
        return dict(sync={"format": "forma.control-state", "version": 1,
                          "epoch": runtime_epoch, "revision": revision},
                    telemetry=machine.snapshot(), events=list(machine.events)[-20:],
                    task=tasks.snapshot(machine_id))

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Tick registered runtimes and release resources on host shutdown."""
        async def run() -> None:
            """Advance each runtime using its declared update timing."""
            while True:
                for machine in registry.all():
                    machine.tick()
                await asyncio.sleep(min((m.definition.timing.update_ms for m in registry.all()), default=20)/1000)
        task = asyncio.create_task(run())
        try:
            yield
        finally:
            await tasks.close()
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            for machine in registry.all():
                if machine.owner:
                    machine.release(machine.owner["session_id"])
                if hasattr(machine.adapter, "close"):
                    machine.adapter.close()
            if temporary is not None:
                temporary.cleanup()

    app = FastAPI(title="OpenForma Control", version="0.2.0", lifespan=lifespan)
    app.state.registry = registry
    app.state.tasks = tasks

    @app.middleware("http")
    async def same_origin(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        """Reject cross-origin browser requests without enabling CORS."""
        origin = request.headers.get("origin")
        if origin and origin != f'{request.url.scheme}://{request.headers.get("host")}':
            return JSONResponse({"reason": "origin_not_allowed"}, status_code=403)
        response = await call_next(request)
        # This local development host must not mix a cached controller bundle
        # with new HTML or show stale task/telemetry responses after a rebuild.
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ControlError)
    async def control_error(request: Request, error: ControlError) -> JSONResponse:
        """Preserve runtime rejection reasons in the HTTP response."""
        return JSONResponse({"accepted": False, "reason": error.reason}, status_code=404 if error.reason == "unknown_machine" else 409)

    @app.get(PREFIX)
    async def machines() -> list[dict[str, Any]]:
        """Discover explicitly registered machine definitions."""
        return [m.definition.model_dump(mode="json") for m in registry.all()]

    @app.get("/api/control/v2/task-runner")
    async def task_runner() -> dict[str, Any]:
        """Report whether a task agent was explicitly installed."""
        return task_agent.availability() if hasattr(task_agent, "availability") else dict(available=True, kind="injected")

    @app.post(PREFIX+"/{machine_id}/tasks")
    async def start_task(machine_id: str, body: TaskGoal) -> Any:
        """Delegate a goal to the configured task runner."""
        if hasattr(task_agent, "availability") and not task_agent.availability()["available"]:
            return JSONResponse({"reason": task_agent.availability()["message"]}, status_code=503)
        return tasks.start(machine_id, body.goal, session_id=body.session_id, reset=body.reset, model=body.model)

    @app.get(PREFIX+"/{machine_id}/tasks/latest")
    async def latest_task(machine_id: str) -> Any:
        """Read the latest task for this machine."""
        registry.get(machine_id)
        return tasks.snapshot(machine_id)

    @app.post(PREFIX+"/{machine_id}/tasks/stop")
    async def stop_task(machine_id: str) -> Any:
        """Cancel the current task through the existing runner."""
        registry.get(machine_id)
        return tasks.cancel(machine_id)

    @app.get(PREFIX+"/{machine_id}/tasks/{task_id}")
    async def task_record(machine_id: str, task_id: str) -> dict[str, Any]:
        """Read a task only for its owning machine."""
        record = tasks.get(task_id)
        if record["machine_id"] != machine_id:
            raise ControlError("unknown_task")
        return record

    @app.get(PREFIX+"/{machine_id}/capabilities")
    async def capabilities(machine_id: str) -> dict[str, Any]:
        """Describe the control contract and explicit unsupported spatial fields."""
        machine = registry.get(machine_id)
        package = machine.action_execution.package if machine.action_execution else None
        discovery = None
        if callable(getattr(machine.adapter, 'describe', None)):
            discovery = (discover_declared_package(package, installed_adapter=machine.adapter) if package else
                discover_capabilities(machine.definition, machine.adapter.describe(),
                    installed_adapter=machine.adapter)).model_dump(mode='json')
        return dict(definition=machine.definition.model_dump(mode="json"), protocol_version=2,
                     state_sync={"format": "forma.control-state", "version": 1, "full_snapshot": True, "epoch": runtime_epoch},
                     spatial={"format": "forma.control-spatial", "version": 1,
                              "linear_unit": "mm", "angular_unit": "degree",
                              "joint_frames": "declared_joint_binding",
                              "world_frame": None, "world_up_axis": None,
                              "world_handedness": None, "body_poses": "unsupported",
                              "feedback_sources": ["simulated" if machine.definition.backend == "virtual" else "measured"],
                              "commanded_is_observed": False},
                     discovery=discovery,
                     command_schema=COMMAND_ADAPTER.json_schema(),
                      tool_ik=hasattr(machine.adapter, "inverse_kinematics"),
                      simulation_reset=machine.definition.backend == "virtual" and callable(getattr(machine.adapter, "fresh", None)),
                     machine_package=machine.action_execution.package.model_dump(mode="json") if machine.action_execution else None,
                     coordination="Common linear progress; interrupting any member freezes the entire previous coordinated group.")

    @app.get(PREFIX+"/{machine_id}/actions/{run_id}")
    async def action_result(machine_id: str, run_id: str) -> Any:
        """Read an authoritative action receipt after ticking the runtime."""
        machine = registry.get(machine_id)
        machine.tick()
        result = machine.action_execution.snapshot(run_id) if machine.action_execution else None
        if result is None:
            return JSONResponse({"reason": "unknown_action_run"}, status_code=404)
        return result

    @app.get(PREFIX+"/{machine_id}/paths/{run_id}")
    async def path_result(machine_id: str, run_id: str) -> Any:
        """Read native path progress; this endpoint never renews control authority."""
        machine = registry.get(machine_id)
        machine.tick()
        result = machine.path_execution.snapshot(run_id)
        if result is None:
            return JSONResponse({'reason':'unknown_path_run'},status_code=404)
        return result

    @app.post(PREFIX+"/{machine_id}/ik")
    async def inverse_kinematics(machine_id: str, body: ToolTarget) -> dict[str, Any]:
        """Query supported IK without executing the returned targets."""
        # A pure solver, not a motion command. Execution still uses the ordinary
        # owner/lease/sequence/rate/limit-checked v2 move command.
        adapter = registry.get(machine_id).adapter
        if not hasattr(adapter, "inverse_kinematics"):
            raise ControlError("tool_ik_unavailable")
        try:
            targets = adapter.inverse_kinematics(body.target_mm)
        except ValueError as error:
            raise ControlError(str(error)) from None
        return dict(targets=targets, target_mm=body.target_mm, executed=False,
                    path="Coordinated joint interpolation; not a Cartesian straight-line or collision-free path.")

    @app.get(PREFIX+"/{machine_id}/state")
    async def state(machine_id: str) -> dict[str, Any]:
        """Read telemetry, recent events and current task state."""
        machine = registry.get(machine_id)
        machine.tick()
        return observe(machine_id)

    @app.get(PREFIX+"/{machine_id}/model")
    async def model_asset(machine_id: str) -> Response:
        """Serve only validated package artifacts or explicitly configured viewer assets."""
        machine = registry.get(machine_id)
        file = model_assets.get(machine_id)
        if file is None:
            if web_root is None:
                return JSONResponse({"reason": "model_asset_unavailable"}, status_code=404)
            root = (web_root/"assets").resolve()
            file = (root/(machine.definition.model_asset or "missing")).resolve()
            if not file.is_relative_to(root):
                raise ControlError("invalid_model_asset")
        if not file.is_file():
            return JSONResponse({"reason": "model_asset_unavailable"}, status_code=404)
        return FileResponse(file, media_type="application/json")

    @app.post(PREFIX+"/{machine_id}/claim")
    async def claim(machine_id: str, body: Claim) -> dict[str, Any]:
        """Acquire control only through the runtime ownership rules."""
        if body.takeover:
            tasks.cancel(machine_id, reason="manual_takeover")
        return registry.get(machine_id).claim(body.name, kind=body.kind, takeover=body.takeover)

    @app.post(PREFIX+"/{machine_id}/lease")
    async def lease(machine_id: str, body: Session) -> dict[str, Any]:
        """Issue a lease to the current private session."""
        return registry.get(machine_id).lease(body.session_id)

    @app.post(PREFIX+"/{machine_id}/release")
    async def release(machine_id: str, body: Session) -> dict[str, bool]:
        """Release ownership and disarm through the runtime."""
        registry.get(machine_id).release(body.session_id)
        return {"released": True}

    @app.post(PREFIX+"/{machine_id}/scene-detach")
    async def scene_detach(machine_id: str, body: SceneDetach) -> dict[str, Any]:
        """Retire through the current owner, then durably detach the exact Rust guard."""
        machine = registry.get(machine_id)
        if body.runtime_epoch != runtime_epoch:
            raise ControlError("runtime_epoch_changed")
        scope = body.model_dump(exclude={"session_id", "expected_scene_revision", "scene_session_id"})
        previous = retired.get(machine_id)
        if previous is not None:
            if previous != (body.session_id, scope):
                raise ControlError("wrong_session")
        else:
            machine._require_owner(body.session_id)
        await asyncio.to_thread(detach_bridge.request, body, machine_id, commit=False)
        if previous is None:
            # Recheck ownership after the network read; retirement is synchronous.
            machine.retire(body.session_id)
            retired[machine_id] = (body.session_id, scope)
        if not machine.retired or machine.state != "DISARMED" or machine.execution_error is not None:
            raise ControlError("detach_stop_unverified")
        return await asyncio.to_thread(detach_bridge.request, body, machine_id, commit=True)

    @app.post(PREFIX+"/{machine_id}/command")
    async def command(machine_id: str, request: Request) -> dict[str, Any]:
        """Validate and execute a control-v2 envelope in the runtime."""
        try:
            packet = await request.json()
        except (ValueError, UnicodeDecodeError):
            raise ControlError("invalid_command") from None
        return registry.get(machine_id).command(packet)

    @app.post(PREFIX+"/{machine_id}/simulation")
    async def simulation(machine_id: str, body: SimulationAction) -> dict[str, Any]:
        """Apply only supported explicit simulation operations."""
        machine = registry.get(machine_id)
        machine._require_owner(body.session_id)
        adapter = machine.adapter
        if not isinstance(adapter, FirmwareSilAdapter) and callable(getattr(adapter, "fresh", None)):
            if body.op != "reset" or body.axis is not None:
                raise ControlError("unsupported_task_operation")
            fresh = adapter.fresh()
            machine.release(body.session_id)
            machine.replace_adapter(fresh)
            adapter.close()
            return dict(telemetry=machine.snapshot())
        if not isinstance(adapter, FirmwareSilAdapter):
            raise ControlError("not_a_firmware_simulation")
        axis_operations = {"stall", "unstall", "limit_min", "limit_max", "clear_limits"}
        if body.op in axis_operations:
            if body.axis not in adapter.injections:
                raise ControlError("unknown_axis")
            if body.op.startswith("limit") and adapter.profile.axes[body.axis].kind != "stepper":
                raise ControlError("axis_has_no_limit_switches")
            changes = {"stall": {"stalled": True}, "unstall": {"stalled": False},
                       "limit_min": {"minimum": True}, "limit_max": {"maximum": True},
                       "clear_limits": {"minimum": False, "maximum": False}}
            adapter.inject(body.axis, **changes[body.op])
        elif body.axis is not None:
            raise ControlError("unexpected_axis")
        elif body.op == "reset":
            fresh = adapter.fresh()
            machine.release(body.session_id)
            machine.replace_adapter(fresh)
            adapter.close()
        else:
            adapter.link_connected = body.op == "reconnect"
        machine.tick()
        return dict(telemetry=machine.snapshot())

    @app.websocket(PREFIX+"/{machine_id}/stream")
    async def stream(machine_id: str, ws: WebSocket) -> None:
        """Stream observer state and owner-only leases under the same-origin policy."""
        if ws.headers.get("origin") not in (None, f'{"https" if ws.url.scheme == "wss" else "http"}://{ws.headers.get("host")}'):
            await ws.close(code=1008); return
        try:
            machine = registry.get(machine_id)
        except ControlError:
            await ws.close(code=1008); return
        await ws.accept()
        session_id = ws.query_params.get("session_id")
        try:
            while True:
                data = observe(machine_id)
                if machine.owner and session_id == machine.owner["session_id"]:
                    data["lease"] = machine.lease(session_id)
                await ws.send_json(data)
                await asyncio.sleep(machine.definition.timing.telemetry_ms/1000)
        except (WebSocketDisconnect, RuntimeError, OSError):
            pass

    if web_root is not None:
        app.mount("/", StaticFiles(directory=web_root, html=True), name="studio")
    return app

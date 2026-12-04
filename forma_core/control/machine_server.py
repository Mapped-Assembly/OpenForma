"""Local HTTP host for declarative shared worlds using control protocol v2."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import Field

from .models import ControlModel
from .goal_verification import GoalContract
from .opencode_worker import OpenCodeTaskAgent
from .runtime import ControlError
from .shared_world import SharedWorld
from .tasks import TaskAgent
from .shared_agent import SharedTaskRunner

PREFIX = "/api/control/v2/machines"


class Claim(ControlModel):
    """Request exclusive control of one instance."""

    name: str = Field(min_length=1, max_length=80)
    kind: Literal["human", "agent", "joystick"] = "human"
    takeover: bool = False


class Session(ControlModel):
    """Machine-scoped ownership token."""

    session_id: str = Field(min_length=1, max_length=128)


class Goal(ControlModel):
    """Start a worker against a literal operator objective."""

    goal: str = Field(min_length=1, max_length=2000)
    session_id: str | None = None
    model: str | None = None
    reset: Literal[False] = False
    goal_contract: GoalContract | None = None


class Workers:
    """Isolate each machine's OpenCode process and workspace."""

    def __init__(self, world: SharedWorld, worker: Path, output: Path) -> None:
        self.members = {mid: OpenCodeTaskAgent(worker, output / "workers" / mid)
                        for mid in world.spec.machines}

    async def run(self, task: dict, invoke, progress) -> None:
        """Route only to the worker bound to the task's instance."""
        await self.members[task["machine_id"]].run(task, invoke, progress)


def create_app(manifest: Path, output: Path, *, worker: Path | None = None,
               agent: TaskAgent | None = None) -> FastAPI:
    """Construct a local-only host; all native access stays on one event loop."""
    world = SharedWorld(manifest)
    workers = Workers(world, worker, output) if worker is not None else None
    selected = agent or workers
    tasks = SharedTaskRunner(world, selected, output / "tasks") if selected else None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async def loop() -> None:
            interval = min(r.definition.timing.update_ms for r in world.registry.all()) / 1000
            while True:
                world.tick()
                await asyncio.sleep(interval)

        ticker = asyncio.create_task(loop())
        try:
            yield
        finally:
            ticker.cancel()
            await asyncio.gather(ticker, return_exceptions=True)
            if tasks:
                await tasks.close()
            for runtime in world.registry.all():
                if runtime.owner:
                    runtime.release(runtime.owner["session_id"])
            world.close()

    app = FastAPI(title="OpenForma shared machine server", lifespan=lifespan)
    app.state.world, app.state.registry, app.state.tasks = world, world.registry, tasks

    @app.middleware("http")
    async def local_origin(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and origin != f"{request.url.scheme}://{request.headers.get('host')}":
            return JSONResponse({"reason": "origin_not_allowed"}, status_code=403)
        if request.url.hostname not in {"localhost", "127.0.0.1", "::1", "testserver"}:
            return JSONResponse({"reason": "host_not_allowed"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ControlError)
    async def conflict(request: Request, error: ControlError):
        return JSONResponse({"reason": error.reason}, status_code=409)

    @app.get("/api/world")
    async def world_state():
        return world.snapshot()

    @app.get(PREFIX)
    async def machines():
        return [{"machine_id": r.instance_id, "definition": r.definition.model_dump(mode="json")}
                for r in world.registry.all()]

    @app.get(PREFIX + "/{machine_id}/capabilities")
    async def capabilities(machine_id: str):
        runtime = world.registry.get(machine_id)
        return runtime.action_execution.package.model_dump(mode="json")

    @app.get(PREFIX + "/{machine_id}/state")
    async def state(machine_id: str):
        return {"telemetry": world.registry.get(machine_id).snapshot(),
                "world_sequence": world.sequence, "world_sha256": world.spec.sha256}

    @app.post(PREFIX + "/{machine_id}/claim")
    async def claim(machine_id: str, body: Claim):
        if body.takeover:
            raise ControlError("shared_host_takeover_disabled")
        return world.registry.get(machine_id).claim(body.name, kind=body.kind)

    @app.post(PREFIX + "/{machine_id}/lease")
    async def lease(machine_id: str, body: Session):
        return world.registry.get(machine_id).lease(body.session_id)

    @app.post(PREFIX + "/{machine_id}/release")
    async def release(machine_id: str, body: Session):
        world.registry.get(machine_id).release(body.session_id)
        world.prune_reservations()
        return {"released": True}

    @app.post(PREFIX + "/{machine_id}/resources/{entity_id}/reserve")
    async def reserve(machine_id: str, entity_id: str, body: Session):
        return world.reserve(machine_id, body.session_id, entity_id)

    @app.post(PREFIX + "/{machine_id}/resources/{entity_id}/release")
    async def release_resource(machine_id: str, entity_id: str, body: Session):
        return world.reserve(machine_id, body.session_id, entity_id, release=True)

    @app.post(PREFIX + "/{machine_id}/command")
    async def command(machine_id: str, request: Request):
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            return JSONResponse({"reason": "json_required"}, status_code=415)
        raw = await request.body()
        if len(raw) > 1024 * 1024:
            return JSONResponse({"reason": "command_too_large"}, status_code=413)
        try:
            packet = await request.json()
        except ValueError:
            raise ControlError("invalid_command") from None
        return world.registry.get(machine_id).command(packet)

    @app.get(PREFIX + "/{machine_id}/actions/{run_id}")
    async def action(machine_id: str, run_id: str):
        result = world.registry.get(machine_id).action_execution.snapshot(run_id)
        if result is None:
            raise ControlError("unknown_action_run")
        return result

    @app.get(PREFIX + "/{machine_id}/paths/{run_id}")
    async def path(machine_id: str, run_id: str):
        result = world.registry.get(machine_id).path_execution.snapshot(run_id)
        if result is None:
            raise ControlError("unknown_path_run")
        return result

    @app.post(PREFIX + "/{machine_id}/tasks")
    async def start(machine_id: str, body: Goal):
        world.registry.get(machine_id)
        if tasks is None or (workers and agent is None and not workers.members[machine_id].availability()["available"]):
            return JSONResponse({"reason": "task_worker_unavailable"}, status_code=503)
        try:
            return tasks.start(machine_id, body.goal, session_id=body.session_id, model=body.model,
                               goal_contract=body.goal_contract)
        except ValueError as error:
            raise ControlError(str(error)) from None

    @app.get(PREFIX + "/{machine_id}/tasks/latest")
    async def latest(machine_id: str):
        world.registry.get(machine_id)
        return tasks.snapshot(machine_id) if tasks else None

    @app.get(PREFIX + "/{machine_id}/tasks/{task_id}")
    async def evidence(machine_id: str, task_id: str):
        world.registry.get(machine_id)
        if tasks is None:
            raise ControlError("unknown_task")
        record = tasks.get(task_id)
        if record["machine_id"] != machine_id:
            raise ControlError("unknown_task")
        return record

    @app.post(PREFIX + "/{machine_id}/tasks/stop")
    async def stop(machine_id: str):
        # Trusted local operator may cancel a task without its private worker token.
        world.registry.get(machine_id)
        return tasks.cancel(machine_id) if tasks else None

    return app


def main() -> None:
    """Launch on loopback; external exposure is not supported."""
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--worker", type=Path)
    parser.add_argument("--port", type=int, default=8767)
    args = parser.parse_args()
    uvicorn.run(create_app(args.manifest, args.output, worker=args.worker),
                host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()

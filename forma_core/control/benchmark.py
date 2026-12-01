"""Run frozen declarative benchmark cases against the real shared-world worker."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.metadata
import json
from pathlib import Path
from typing import Any

from pydantic import Field

from .goal_verification import GoalContract
from .models import ControlModel
from .opencode_worker import OpenCodeTaskAgent
from .package import digest
from .shared_agent import SharedTaskRunner
from .shared_world import SharedWorld
from .tasks import TERMINAL


class Case(ControlModel):
    """One immutable task and independently authored acceptance contract."""

    case_id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    domain: str
    manifest: str
    world_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    machine_id: str
    goal: str = Field(min_length=1, max_length=2000)
    contract: GoalContract


class Suite(ControlModel):
    """A frozen set of cases with no embedded action sequences."""

    cases: list[Case] = Field(min_length=2, max_length=100)


def write_json(path: Path, value: Any) -> None:
    """Write finite JSON evidence."""
    path.write_text(json.dumps(value, indent=2, allow_nan=False)+"\n", encoding="utf-8")


async def run_case(case: Case, root: Path, output: Path, worker: Path,
                   model: str, timeout: float) -> dict:
    """Execute one real-model task in a newly initialized native world."""
    output.mkdir(parents=True, exist_ok=False)
    world = None
    runner = None
    ticker = None
    result = {"case_id": case.case_id, "domain": case.domain, "status": "error",
              "world_sha256": case.world_sha256, "goal_sha256": case.contract.sha256,
              "model_requested": model, "execution_mode": "real-model", "verified": False}
    try:
        manifest = (root / case.manifest).resolve()
        if not manifest.is_relative_to(root):
            raise ValueError("Manifest escapes suite directory")
        world = SharedWorld(manifest)
        if world.spec.sha256 != case.world_sha256:
            raise ValueError("Frozen world hash mismatch")
        package = world.registry.get(case.machine_id).action_execution.package
        result["package_sha256"] = package.sha256
        agent = OpenCodeTaskAgent(worker, output / "worker")
        if not agent.availability()["available"]:
            raise RuntimeError(agent.availability()["message"])
        runner = SharedTaskRunner(world, agent, output / "tasks", timeout_s=timeout)
        async def tick() -> None:
            """Advance world and persist sampled physical observations."""
            with (output / "trace.jsonl").open("w", encoding="utf-8") as trace:
                while True:
                    world.tick()
                    trace.write(json.dumps(world.snapshot(), allow_nan=False)+"\n")
                    await asyncio.sleep(.02)
        ticker = asyncio.create_task(tick())
        task = runner.start(case.machine_id, case.goal, model=model, goal_contract=case.contract)
        deadline = asyncio.get_running_loop().time() + timeout + 5
        while asyncio.get_running_loop().time() < deadline:
            record = runner.get(task["task_id"])
            if record["status"] in TERMINAL:
                result.update(status=record["status"], reason=record["reason"],
                              model_actual=record["model"], task_id=record["task_id"],
                              actions=record["action_count"],
                              verified=record["status"] == "completed" and
                              record["reason"] == "host_goal_verified" and
                              bool(record.get("goal_verification", {}).get("satisfied")))
                break
            if ticker.done():
                ticker.result()
                raise RuntimeError("World ticker ended")
            await asyncio.sleep(.05)
        else:
            runner.cancel(case.machine_id, reason="benchmark_timeout")
            result.update(status="failed", reason="benchmark_timeout")
        write_json(output / "final-world.json", world.snapshot())
    except Exception as error:
        result.update(status="error", reason=f"{type(error).__name__}: {error}")
    finally:
        if ticker:
            ticker.cancel()
            await asyncio.gather(ticker, return_exceptions=True)
        if runner:
            await runner.close()
        if world:
            world.close()
        write_json(output / "result.json", result)
    return result


async def run_suite(path: Path, output: Path, worker: Path, model: str,
                    timeout: float) -> dict:
    """Freeze the case list and worker digest before executing any case."""
    suite = Suite.model_validate_json(path.read_bytes())
    if len({c.case_id for c in suite.cases}) != len(suite.cases):
        raise ValueError("Duplicate case IDs")
    if len({c.domain for c in suite.cases}) < 2:
        raise ValueError("Require at least two declared domains")
    if len({c.world_sha256 for c in suite.cases}) < 2:
        raise ValueError("Require distinct frozen worlds")
    output.mkdir(parents=True, exist_ok=False)
    frozen = suite.model_dump(mode="json")
    worker_hash = hashlib.sha256(worker.read_bytes()).hexdigest()
    write_json(output / "suite.json", frozen)
    report = {"suite_sha256": digest(frozen), "worker_sha256": worker_hash,
              "openforma_version": importlib.metadata.version("openforma"),
              "model_requested": model, "seed": None,
              "seed_note": "Provider seed is not exposed by the current worker.",
              "results": []}
    for case in suite.cases:
        if hashlib.sha256(worker.read_bytes()).hexdigest() != worker_hash:
            raise RuntimeError("Worker changed during frozen suite")
        report["results"].append(await run_case(case,path.resolve().parent,output/case.case_id,
                                                worker,model,timeout))
        write_json(output/"report.json",report)
    results = report["results"]
    report["counts"] = {"attempted": len(results),
                        "verified": sum(r["verified"] for r in results),
                        "failed_or_error": sum(not r["verified"] for r in results)}
    hashes = {r.get("package_sha256") for r in results}
    report["same_machine_package"] = len(hashes) == 1 and None not in hashes
    report["positive_case_gate_passed"] = report["same_machine_package"] and all(r["verified"] for r in results)
    report["release_gate_passed"] = False
    report["remaining_gates"] = ["independent negative-case and interruption/replan evidence", "installed-wheel provenance", "review of physical contact/lift history and meaningful topology variation"]
    write_json(output/"report.json",report)
    return report


def main() -> None:
    """Run a frozen suite using explicit provider/model configuration."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--worker", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--timeout", type=float, default=300)
    args = parser.parse_args()
    if not 0 < args.timeout <= 900:
        parser.error("Timeout must be positive and at most 900 seconds")
    report = asyncio.run(run_suite(args.suite,args.output,args.worker,args.model,args.timeout))
    print(json.dumps(report,indent=2))
    raise SystemExit(0 if report["positive_case_gate_passed"] else 1)


if __name__ == "__main__":
    main()

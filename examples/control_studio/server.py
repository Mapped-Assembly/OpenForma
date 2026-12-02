"""Control Studio example assets and defaults over the installed control host."""
from __future__ import annotations

import importlib.util
from pathlib import Path
from collections.abc import Sequence
from fastapi import FastAPI
from forma_core.control import MachineDefinition, MachineRegistry, MachineRuntime
from forma_core.control.host import create_app as create_control_app
from forma_core.control.package import MachinePackage, load_machine_package
from forma_core.control.tasks import TaskAgent
from forma_core.control.opencode_worker import OpenCodeTaskAgent
from forma_core.firmware.sil.adapter import FirmwareSilAdapter
from forma_core.firmware.sil.build import library_name
from forma_core.firmware.sil.simulator import FirmwareProfile

ROOT = Path(__file__).resolve().parent


def create_app(registry: MachineRegistry | None = None, *, package_paths: Sequence[str | Path] = (),
               task_agent: TaskAgent | None = None, task_directory: str | Path | None = None) -> FastAPI:
    """Retain example discovery and UI while sharing all installed HTTP routes."""
    model_assets: dict[str, Path] = {}

    def bind_viewer(package: MachinePackage, root: Path, machine_id: str | None = None) -> None:
        """Retain model bindings for example-discovered machines."""
        assets = [a for a in package.artifacts if a.role == "viewer-scene"]
        if len(assets) > 1:
            raise ValueError("A machine package may have one viewer-scene artifact.")
        if assets:
            model_assets[machine_id or package.definition.machine_id] = (root/assets[0].path).resolve()

    if registry is None:
        registry = MachineRegistry()
        for file in sorted((ROOT/"definitions").glob("*.json")):
            definition = MachineDefinition.model_validate_json(file.read_text())
            package_path = ROOT/"generated"/definition.machine_id/"machine-package.json"
            package = load_machine_package(package_path) if package_path.is_file() else None
            registry.add(MachineRuntime(definition, package=package))
            if package:
                bind_viewer(package, package_path.parent)
            library = ROOT/"generated/firmware"/library_name()
            profile_path = ROOT/"profiles"/file.name
            if library.is_file() and profile_path.is_file():
                profile = FirmwareProfile.model_validate_json(profile_path.read_text(encoding="utf-8"))
                sil = definition.model_copy(update={"machine_id": definition.machine_id+"-sil", "name": definition.name+" · Firmware SIL",
                    "description": "Compiled C++ controller drives simulated " + ("servo PWM." if len(definition.axes) == 1 else "step/direction outputs.")})
                adapter = FirmwareSilAdapter(sil, profile, library)
                sil_package = None
                if package:
                    from forma_core.control.package import MachinePackage
                    body = package.model_dump(mode="json")
                    body.update(definition=sil.model_dump(mode="json"), adapter=adapter.describe().model_dump(mode="json"))
                    sil_package = MachinePackage.model_validate(body)
                registry.add(MachineRuntime(sil, adapter, package=sil_package))
                if sil_package:
                    bind_viewer(sil_package, package_path.parent, sil.machine_id)
        scene = ROOT/"generated/so101/pick-place.xml"
        if scene.is_file() and (ROOT/"web/assets/so101-scene.json").is_file() and importlib.util.find_spec("mujoco"):
            from forma_core.control.so101 import SO101Adapter
            robot = SO101Adapter(scene)
            package_path = scene.parent/"machine-package.json"
            package = load_machine_package(package_path) if package_path.is_file() else None
            registry.add(MachineRuntime(robot.definition(), robot, package=package))
            if package:
                bind_viewer(package, package_path.parent)

    task_agent = task_agent if task_agent is not None else OpenCodeTaskAgent(
        ROOT/"task_worker.mjs", ROOT/"generated/agent-workspace", env_files=[ROOT.parent.parent/".env"])
    return create_control_app(registry, package_paths=package_paths, task_agent=task_agent,
        task_directory=task_directory if task_directory is not None else ROOT/"generated/tasks",
        web_root=ROOT/"web", model_assets=model_assets)


if __name__ == "__main__":
    import argparse
    import uvicorn
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--machine-package", action="append", default=[], help="Additional validated package (ideal or SO-101 adapter).")
    args = parser.parse_args()
    uvicorn.run(create_app(package_paths=args.machine_package), host="127.0.0.1", port=args.port, log_level="warning")

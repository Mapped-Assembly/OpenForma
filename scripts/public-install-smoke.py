"""Smoke-test the public OpenForma distribution without source builds or local bundles."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import time
from typing import Any
from urllib.request import build_opener, ProxyHandler
import venv


def run_test(root: Path, version: str) -> None:
    """Install from PyPI, acquire default components, exercise and stop the workspace."""
    root.mkdir(parents=True, exist_ok=False)
    env = os.environ.copy()
    for key in list(env):
        if key.startswith(("PIP_", "FORMA_")) or key in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"}:
            env.pop(key)
    env.update(PIP_CONFIG_FILE=os.devnull, PIP_NO_CACHE_DIR="1",
               FORMA_COMPONENT_CACHE=str(root / "components"))
    venv.EnvBuilder(with_pip=True).create(root / "venv")
    scripts = root / "venv" / ("Scripts" if os.name == "nt" else "bin")
    python = scripts / ("python.exe" if os.name == "nt" else "python")
    cli = scripts / ("forma.exe" if os.name == "nt" else "forma")
    subprocess.run([str(python), "-m", "pip", "install", "--index-url",
                    "https://pypi.org/simple", "openforma==" + version],
                   cwd=root, env=env, check=True, timeout=900)
    workspace = root / "project"
    command = [str(cli)]

    def invoke(action: str, *args: str) -> dict[str, Any]:
        """Run the public entry point and decode its final JSON line."""
        result = subprocess.run(command + [action, "--workspace", str(workspace), *args],
                                cwd=root, env=env, capture_output=True, text=True, timeout=90)
        if result.returncode:
            raise RuntimeError(result.stderr + result.stdout)
        return json.loads(result.stdout.strip().splitlines()[-1])

    def request(url: str) -> Any:
        """Check real local HTTP responses without inheriting proxy settings."""
        with build_opener(ProxyHandler({})).open(url, timeout=5) as response:
            assert response.status == 200
            return response.read()

    def start(log: Path) -> tuple[subprocess.Popen[bytes], dict[str, Any]]:
        """Wait for public CLI readiness, including download and bootstrap."""
        with log.open("wb") as stream:
            child = subprocess.Popen(command + ["start", "--workspace", str(workspace), "--no-browser"],
                                     cwd=root, env=env, stdout=stream, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 1200
            while time.monotonic() < deadline:
                if child.poll() is not None:
                    raise RuntimeError("Launcher exited: " + log.read_text(errors="replace")[-8000:])
                try:
                    state = invoke("status")
                    if state["status"] == "ready":
                        return child, state
                except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired):
                    pass
                time.sleep(2)
            raise RuntimeError("Public workspace never became ready")
        except BaseException:
            cleanup(child)
            raise

    def cleanup(child: subprocess.Popen[bytes]) -> None:
        """Stop only the test workspace, with bounded fallback on the owned launcher."""
        if child.poll() is None:
            try:
                invoke("stop")
                child.wait(timeout=60)
            except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired):
                child.terminate()
                try:
                    child.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=15)

    child, state = start(root / "startup.log")
    try:
        pin = json.loads((workspace / ".forma/components.json").read_text())
        platform = "windows-x86_64" if os.name == "nt" else "linux-x86_64"
        manifest = "workspace-windows-x86_64.json" if os.name == "nt" else "workspace.json"
        expected = "https://github.com/Mapped-Assembly/OpenForma/releases/download/openforma-v" + version + "/"
        assert pin["manifest_url"] == expected + manifest, pin
        assert pin["platform"] == platform and pin["openforma_version"] == version, pin
        assert pin["url"] == expected + "forma-workspace-" + platform + ".tar.gz", pin
        bundle = root / "components" / pin["sha256"]
        assert json.loads((bundle / "verified.json").read_text()) == pin["sha256"]
        installed = json.loads((bundle / "manifest.json").read_text())
        assert installed["openforma_release"]["version"] == version
        health = json.loads(request(state["endpoint"] + "/health"))
        assert health["status"] == "ready" and health["identity"] == state["identity"]
        assert request(state["url"]), "Dashboard returned no content"
        duplicate = invoke("start", "--no-browser")
        assert duplicate["status"] == "already_running"
        assert duplicate["identity"] == state["identity"]
        assert invoke("stop")["status"] == "stopped"
        assert child.wait(timeout=60) == 0
        assert invoke("status")["status"] == "stopped"
    finally:
        cleanup(child)
    child, restarted = start(root / "restart.log")
    try:
        assert restarted["identity"]["workspace_id"] == state["identity"]["workspace_id"]
        assert restarted["identity"]["session_id"] != state["identity"]["session_id"]
        assert json.loads((workspace / ".forma/components.json").read_text()) == pin
        assert "Downloading Forma workspace components" not in (root / "restart.log").read_text(errors="replace")
        assert invoke("stop")["status"] == "stopped"
        assert child.wait(timeout=60) == 0
    finally:
        cleanup(child)
    print(json.dumps({"status": "passed", "version": version, "platform": platform,
                      "manifest": pin["manifest_url"], "sha256": pin["sha256"],
                      "bundle": installed}, indent=2))


def main() -> None:
    """Accept a published version and an unused test directory."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    run_test(args.root.resolve(), args.version)


if __name__ == "__main__":
    main()

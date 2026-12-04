"""Configured control-host bridge; no caller-selected URL or exposed adapter credential."""
from __future__ import annotations

import json
import os
from typing import Any
from urllib.parse import quote, urlsplit
from urllib.request import Request, HTTPRedirectHandler, ProxyHandler, build_opener
from pydantic import BaseModel, ConfigDict, Field
from .runtime import ControlError


class SceneDetach(BaseModel):
    """Exact scene pin and both service identities reviewed by the owning agent."""
    model_config = ConfigDict(extra="forbid", strict=True)
    session_id: str = Field(min_length=1, max_length=128)
    workspace_id: str = Field(min_length=1, max_length=128)
    scene_session_id: str = Field(min_length=1, max_length=128)
    scene_id: str = Field(min_length=1, max_length=100)
    expected_scene_revision: int = Field(ge=0)
    dependency_id: str = Field(min_length=1, max_length=100)
    instance_id: str = Field(min_length=1, max_length=100)
    asset_id: str = Field(min_length=1, max_length=128)
    asset_version: int = Field(ge=0)
    runtime_epoch: str = Field(min_length=1, max_length=128)


class NoRedirect(HTTPRedirectHandler):
    """Never forward the private adapter credential to a redirect destination."""
    def redirect_request(self, req: Request, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        """Reject redirects, including redirects between local services."""
        return None


class SceneDetachBridge:
    """One operator-configured local Rust service, disabled unless both settings exist."""
    def __init__(self) -> None:
        """Validate deployment settings once, before accepting requests."""
        self.endpoint = os.environ.get("FORMA_SCENE_ENDPOINT", "")
        self.token = os.environ.get("FORMA_RUNTIME_ADAPTER_TOKEN", "")
        # A shared token alone is also used by Rust and need not enable this host.
        if self.endpoint:
            url = urlsplit(self.endpoint)
            if (url.scheme != "http" or url.hostname not in ("127.0.0.1", "localhost")
                    or not url.port or url.username or url.password or url.path or url.query or url.fragment
                    or len(self.token) < 32):
                raise ValueError("Configure one exact loopback FORMA_SCENE_ENDPOINT and a 32+ character adapter token")
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def request(self, body: SceneDetach, machine_id: str, *, commit: bool) -> dict[str, Any]:
        """Read/check the exact guard or commit its removal after runtime retirement."""
        if not self.endpoint:
            raise ControlError("scene_detach_unconfigured")
        headers = {"X-Forma-Workspace": body.workspace_id, "X-Forma-Session": body.scene_session_id}
        payload = {key: getattr(body, key) for key in ("expected_scene_revision", "dependency_id", "instance_id", "asset_id", "asset_version")}
        payload["runtime_owner"] = {"machine_id": machine_id, "epoch": body.runtime_epoch}
        route = "/v1/scenes/" + quote(body.scene_id, safe="")
        if commit:
            route += "/runtime-detach"
            headers.update({"Content-Type": "application/json", "X-Forma-Runtime-Adapter": self.token})
        request = Request(self.endpoint+route, headers=headers, data=json.dumps(payload).encode() if commit else None)
        try:
            with self.opener.open(request, timeout=2) as response:
                data = response.read(8*1024*1024+1)
                if len(data) > 8*1024*1024:
                    raise ValueError("oversized response")
                result = json.loads(data)
        except Exception as error:
            raise ControlError("scene_detach_unconfirmed") from error
        if not commit:
            scene = result.get("scene", {})
            dep = next((d for d in scene.get("dependencies", []) if d["id"] == body.dependency_id), None)
            instance = next((i for i in scene.get("instances", []) if i["id"] == body.instance_id), None)
            if (scene.get("revision") != body.expected_scene_revision or not dep or not instance
                    or dep.get("kind") != "runtime" or dep.get("instance_id") != body.instance_id
                    or dep.get("entity_id") != body.instance_id or dep.get("runtime_owner") != payload["runtime_owner"]
                    or instance.get("asset_id") != body.asset_id or instance.get("asset_version") != body.asset_version):
                raise ControlError("scene_binding_changed")
        elif result.get("detached") is not True:
            raise ControlError("scene_detach_unconfirmed")
        return result

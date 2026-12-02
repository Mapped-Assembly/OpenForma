"""Installed host boundary tests; runtime execution tests remain shared with Control Studio."""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from forma_core.control import MachineRegistry, MachineRuntime
from forma_core.control.host import create_app
from tests.control.test_package import package_fixture


class HostTests(unittest.TestCase):
    """Exercise the reusable host without example assets or an implicit agent."""

    def test_empty_host_and_ephemeral_cleanup(self) -> None:
        """An empty registry runs and shuts down without a timer failure or persisted journal."""
        app = create_app()
        directory = app.state.tasks.directory
        with TestClient(app) as client:
            self.assertEqual(client.get('/api/control/v2/machines').json(), [])
            self.assertFalse(client.get('/api/control/v2/task-runner').json()['available'])
            self.assertEqual(client.get('/').status_code, 404)
        self.assertFalse(directory.exists())

    def test_explicit_package_and_spatial_unknowns(self) -> None:
        """Load a JSON package without discovering example machines or claiming world poses."""
        with TemporaryDirectory() as temporary:
            path = Path(temporary)/'machine.json'
            path.write_text(package_fixture().model_dump_json())
            with TestClient(create_app(package_paths=[path])) as client:
                base = '/api/control/v2/machines/fixture'
                self.assertEqual(len(client.get('/api/control/v2/machines').json()), 1)
                caps = client.get(base+'/capabilities').json()
                self.assertEqual(caps['protocol_version'], 2)
                self.assertEqual(caps['spatial']['version'], 1)
                self.assertEqual(caps['spatial']['linear_unit'], 'mm')
                self.assertEqual(caps['spatial']['angular_unit'], 'degree')
                self.assertIsNone(caps['spatial']['world_frame'])
                self.assertEqual(caps['spatial']['body_poses'], 'unsupported')
                self.assertEqual(caps['spatial']['feedback_sources'], ['simulated'])
                self.assertFalse(caps['spatial']['commanded_is_observed'])
                self.assertEqual(client.get(base+'/model').status_code, 404)
                self.assertEqual(client.post(base+'/tasks', json={'goal':'move'}).status_code, 503)
                self.assertEqual(client.post(base+'/command', json={'protocol_version':99}).status_code, 409)

    def test_origin_policy_and_shutdown_release(self) -> None:
        """Both transports reject cross-origin clients; shutdown retains runtime release behavior."""
        package = package_fixture()
        registry = MachineRegistry()
        runtime = MachineRuntime(package.definition, package=package)
        registry.add(runtime)
        with TestClient(create_app(registry)) as client:
            base = '/api/control/v2/machines/fixture'
            self.assertEqual(client.get(base+'/state', headers={'Origin':'https://other.example'}).status_code, 403)
            self.assertEqual(client.get(base+'/state', headers={'Origin':'http://testserver'}).status_code, 200)
            response = client.options(base+'/claim', headers={'Origin':'https://other.example','Access-Control-Request-Method':'POST'})
            self.assertEqual(response.status_code, 403)
            self.assertNotIn('access-control-allow-origin', response.headers)
            with self.assertRaises(WebSocketDisconnect):
                with client.websocket_connect(base+'/stream', headers={'Origin':'https://other.example'}):
                    pass
            claim = client.post(base+'/claim', json={'name':'host-test'}).json()
            command = dict(protocol_version=2,session_id=claim['session_id'],lease_id=claim['lease_id'],seq=0,op='arm')
            self.assertTrue(client.post(base+'/command', json=command).json()['accepted'])
            self.assertEqual(runtime.state, 'ARMED')
        self.assertIsNone(runtime.owner)
        self.assertEqual(runtime.state, 'DISARMED')

    def test_persistent_journal_and_invalid_package(self) -> None:
        """User-selected journals survive shutdown; invalid bindings fail before serving."""
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)/'journal'
            with TestClient(create_app(task_directory=directory)):
                pass
            self.assertTrue(directory.is_dir())
            raw = package_fixture().model_dump(mode='json')
            raw['definition']['axes'][0]['unit'] = 'pixels'
            path = Path(temporary)/'invalid.json'
            path.write_text(json.dumps(raw))
            with self.assertRaises(ValueError):
                create_app(package_paths=[path])

    def test_snapshot_order_and_restart_epoch(self) -> None:
        """HTTP and WS share increasing observation revisions; a new host has a new epoch."""
        package = package_fixture()
        def host() -> object:
            """Create an independent runtime host with the same public machine identity."""
            registry = MachineRegistry()
            registry.add(MachineRuntime(package.definition, package=package))
            return create_app(registry)
        base = '/api/control/v2/machines/fixture'
        with TestClient(host()) as client:
            self.assertEqual(client.get(base+'/capabilities').json()['state_sync']['version'], 1)
            first = client.get(base+'/state').json()
            with client.websocket_connect(base+'/stream') as ws:
                streamed = ws.receive_json()
            last = client.get(base+'/state').json()
            self.assertEqual(first['sync']['epoch'], last['sync']['epoch'])
            self.assertEqual(first['sync']['epoch'], streamed['sync']['epoch'])
            self.assertLess(first['sync']['revision'], streamed['sync']['revision'])
            self.assertLess(streamed['sync']['revision'], last['sync']['revision'])
            self.assertLessEqual(len(last['events']), 20)
        with TestClient(host()) as client:
            restarted = client.get(base+'/state').json()
            self.assertNotEqual(first['sync']['epoch'], restarted['sync']['epoch'])
            self.assertEqual(restarted['sync']['revision'], 1)

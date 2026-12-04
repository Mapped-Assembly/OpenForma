"""Retirement fencing and explicit retry across the two-service detach boundary."""
from __future__ import annotations
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from forma_core.control import MachineRegistry, MachineRuntime, ControlError
from forma_core.control.host import create_app
from tests.control.test_package import package_fixture


class DetachTests(unittest.TestCase):
    """The runtime owner must retire before its trusted bridge may remove any guard."""
    def test_failed_commit_fences_motion_and_allows_only_explicit_owner_retry(self) -> None:
        """A failed Rust request never re-enables execution or grants another owner access."""
        package = package_fixture()
        machine = MachineRuntime(package.definition, package=package)
        registry = MachineRegistry(); registry.add(machine)
        with TestClient(create_app(registry)) as client:
            base = '/api/control/v2/machines/fixture'
            epoch = client.get(base+'/capabilities').json()['state_sync']['epoch']
            session = client.post(base+'/claim', json={'name':'owner'}).json()['session_id']
            body = dict(session_id=session,workspace_id='workspace',scene_session_id='rust-boot',scene_id='scene',
                        expected_scene_revision=2,dependency_id='guard',instance_id='body',asset_id='asset',asset_version=0,runtime_epoch=epoch)
            calls: list[bool] = []
            def bridge(request: object, machine_id: str, *, commit: bool) -> dict:
                """Emulate an unavailable durable commit after a verified preflight."""
                calls.append(commit)
                if commit:
                    self.assertTrue(machine.retired); self.assertIsNone(machine.owner)
                    raise ControlError('scene_detach_unconfirmed')
                return {}
            with patch('forma_core.control.host.SceneDetachBridge.request', side_effect=bridge):
                self.assertEqual(client.post(base+'/scene-detach',json={**body,'session_id':'wrong'}).json()['reason'],'wrong_session')
                self.assertFalse(machine.retired); self.assertEqual(calls,[])
                self.assertEqual(client.post(base+'/scene-detach',json={**body,'runtime_epoch':'old'}).json()['reason'],'runtime_epoch_changed')
                self.assertEqual(client.post(base+'/scene-detach',json=body).json()['reason'],'scene_detach_unconfirmed')
                self.assertEqual(calls,[False,True])
            self.assertEqual(client.post(base+'/claim',json={'name':'other','takeover':True}).json()['reason'],'runtime_retired')
            self.assertEqual(client.post(base+'/lease',json={'session_id':session}).json()['reason'],'wrong_session')
            with patch('forma_core.control.host.SceneDetachBridge.request', return_value={'detached':True}):
                self.assertEqual(client.post(base+'/scene-detach',json={**body,'asset_id':'another'}).json()['reason'],'wrong_session')
                self.assertTrue(client.post(base+'/scene-detach',json=body).json()['detached'])
            self.assertEqual(machine.state,'DISARMED')

    def test_unconfigured_bridge_preserves_ownership_and_guard(self) -> None:
        """No server-side adapter means there is no detach operation."""
        registry=MachineRegistry(); package=package_fixture(); machine=MachineRuntime(package.definition,package=package);registry.add(machine)
        with patch.dict('os.environ',{'FORMA_SCENE_ENDPOINT':''}), TestClient(create_app(registry)) as client:
            base='/api/control/v2/machines/fixture';session=client.post(base+'/claim',json={'name':'owner'}).json()['session_id']
            epoch=client.get(base+'/capabilities').json()['state_sync']['epoch']
            result=client.post(base+'/scene-detach',json=dict(session_id=session,workspace_id='w',scene_session_id='s',scene_id='scene',expected_scene_revision=0,dependency_id='g',instance_id='i',asset_id='a',asset_version=0,runtime_epoch=epoch))
            self.assertEqual(result.json()['reason'],'scene_detach_unconfigured');self.assertFalse(machine.retired);self.assertIsNotNone(machine.owner)

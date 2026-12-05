"""Installed guidance distinguishes missing configuration from absent native motion."""
from __future__ import annotations
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from forma_core.workspace_motion import discover_motion, install_agent_guidance, motion_instructions


class MotionGuidanceTests(unittest.TestCase):
    """Exercise passive discovery and preservation of user-owned instructions."""
    def test_preserves_existing_agents_and_is_idempotent(self) -> None:
        """Existing user instructions survive repeated onboarding verbatim."""
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            path = workspace / 'AGENTS.md'
            path.write_text('User-owned instructions.\n')
            install_agent_guidance(workspace)
            first = path.read_text()
            install_agent_guidance(workspace)
            self.assertEqual(path.read_text(), first)
            self.assertTrue(first.startswith('User-owned instructions.\n'))
            self.assertIn('openindustries.rust_motion_discover', first)
            self.assertIn('never use repeated per-link scene commands', first)

    def test_component_and_configuration_states_are_distinct(self) -> None:
        """A native runtime can exist while the selected bundle lacks the example."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch('forma_core.workspace_motion.platform.system', return_value='Linux'):
                self.assertEqual(discover_motion(root, None)['example']['status'], 'missing_components')
            with patch('forma_core.workspace_motion.platform.system', return_value='Windows'):
                self.assertEqual(discover_motion(root, None)['example']['status'], 'unsupported_platform')
            for name in ('run-agent-demo.py', 'scripts/agent-demo.mjs', 'samples/articulated-agent/machine.json', 'samples/articulated-agent/workflow.json'):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('{}')
            (root / 'manifest.json').write_text(json.dumps({'agent_demo': {'python': '3.12'}}))
            with patch('forma_core.workspace_motion.platform.system', return_value='Linux'):
                guide = discover_motion(root, root)
                self.assertEqual(guide['example']['status'], 'available')
                self.assertEqual(guide['native_motion']['workspace_attachment'], 'not_configured')
                self.assertTrue(guide['native_motion']['supported'])
                self.assertFalse(guide['evidence']['contact_physics_proven'])
            with patch('forma_core.workspace_motion.platform.system', return_value='Windows'):
                self.assertEqual(discover_motion(root, root)['example']['status'], 'unsupported_platform')
            self.assertIn('stateFrame()', motion_instructions())
            self.assertFalse((root / '.forma').exists(), 'Discovery must not start or initialize services')


if __name__ == '__main__':
    unittest.main()

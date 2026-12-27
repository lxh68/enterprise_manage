import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from modules.email.domain import EmailError
from modules.email.node_renderer import NodeEmailRenderer


class NodeEmailRendererTests(unittest.TestCase):
    def test_fixed_worker_and_no_unrelated_credentials_forwarded(self):
        with tempfile.TemporaryDirectory() as tmp:
            node = Path(tmp)/'node'
            node.touch()
            renderer = NodeEmailRenderer(node)
            with patch.dict(os.environ, {'UNRELATED_TEST_SECRET': 'synthetic-only', 'NODE_OPTIONS': 'invalid'}), \
                 patch('modules.email.node_renderer.subprocess.run', return_value=subprocess.CompletedProcess([], 0, b'{"kind":"eml"}', b'')) as run:
                self.assertEqual(renderer({}, 'eml'), {'kind': 'eml'})
                args, kwargs = run.call_args
                self.assertEqual(args[0][0], str(node.resolve()))
                self.assertEqual(Path(args[0][1]).name, 'export_worker.mjs')
                self.assertNotIn('UNRELATED_TEST_SECRET', kwargs['env'])
                self.assertNotIn('NODE_OPTIONS', kwargs['env'])
                self.assertEqual(kwargs['timeout'], 40)

    def test_failure_does_not_leak_worker_errors_or_hold_the_slot(self):
        with tempfile.TemporaryDirectory() as tmp:
            node = Path(tmp)/'node'
            node.touch()
            renderer = NodeEmailRenderer(node)
            with patch('modules.email.node_renderer.subprocess.run', side_effect=subprocess.TimeoutExpired('private-path', 40)):
                for _ in range(3):
                    with self.assertRaises(EmailError) as error:
                        renderer({}, 'png')
                    self.assertEqual(error.exception.code, 'EXPORT_FAILED')
                    self.assertNotIn('private-path', str(error.exception))
            renderer._slots.acquire()
            renderer._slots.acquire()
            with self.assertRaises(EmailError) as error:
                renderer({}, 'eml')
            self.assertEqual(error.exception.code, 'UNAVAILABLE')

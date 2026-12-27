import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class CustomerScopeProfileTests(unittest.TestCase):
    def test_profile_scope_in_isolated_service_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            environment = dict(os.environ, KULONTOOL_CONTROLLED_ROLE='service',
                               KULONTOOL_DATA_DIR=str(root / 'data'),
                               KULONTOOL_BUSINESS_ROOT=str(root / 'files'), LOCALAPPDATA=str(root / 'local'),
                               PYTHONPATH=str(Path(__file__).resolve().parents[1]))
            result = subprocess.run([sys.executable, str(Path(__file__).with_name('customer_scope_worker.py'))],
                                    env=environment, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

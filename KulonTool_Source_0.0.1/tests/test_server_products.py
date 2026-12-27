import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class ServerProductTests(unittest.TestCase):
    def test_isolated_product_protocol_and_legacy_consumers(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = Path(__file__).resolve().parents[1]
            env = dict(os.environ, KULONTOOL_CONTROLLED_ROLE='service',
                       KULONTOOL_DATA_DIR=str(root/'data'), KULONTOOL_BUSINESS_ROOT=str(root/'files'),
                       LOCALAPPDATA=str(root/'local'), PYTHONPATH=os.pathsep.join(filter(None, [str(source), os.environ.get('PYTHONPATH')])) )
            result = subprocess.run([sys.executable, str(Path(__file__).with_name('server_products_worker.py'))],
                                    env=env, capture_output=True, text=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

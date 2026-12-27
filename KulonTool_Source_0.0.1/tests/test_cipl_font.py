import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class CiplFontIntegrationTests(unittest.TestCase):
    def test_generated_documents_in_temporary_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = dict(os.environ, KULONTOOL_CONTROLLED_ROLE='service', KULONTOOL_DATA_DIR=str(root/'data'),
                       KULONTOOL_BUSINESS_ROOT=str(root/'files'), LOCALAPPDATA=str(root/'local'),
                       PYTHONPATH=str(Path(__file__).resolve().parents[1]))
            result = subprocess.run([sys.executable, str(Path(__file__).with_name('cipl_font_worker.py'))],
                                    env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class AuthorityWorkerTests(unittest.TestCase):
    def test_isolated_session_and_permissions(self):
        with TemporaryDirectory(prefix='procurement-test-') as directory:
            root = Path(directory)
            env = dict(os.environ, KULONTOOL_CONTROLLED_ROLE='service',
                       KULONTOOL_DATA_DIR=str(root / 'data'),
                       KULONTOOL_BUSINESS_ROOT=str(root / 'files'),
                       LOCALAPPDATA=str(root / 'local'))
            result = subprocess.run([sys.executable, '-m', 'modules.procurement.tests.authority_worker'],
                                    env=env, text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()

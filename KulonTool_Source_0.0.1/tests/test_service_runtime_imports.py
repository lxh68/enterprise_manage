"""A staged service must reject a release missing a lazily imported workflow module."""
import sys
import unittest
from unittest.mock import patch

from server_entry import verify_runtime_imports


class ServiceRuntimeImportsTests(unittest.TestCase):
    def test_private_analysis_dependencies_are_present_before_listening(self):
        verify_runtime_imports()
        with patch.dict(sys.modules, {'modules.private_development.campaign': None}):
            with self.assertRaises(ModuleNotFoundError):
                verify_runtime_imports()


if __name__ == '__main__':
    unittest.main()

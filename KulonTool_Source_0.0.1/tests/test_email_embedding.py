from pathlib import Path
import tempfile
import unittest

from tools.preview_email_embedded import probe_download_destination


class EmailEmbeddingPolicyTests(unittest.TestCase):
    def test_only_same_sample_generated_email_files_are_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'downloads'
            for url, name in [('https://example.invalid/a', 'x.eml'),
                              ('blob:http://127.0.0.1:2/x', 'x.png'),
                              ('blob:http://127.0.0.1:1/x', 'x.exe')]:
                self.assertFalse(probe_download_destination(url, name, 'http://127.0.0.1:1', root))
            self.assertFalse(root.exists())

    def test_output_stays_in_probe_directory_and_does_not_reuse_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'downloads'
            first = Path(probe_download_destination('blob:http://127.0.0.1:1/x', '../sample.eml', 'http://127.0.0.1:1', root))
            second = Path(probe_download_destination('blob:http://127.0.0.1:1/x', '../sample.eml', 'http://127.0.0.1:1', root))
            self.assertEqual(first.parent, root.resolve())
            self.assertEqual(second.parent, root.resolve())
            self.assertNotEqual(first.name, second.name)

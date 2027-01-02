import hashlib
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from stemulate import model_catalog


class ModelDownloads(unittest.TestCase):
    def test_verified_download_and_failed_transfers(self):
        data = b"checkpoint"
        prefix = hashlib.sha256(data).hexdigest()[:8]
        name = f"955717e8-{prefix}.th"
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(model_catalog, "checkpoint_dir", return_value=Path(folder)), \
                patch.object(model_catalog, "registry", return_value={"955717e8": "hybrid_transformer/" + name}), \
                patch.object(model_catalog, "urlopen") as fetch:
            def response(content):
                stream = BytesIO(content)
                stream.headers = {"Content-Length": str(len(content))}
                return stream

            fetch.return_value = response(b"incomplete")
            with self.assertRaisesRegex(ValueError, "checksum"):
                model_catalog.download("htdemucs", lambda *_: None, lambda: False)
            self.assertFalse(list(Path(folder).iterdir()))
            fetch.return_value = response(data)
            with self.assertRaises(InterruptedError):
                model_catalog.download("htdemucs", lambda *_: None, iter([False, True]).__next__)
            self.assertFalse(list(Path(folder).iterdir()))
            fetch.return_value = response(data)
            model_catalog.download("htdemucs", lambda *_: None, lambda: False)
            self.assertEqual((Path(folder) / name).read_bytes(), data)
            self.assertEqual(model_catalog.status("htdemucs"), "Installed")
            model_catalog.download("htdemucs", lambda *_: None, lambda: False)
            self.assertEqual(fetch.call_count, 3)

import tempfile
import unittest
from pathlib import Path

from storage.source_file_store import SourceFileStore


class SourceFileStoreTests(unittest.TestCase):
    def test_utf8_atomic_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = SourceFileStore().write(Path(directory) / "main.su", "函数 中文()\n")
            self.assertEqual(SourceFileStore().read(path), "函数 中文()\n")
            self.assertFalse(path.with_name(f".{path.name}.tmp").exists())

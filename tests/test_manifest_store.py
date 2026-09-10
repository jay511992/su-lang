import tempfile
import unittest
from pathlib import Path

from model.ast import Program
from storage.manifest_store import ManifestStore


class ManifestStoreTests(unittest.TestCase):
    def test_manifest_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ManifestStore()
            path = store.save(Program.create_default(), Path(directory) / "demo.suproj")
            program, is_manifest = store.load(path)
            self.assertTrue(is_manifest)
            self.assertEqual(program.name, "未命名项目")

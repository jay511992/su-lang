import tempfile
import unittest
from pathlib import Path

from state.document import ProjectDocument


class RecoveryTests(unittest.TestCase):
    def test_dirty_document_can_create_and_clear_autosave(self):
        document = ProjectDocument.create_default()
        with tempfile.TemporaryDirectory() as directory:
            path = document.save(Path(directory) / "demo.suproj")
            document.path = path
            document.commit("修改名称", lambda program: setattr(program, "name", "已修改"))
            recovery = document.autosave()
            self.assertIsNotNone(recovery)
            self.assertTrue(recovery.exists())
            document.clear_autosave()
            self.assertFalse(recovery.exists())

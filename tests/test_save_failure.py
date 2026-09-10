import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from state.document import ProjectDocument

class SaveFailureTests(unittest.TestCase):
    def test_source_write_failure_does_not_leave_project_marked_clean(self):
        document = ProjectDocument.create_default()
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(document, "_atomic_write", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    document.save(Path(directory) / "demo.suproj")
            self.assertFalse(document.dirty)
            self.assertFalse((Path(directory) / "demo.suproj").exists())

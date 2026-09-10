import tempfile
import unittest
from pathlib import Path
from services import ProjectService, RecoveryService

class ServiceTests(unittest.TestCase):
    def test_project_service_lifecycle(self):
        service = ProjectService()
        with tempfile.TemporaryDirectory() as directory:
            document = service.create()
            path = service.save(document, Path(directory) / "demo.suproj")
            opened = service.open(path)
            self.assertEqual(opened.program.name, document.program.name)
    def test_recovery_service_reports_missing_draft(self):
        from state.document import ProjectDocument
        self.assertFalse(RecoveryService().recover(ProjectDocument.create_default()))

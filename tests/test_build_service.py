import tempfile
import unittest
from services import BuildService
from model.ast import Program

class BuildServiceTests(unittest.TestCase):
    def test_dry_run_records_task_state_and_duration(self):
        with tempfile.TemporaryDirectory() as directory:
            service = BuildService()
            result = service.build(Program.create_default(), directory, dry_run=True)
            self.assertTrue(result.success)
            self.assertEqual(service.task.status, "succeeded")
            self.assertGreaterEqual(service.task.elapsed, 0)

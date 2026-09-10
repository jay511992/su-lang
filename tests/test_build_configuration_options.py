import unittest
from model.build_configuration import BuildConfiguration

class BuildConfigurationOptionsTests(unittest.TestCase):
    def test_runtime_options_round_trip(self):
        config = BuildConfiguration(process_timeout=120, autosave_interval=30)
        restored = BuildConfiguration.from_dict(config.to_dict())
        self.assertEqual(restored.process_timeout, 120)
        self.assertEqual(restored.autosave_interval, 30)
    def test_autosave_interval_is_bounded(self):
        with self.assertRaises(ValueError):
            BuildConfiguration(autosave_interval=5).validate()

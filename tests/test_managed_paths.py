from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from compiler import BuildManager
from model.build_configuration import BuildConfiguration
from state.document import ProjectDocument


class ManagedPathsTests(unittest.TestCase):
    def test_toolchain_automation_defaults_and_round_trip(self):
        self.assertTrue(BuildConfiguration().auto_toolchain)
        self.assertTrue(BuildConfiguration.from_dict({}).auto_toolchain)
        self.assertTrue(BuildConfiguration.from_dict({"name": "Release"}).auto_toolchain)
        for enabled in (True, False):
            configuration = BuildConfiguration(auto_toolchain=enabled)
            restored = BuildConfiguration.from_dict(configuration.to_dict())
            self.assertEqual(restored, configuration)

    def test_legacy_saved_tool_selections_preserve_manual_mode(self):
        for payload in ({"cmake_generator": "Visual Studio 17 2022"}, {"compiler": ""}, {"cmake_path": "cmake"}):
            with self.subTest(payload=payload):
                configuration = BuildConfiguration.from_dict(payload)
                self.assertFalse(configuration.auto_toolchain)
                opted_in = BuildConfiguration.from_dict({**payload, "auto_toolchain": True})
                self.assertTrue(opted_in.auto_toolchain)

    def test_toolchain_automation_accepts_only_booleans(self):
        for value in ("true", "false", 0, 1, None, [], {}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                BuildConfiguration.from_dict({"auto_toolchain": value})

    def test_new_projects_keep_build_generated_and_run_files_in_ide_directory(self):
        configuration = BuildConfiguration.from_dict({})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source, build = configuration.resolve_directories(root)
            self.assertEqual(source, root / ".eide/generated/cpp")
            self.assertEqual(build, root / ".eide/build/x64/Debug")
            self.assertEqual(configuration.resolve_debug_directory(root), root / ".eide/debug")
            self.assertEqual(configuration.resolve_working_directory(root), root / ".eide/debug")
            project, written = BuildManager().generate(ProjectDocument.create_default().program, root, configuration)
            self.assertTrue(project.files)
            self.assertTrue(written)
            self.assertTrue(all(path.is_relative_to(root / ".eide/generated/cpp") for path in written))

    def test_explicit_legacy_and_custom_directories_are_not_migrated(self):
        configuration = BuildConfiguration.from_dict({"build_dir": "build", "output_dir": "generated/cpp"})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            self.assertEqual(configuration.resolve_directories(root), (root / "generated/cpp", root / "build/x64/Debug"))
            configuration.working_directory = "assets"
            self.assertEqual(configuration.resolve_working_directory(root), root / "assets")
            explicit = root.parent / "external-working-directory"
            configuration.working_directory = str(explicit)
            self.assertEqual(configuration.resolve_working_directory(root), explicit)

    def test_custom_debug_directory_survives_round_trip(self):
        configuration = BuildConfiguration(debug_dir="runtime")
        restored = BuildConfiguration.from_dict(configuration.to_dict())
        self.assertEqual(restored.debug_dir, "runtime")
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(restored.resolve_working_directory(directory), Path(directory).resolve() / "runtime")

    def test_only_reserved_root_can_use_hidden_directory(self):
        invalid_paths = (".eide", ".EIDE", ".git/output", ".venv/output", "out/.eide/build", ".eide/.cache", ".eide/../escape")
        for field in ("build_dir", "output_dir", "debug_dir"):
            for value in invalid_paths:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    BuildConfiguration(**{field: value}).validate()
        BuildConfiguration(build_dir=".EIDE/build", output_dir=".EIDE/generated/cpp", debug_dir=".EIDE/debug").validate()

    def test_managed_directories_cannot_overlap(self):
        for configuration in (
            BuildConfiguration(debug_dir=".eide/generated/cpp"),
            BuildConfiguration(debug_dir=".eide/generated"),
            BuildConfiguration(debug_dir=".eide/build"),
            BuildConfiguration(debug_dir=".eide/build/logs"),
        ):
            with self.subTest(configuration=configuration), self.assertRaises(ValueError):
                configuration.validate()

    def test_managed_directory_symlink_cannot_escape_project(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as outside:
            root = Path(directory).resolve()
            try:
                (root / ".eide").symlink_to(outside, target_is_directory=True)
            except OSError as error:
                self.skipTest(f"directory symlinks unavailable: {error}")
            configuration = BuildConfiguration()
            with self.assertRaises(ValueError):
                configuration.resolve_directories(root)
            with self.assertRaises(ValueError):
                configuration.resolve_debug_directory(root)
            with self.assertRaises(ValueError):
                configuration.resolve_working_directory(root)

    def test_debug_symlink_cannot_point_into_generated_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source = root / ".eide/generated/cpp"
            source.mkdir(parents=True)
            try:
                (root / ".eide/debug").symlink_to(source, target_is_directory=True)
            except OSError as error:
                self.skipTest(f"directory symlinks unavailable: {error}")
            with self.assertRaises(ValueError):
                BuildConfiguration().resolve_working_directory(root)


if __name__ == "__main__":
    unittest.main()

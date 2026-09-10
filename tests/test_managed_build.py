from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from compiler import BuildConfiguration, BuildManager
from state.document import ProjectDocument


class ManagedBuildTests(unittest.TestCase):
    def setUp(self):
        self.manager = BuildManager()
        self.program = ProjectDocument.create_default().program

    def test_runtime_output_is_stable_for_each_generator_and_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            for generator in BuildConfiguration.CMAKE_GENERATORS:
                for name in ("Debug", "Release", "RelWithDebInfo"):
                    with self.subTest(generator=generator, configuration=name):
                        config = BuildConfiguration(
                            auto_toolchain=False, name=name, cmake_generator=generator,
                            platform="x64" if generator.startswith("Visual Studio") else "native")
                        plan = self.manager.plan(directory, config)
                        expected = (plan.build_dir / "bin").as_posix()
                        self.assertIn(f"-DCMAKE_RUNTIME_OUTPUT_DIRECTORY={expected}", plan.commands[0])
                        self.assertIn(f"-DCMAKE_RUNTIME_OUTPUT_DIRECTORY_{name.upper()}={expected}", plan.commands[0])
                        self.assertEqual(self.manager.executable_path(self.program, directory, config).parent,
                                         plan.build_dir / "bin")
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_automatic_launch_finds_only_this_projects_exact_target(self):
        with tempfile.TemporaryDirectory() as directory:
            expected = self.manager.executable_path(self.program, directory)
            expected.parent.mkdir(parents=True)
            (expected.parent / "unrelated.exe").write_bytes(b"other program")
            self.assertEqual(self.manager.launch_executable(self.program, directory), "")
            expected.write_bytes(b"current project")
            self.assertEqual(self.manager.launch_executable(self.program, directory), str(expected.resolve()))
            other_program = ProjectDocument.create_default().program
            self.assertEqual(self.manager.launch_executable(other_program, directory), "")

    def test_legacy_single_and_multi_configuration_output_is_supported(self):
        with tempfile.TemporaryDirectory() as directory:
            config = BuildConfiguration(auto_toolchain=False, build_dir="build", output_dir="generated/cpp")
            expected = self.manager.executable_path(self.program, directory, config)
            build_dir = config.resolve_directories(directory)[1]
            for candidate in (build_dir / config.name / expected.name, build_dir / expected.name):
                with self.subTest(path=candidate):
                    candidate.parent.mkdir(parents=True, exist_ok=True)
                    candidate.write_bytes(b"legacy project")
                    self.assertEqual(self.manager.launch_executable(self.program, directory, config),
                                     str(candidate.resolve()))
                    candidate.unlink()

    def test_other_configuration_is_not_used_as_automatic_launch_target(self):
        with tempfile.TemporaryDirectory() as directory:
            debug = BuildConfiguration()
            release = replace(debug, name="Release")
            expected = self.manager.executable_path(self.program, directory, release)
            expected.parent.mkdir(parents=True)
            expected.write_bytes(b"release project")
            self.assertEqual(self.manager.launch_executable(self.program, directory, debug), "")
            self.assertEqual(self.manager.launch_executable(self.program, directory, release), str(expected.resolve()))

    def test_explicit_launch_target_takes_precedence_and_invalid_path_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            expected = self.manager.executable_path(self.program, root)
            expected.parent.mkdir(parents=True)
            expected.write_bytes(b"automatic project")
            custom = root / "custom" / "program.exe"
            custom.parent.mkdir()
            custom.write_bytes(b"configured program")
            config = BuildConfiguration(executable="custom/program.exe")
            self.assertEqual(self.manager.launch_executable(self.program, root, config), str(custom))
            missing = replace(config, executable="custom/missing.exe")
            self.assertEqual(self.manager.launch_executable(self.program, root, missing), "")
            self.assertEqual(missing.executable, "custom/missing.exe")

    def test_library_targets_have_no_automatic_executable(self):
        with tempfile.TemporaryDirectory() as directory:
            for kind in ("static", "shared", "module"):
                with self.subTest(kind=kind):
                    self.program.metadata["target_kind"] = kind
                    self.assertIsNone(self.manager.executable_path(self.program, directory))
                    self.assertEqual(self.manager.launch_executable(self.program, directory), "")


if __name__ == "__main__":
    unittest.main()

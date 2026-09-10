from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from compiler import BuildConfiguration, BuildManager
from compiler.environment import environment_report, process_environment, resolve_executable, detect_toolchain
from model.validator import ModelValidator
from state.document import ProjectDocument


class BuildEnvironmentTests(unittest.TestCase):
    def test_defaults_and_round_trip_are_typed_and_independent(self):
        self.assertEqual(BuildConfiguration.from_dict({}), BuildConfiguration())
        configuration = BuildConfiguration(environment={"EIDE_TEST": "value"}, arguments=["hello world", ""])
        payload = configuration.to_dict()
        restored = BuildConfiguration.from_dict(payload)
        payload["environment"]["EIDE_TEST"] = "changed"
        payload["arguments"].append("changed")
        self.assertEqual(restored, configuration)
        self.assertEqual(restored.name, "Debug")
        self.assertEqual(restored.platform, "x64")

    def test_invalid_configuration_is_not_silently_replaced(self):
        invalid = [[], "Debug", 42, {"name": ""}, {"platform": "x86"}, {"dry_run": "false"},
                   {"environment": []}, {"environment": {"PATH": "one", "Path": "two"}},
                   {"environment": {"BAD=NAME": "value"}}, {"environment": {"NAME": "one\ntwo"}},
                   {"arguments": "--arg"}, {"cmake_path": ""}, {"compiler": "clang++"},
                   {"cmake_generator": "Ninja", "platform": "ARM64"}]
        for payload in invalid:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                BuildConfiguration.from_dict(payload)

    def test_paths_reject_escape_overlap_hidden_and_device_names(self):
        with tempfile.TemporaryDirectory() as directory:
            for path in ("", ".", "../escape", "C:/outside", "/outside", ".git", ".venv/work",
                         "NUL", "out/CON.txt", "build.", "build ", "out:name", "out*dir"):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    BuildConfiguration(output_dir=path).resolve_directories(directory)
            for build, output in (("same", "same"), ("out/build", "out"), ("out", "out/src")):
                with self.subTest(build=build, output=output), self.assertRaises(ValueError):
                    BuildConfiguration(build_dir=build, output_dir=output).resolve_directories(directory)
            output, build = BuildConfiguration().resolve_directories(directory)
            self.assertTrue(output.is_relative_to(Path(directory).resolve()))
            self.assertEqual(build.relative_to(Path(directory).resolve()).as_posix(), ".eide/build/x64/Debug")

    def test_project_settings_persist_undo_and_survive_source_replacement(self):
        document = ProjectDocument.create_default()
        before_source = document.read_source()
        configuration = BuildConfiguration(name="Release", platform="ARM64", environment={"BUILD_MODE": "release"})
        self.assertFalse(document.set_build_configuration(BuildConfiguration()))
        self.assertFalse(document.dirty)
        document.set_build_configuration(configuration)
        self.assertEqual(document.read_source(), before_source)
        self.assertTrue(document.undo())
        self.assertEqual(document.get_build_configuration(), BuildConfiguration())
        self.assertTrue(document.redo())
        document.write_source(before_source)
        self.assertEqual(document.get_build_configuration(), configuration)
        with tempfile.TemporaryDirectory() as directory:
            path = document.save(Path(directory) / "环境测试.eproj")
            restored = ProjectDocument.load(path)
            self.assertEqual(restored.get_build_configuration(), configuration)
            self.assertNotIn("BUILD_MODE", restored.read_source())

    def test_invalid_project_configuration_does_not_change_document(self):
        document = ProjectDocument.create_default()
        before = document.snapshot().to_dict()
        with self.assertRaises(ValueError):
            document.set_build_configuration(BuildConfiguration(output_dir="../outside"))
        self.assertEqual(document.snapshot().to_dict(), before)
        document.program.metadata["build_configuration"] = {"platform": "invalid"}
        self.assertIn("invalid_build_configuration", {issue.code for issue in ModelValidator().validate(document.program)})

    def test_build_plan_applies_generator_platform_config_and_compiler(self):
        manager = BuildManager()
        with tempfile.TemporaryDirectory() as directory:
            configuration = BuildConfiguration(auto_toolchain=False, name="Release", platform="ARM64", output_dir="output/cpp")
            plan = manager.plan(directory, configuration)
            self.assertEqual(plan.commands[0][-4:], ["-G", "Visual Studio 17 2022", "-A", "ARM64"])
            self.assertEqual(plan.commands[-1][-2:], ["--config", "Release"])
            self.assertEqual(plan.build_dir, Path(directory).resolve() / ".eide/build/ARM64/Release")
            configuration = replace(configuration, cmake_generator="Ninja", platform="native", compiler="clang++")
            plan = manager.plan(directory, configuration, "rebuild")
            self.assertIn("-DCMAKE_BUILD_TYPE=Release", plan.commands[0])
            self.assertTrue(any(argument.startswith("-DCMAKE_CXX_COMPILER=") for argument in plan.commands[0]))
            self.assertEqual(plan.commands[-1][-1], "--clean-first")
            self.assertNotIn("-A", plan.commands[0])

    def test_dry_run_does_not_execute_tools_and_clean_does_not_generate(self):
        manager = BuildManager()
        document = ProjectDocument.create_default()
        with tempfile.TemporaryDirectory() as directory, patch("compiler.build_manager.subprocess.run") as run:
            result = manager.build(document.program, directory, dry_run=True)
            self.assertTrue(result.success)
            self.assertEqual(len(result.commands), 2)
            self.assertTrue(result.generated)
            run.assert_not_called()
            with patch.object(manager, "generate") as generate:
                result = manager.build(document.program, directory, dry_run=True, operation="clean")
                self.assertEqual(result.command[-2:], ["--target", "clean"])
                self.assertEqual(result.generated, [])
                generate.assert_not_called()

    def test_build_failure_aborts_queue_and_reports_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            configuration = BuildConfiguration(environment={"EIDE_TEST_VALUE": "123"})
            failed = subprocess.CompletedProcess([], 2, "configure failed", "missing compiler")
            with patch("compiler.build_manager.resolve_executable", return_value="cmake.exe"), \
                 patch("compiler.build_manager.subprocess.run", return_value=failed) as run:
                result = BuildManager().build(ProjectDocument.create_default().program, directory, configuration, dry_run=False)
            self.assertFalse(result.success)
            self.assertIn("missing compiler", result.output)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.kwargs["env"]["EIDE_TEST_VALUE"], "123")

    def test_environment_overlay_and_detection_do_not_change_system(self):
        before = dict(os.environ)
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory) / "tool.exe"
            fake.write_bytes(b"not executed")
            configuration = BuildConfiguration(auto_toolchain=False, cmake_path=str(fake), environment={"EIDE_TEST_VALUE": "abc"})
            environment = process_environment(configuration.environment)
            self.assertEqual(environment["EIDE_TEST_VALUE"], "abc")
            self.assertEqual(resolve_executable(str(fake), directory, environment), str(fake.resolve()))
            self.assertEqual(resolve_executable("subdir/missing.exe", directory, environment), "")
            with patch("subprocess.run") as run:
                report = "\n".join(environment_report(configuration, directory))
                self.assertIn(str(fake.resolve()), report)
                run.assert_not_called()
        self.assertEqual(dict(os.environ), before)

    def test_detect_toolchain_uses_path_candidates(self):
        configuration = BuildConfiguration(cmake_path="missing-cmake", compiler="", debugger="")
        with patch("compiler.environment.resolve_executable", side_effect=lambda command, root, env:
                   {"cmake": "C:/bin/cmake.exe", "g++": "C:/bin/g++.exe", "gdb": "C:/bin/gdb.exe"}.get(command, "")):
            detected = detect_toolchain(".", configuration)
        self.assertEqual(detected["cmake_path"], "C:/bin/cmake.exe")
        self.assertEqual(detected["compiler"], "C:/bin/g++.exe")
        self.assertEqual(detected["debugger"], "C:/bin/gdb.exe")


if __name__ == "__main__":
    unittest.main()

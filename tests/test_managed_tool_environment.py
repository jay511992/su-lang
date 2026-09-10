from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from compiler import environment as tool_environment_module
from compiler.environment import (
    bundled_tool_paths,
    detect_toolchain,
    ide_tools_root,
    inspect_bundled_toolchain,
    resolve_toolchain_configuration,
    tool_environment,
)
from model.build_configuration import BuildConfiguration


class ManagedToolEnvironmentTests(unittest.TestCase):
    @staticmethod
    def make_bundle(root: Path) -> dict[str, Path]:
        files = {
            "cmake_path": root / "cmake/bin/cmake.exe",
            "compiler": root / "mingw64/bin/g++.exe",
            "debugger": root / "mingw64/bin/gdb.exe",
            "ninja_path": root / "ninja/ninja.exe",
        }
        for path in files.values():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"fixture: do not execute")
            path.chmod(0o755)
        (root / "mingw64/bin/libstdc++-6.dll").write_bytes(b"fixture runtime")
        return files

    def test_source_tools_root_is_independent_of_current_directory(self):
        expected = Path(tool_environment_module.__file__).resolve().parents[1] / "tools"
        previous = Path.cwd()
        with tempfile.TemporaryDirectory() as directory, patch.object(sys, "frozen", False, create=True):
            try:
                os.chdir(directory)
                self.assertEqual(ide_tools_root(), expected)
            finally:
                os.chdir(previous)

    def test_shared_toolchain_inspection_uses_one_canonical_layout(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "tools"
            status = inspect_bundled_toolchain(root)
            self.assertFalse(status["exists"])
            self.assertFalse(status["ready"])
            self.assertEqual(set(status["missing"]), set(bundled_tool_paths(root)))
            self.make_bundle(root)
            status = inspect_bundled_toolchain(root)
            self.assertTrue(status["exists"])
            self.assertTrue(status["ready"])
            self.assertEqual(status["missing"], ())

    def test_frozen_application_uses_tools_beside_executable(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "application" / "SuLang.exe"
            with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(executable)):
                self.assertEqual(ide_tools_root(), executable.resolve().parent / "tools")

    @unittest.skipUnless(os.name == "nt", "portable GCC bundle currently targets Windows")
    def test_complete_bundle_selects_matched_ninja_gcc_and_gdb(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            tools = root / "tools"
            files = self.make_bundle(tools)
            configuration = BuildConfiguration()
            with patch("compiler.environment.ide_tools_root", return_value=tools), patch.dict(os.environ, {"PATH": ""}, clear=True):
                resolved = resolve_toolchain_configuration(configuration, root / "project")
            self.assertEqual(resolved.cmake_generator, "Ninja")
            self.assertEqual(resolved.platform, "native")
            for name in ("cmake_path", "compiler", "debugger"):
                self.assertEqual(getattr(resolved, name), str(files[name]))
            resolved.validate()

    def test_manual_configuration_is_preserved_even_when_bundle_exists(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            self.make_bundle(root / "tools")
            configuration = BuildConfiguration(auto_toolchain=False, cmake_path="custom/cmake.exe")
            with patch("compiler.environment.ide_tools_root", return_value=root / "tools"), \
                 patch("compiler.environment.detect_toolchain") as detect:
                resolved = resolve_toolchain_configuration(configuration, root / "project")
            self.assertEqual(resolved, configuration)
            self.assertIsNot(resolved, configuration)
            detect.assert_not_called()

    def test_resolution_keeps_input_collections_and_process_environment_independent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            self.make_bundle(root / "tools")
            configuration = BuildConfiguration(environment={"EIDE_TEST": "original"}, arguments=["one"])
            original = configuration.to_dict()
            environment = {"PATH": "", "EIDE_PROCESS": "unchanged"}
            with patch("compiler.environment.ide_tools_root", return_value=root / "tools"), patch.dict(os.environ, environment, clear=True):
                resolved = resolve_toolchain_configuration(configuration, root / "project")
                resolved.environment["EIDE_TEST"] = "changed"
                resolved.arguments.append("two")
                self.assertEqual(dict(os.environ), environment)
            self.assertEqual(configuration.to_dict(), original)

    def test_tool_environment_is_idempotent_and_includes_runtime_dll_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            tools = root / "tools"
            self.make_bundle(tools)
            project = root / "project"
            project_bin = project / ".eide/tools/bin"
            project_bin.mkdir(parents=True)
            original = {"Path": str(root / "custom-bin"), "EIDE_TEST": "kept"}
            before = dict(original)
            process_before = dict(os.environ)
            with patch("compiler.environment.ide_tools_root", return_value=tools):
                first = tool_environment(project, original)
                second = tool_environment(project, first)
            self.assertEqual(first, second)
            self.assertEqual(original, before)
            self.assertEqual(dict(os.environ), process_before)
            entries = first["Path"].split(os.pathsep)
            self.assertIn(str(tools / "mingw64/bin"), entries)
            self.assertIn(str(tools / "cmake/bin"), entries)
            self.assertIn(str(tools / "ninja"), entries)
            self.assertIn(str(project_bin), entries)
            self.assertEqual(entries[-1], original["Path"])
            self.assertEqual(len(entries), len(set(entries)))

    def test_detection_does_not_offer_regular_lldb_as_mi_debugger(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            tools = root / "tools"
            compiler_bin = tools / "llvm/bin"
            compiler_bin.mkdir(parents=True)
            for name in ("lldb", "lldb.exe"):
                path = compiler_bin / name
                path.write_bytes(b"fixture: not an MI debugger")
                path.chmod(0o755)
            with patch("compiler.environment.ide_tools_root", return_value=tools), patch.dict(os.environ, {"PATH": ""}, clear=True):
                detected = detect_toolchain(root / "project", BuildConfiguration())
            self.assertEqual(detected["debugger"], "")


if __name__ == "__main__":
    unittest.main()

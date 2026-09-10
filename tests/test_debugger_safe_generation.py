from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from compiler import CppGenerator
from compiler.environment import ide_tools_root, process_environment, tool_environment
from debug.source_map import SourceMap
from debug.session import DebugState, MiDebuggerSession
from model.ast import SourcePosition
from state.document import ProjectDocument
from state.structure_editor import SubroutineEditor


class DebuggerSafeGenerationTests(unittest.TestCase):
    def test_chinese_source_names_generate_ascii_paths_with_source_mapping(self):
        program = ProjectDocument.create_default().program
        code_file = program.code_files[0]
        original = "源码/嵌套目录/程序集1.su"
        code_file.relative_path = original
        routine = next(program.all_subroutines())
        routine.statements[0].source_position = SourcePosition(12, 1)
        project = CppGenerator().generate(program)
        generated = next(item for item in project.files if item.source_id == code_file.id)
        self.assertTrue(generated.relative_path.isascii())
        self.assertEqual(Path(generated.relative_path).name, f"file_{code_file.id}.cpp")
        self.assertEqual(generated.source_path, original)
        self.assertEqual(code_file.relative_path, original)
        self.assertIn(generated.relative_path, project.cmake)
        source_map = SourceMap.from_generated(project.files)
        matches = source_map.generated_for_source(code_file.id, 12)
        self.assertTrue(matches)
        self.assertTrue(all(entry.generated_file == generated.relative_path for entry in matches))

    def test_existing_ascii_source_paths_remain_stable(self):
        program = ProjectDocument.create_default().program
        program.code_files[0].relative_path = "src/native_lib/main-file.su"
        generated = CppGenerator().generate(program).files[0]
        self.assertEqual(generated.relative_path, "src/native_lib/main-file.cpp")

    def test_table_edited_statement_has_executable_source_mapping(self):
        document = ProjectDocument.create_default()
        routine = next(document.program.all_subroutines())
        commands = SubroutineEditor(document, routine.id)
        variable_id = commands.insert_row("variables")
        commands.update_field("variables", variable_id, "name", "value")
        commands.replace_body("value = 1\nvalue = 2")
        statement = document.get_subroutine(routine.id).statements[1]
        self.assertIsNone(statement.source_position)
        file_id = document.program.code_files[0].id
        source_line = document.get_statement_line_ranges(file_id)[statement.id][0]
        project = CppGenerator().generate(document.program)
        source_map = SourceMap.from_generated(project.files, {statement.id: (file_id, source_line)})
        entry, = source_map.generated_for_source(file_id, source_line)
        generated = next(item for item in project.files if item.relative_path == entry.generated_file)
        self.assertIn("= 2;", generated.content.splitlines()[entry.generated_line - 1])
        self.assertEqual(source_map.by_generated(entry.generated_file, entry.generated_line).node_id, statement.id)

    @unittest.skipUnless(os.name == "nt", "portable native debugger regression runs on Windows")
    def test_gdb_stops_on_statement_edited_in_table(self):
        tools = ide_tools_root()
        compiler = tools / "mingw64/bin/g++.exe"
        debugger = tools / "mingw64/bin/gdb.exe"
        if not compiler.is_file() or not debugger.is_file():
            self.skipTest("IDE portable compiler/debugger bundle is not installed")
        document = ProjectDocument.create_default()
        routine = next(document.program.all_subroutines())
        commands = SubroutineEditor(document, routine.id)
        variable_id = commands.insert_row("variables")
        commands.update_field("variables", variable_id, "name", "value")
        commands.replace_body("value = 1\nvalue = 2")
        statement = document.get_subroutine(routine.id).statements[1]
        file_id = document.program.code_files[0].id
        source_line = document.get_statement_line_ranges(file_id)[statement.id][0]
        with tempfile.TemporaryDirectory(prefix="sulang-table-breakpoint-") as directory:
            root = Path(directory).resolve()
            output = root / "generated"
            project = CppGenerator().generate(document.program, root, output)
            project.write_to(output)
            source_map = SourceMap.from_generated(project.files, {statement.id: (file_id, source_line)})
            entry, = source_map.generated_for_source(file_id, source_line)
            source = output / entry.generated_file
            executable = root / "program.exe"
            environment = tool_environment(root, process_environment({}))
            built = subprocess.run([str(compiler), "-std=c++20", "-g", "-O0", str(source), "-o", str(executable)],
                cwd=root, env=environment, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            session = MiDebuggerSession(str(debugger))
            try:
                session.start(executable, [], root, environment, [(str(source), entry.generated_line)])
                deadline = time.monotonic() + 8
                events = []
                while time.monotonic() < deadline and session.state != DebugState.STOPPED:
                    events.extend(session.poll_events())
                    time.sleep(0.02)
                stopped, = [event for event in events if event.kind == "stopped"]
                self.assertEqual(stopped.payload.get("reason"), "breakpoint-hit")
                actual_line = int(stopped.payload["line"])
                self.assertEqual(actual_line, entry.generated_line)
                self.assertEqual(source_map.by_generated(entry.generated_file, actual_line).node_id, statement.id)
            finally:
                session.close()

    @unittest.skipUnless(os.name == "nt", "portable native debugger regression runs on Windows")
    def test_bundled_gdb_can_break_in_generated_chinese_project(self):
        tools = ide_tools_root()
        compiler = tools / "mingw64/bin/g++.exe"
        debugger = tools / "mingw64/bin/gdb.exe"
        if not compiler.is_file() or not debugger.is_file():
            self.skipTest("IDE portable compiler/debugger bundle is not installed")
        program = ProjectDocument.create_default().program
        program.code_files[0].relative_path = "源码/程序集1.su"
        with tempfile.TemporaryDirectory(prefix="sulang-gdb-regression-") as directory:
            root = Path(directory).resolve()
            output = root / "generated"
            project = CppGenerator().generate(program, root, output)
            project.write_to(output)
            source = next(output / item.relative_path for item in project.files if item.source_id)
            executable = root / "program.exe"
            environment = tool_environment(root, process_environment({}))
            built = subprocess.run([str(compiler), "-std=c++20", "-g", str(source), "-o", str(executable)],
                cwd=root, env=environment, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            debugged = subprocess.run([str(debugger), "--batch", "-nx", "-ex", "break main", "-ex", "run",
                "-ex", "continue", str(executable)], cwd=root, env=environment, capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=30)
            self.assertEqual(debugged.returncode, 0, debugged.stdout + debugged.stderr)
            self.assertIn("hit Breakpoint", debugged.stdout)
            self.assertIn("exited normally", debugged.stdout)


if __name__ == "__main__":
    unittest.main()

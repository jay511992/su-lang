from __future__ import annotations

import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from debug.breakpoints import Breakpoint, BreakpointManager
from model.ast import Assembly, CppEmbed, DataType, Parameter, Program, Statement, Subroutine, Variable
from state.document import ProjectDocument
from state.structure_editor import SubroutineEditor


class BreakpointDocumentTests(unittest.TestCase):
    def setUp(self):
        self.first = Statement(text="value = 1;")
        self.second = Statement(text="value = 2;")
        self.routine = Subroutine(name="main", statements=[self.first, self.second])
        self.document = ProjectDocument(Program(name="Breakpoints", assemblies=[
            Assembly(name="Main", subroutines=[self.routine])
        ]))
        self.file_id = self.document.program.code_files[0].id

    def line(self, statement):
        return self.document.get_statement_line_ranges(self.file_id)[statement.id][0]

    def set_breakpoint(self, statement):
        breakpoint = Breakpoint(self.file_id, self.line(statement), statement.id)
        self.document.set_debug_breakpoints([breakpoint.to_dict()])
        return breakpoint

    def test_bound_breakpoint_moves_with_table_body_and_shared_undo(self):
        breakpoint = self.set_breakpoint(self.second)
        before_line = breakpoint.line
        commands = SubroutineEditor(self.document, self.routine.id)
        commands.replace_body("value = 0;\nvalue = 1;\nvalue = 2;")
        stored = self.document.get_debug_breakpoints()[0]
        self.assertEqual(stored["statement_id"], self.second.id)
        self.assertEqual(stored["line"], before_line + 1)
        self.assertTrue(self.document.undo())
        self.assertEqual(self.document.get_debug_breakpoints()[0]["line"], before_line)
        self.assertTrue(self.document.redo())
        self.assertEqual(self.document.get_debug_breakpoints()[0]["line"], before_line + 1)

    def test_source_write_preserves_breakpoint_identity_and_relocates(self):
        self.set_breakpoint(self.second)
        before_line = self.line(self.second)
        source = self.document.read_source().replace("value = 1;", "value = 0;\nvalue = 1;")
        self.document.write_source(source)
        stored = self.document.get_debug_breakpoints()[0]
        self.assertEqual(stored["statement_id"], self.second.id)
        self.assertEqual(stored["line"], before_line + 1)

    def test_deleted_statement_breakpoint_restores_with_undo(self):
        self.set_breakpoint(self.second)
        commands = SubroutineEditor(self.document, self.routine.id)
        commands.delete_rows("statements", [self.second.id])
        self.assertNotIn(self.second.id, self.document.get_statement_line_ranges(self.file_id))
        self.assertEqual(self.document.get_debug_breakpoints(), [])
        self.assertTrue(self.document.undo())
        self.assertEqual(self.document.get_debug_breakpoints()[0]["statement_id"], self.second.id)
        self.assertEqual(self.document.get_debug_breakpoints()[0]["line"], self.line(self.second))

    def test_bound_breakpoint_round_trips_through_project_manifest(self):
        self.routine.parameters.append(Parameter(name="input", type=DataType("整数型")))
        breakpoint = self.set_breakpoint(self.second)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "Breakpoints.eproj"
            self.document.save(path)
            self.assertEqual(self.document.get_debug_breakpoints()[0]["line"], self.line(self.second))
            loaded = ProjectDocument.load(path)
        stored = loaded.get_debug_breakpoints()[0]
        self.assertEqual(stored["id"], breakpoint.id)
        self.assertEqual(stored["statement_id"], self.second.id)
        self.assertEqual(stored["line"], loaded.get_statement_line_ranges(self.file_id)[self.second.id][0])

    def test_source_ranges_include_declarations_duplicates_and_cpp_embeds(self):
        embed = CppEmbed(content="value += 1;\nvalue += 2;")
        embedded = Statement(kind="cpp_embed", text="#嵌入C开始 NativeCode",
                             metadata={"cpp_embed": embed.to_dict()})
        repeated = Statement(text="value = 1;")
        self.document.program.assemblies[0].global_variables.append(Variable(name="global_value"))
        self.routine.parameters.append(Parameter(name="input", type=DataType("整数型")))
        self.routine.variables.append(Variable(name="value", type=DataType("整数型")))
        self.routine.statements.extend([Statement(text=""), repeated, embedded])
        self.document.program.assemblies[0].subroutines.append(Subroutine(name="other", statements=[Statement(text="value = 1;")]))
        for source_format in ("", "cpp"):
            with self.subTest(source_format=source_format):
                self.document.program.metadata["source_format"] = source_format
                source = self.document.read_code_file_source(self.file_id).splitlines()
                ranges = self.document.get_statement_line_ranges(self.file_id)
                self.assertGreater(ranges[repeated.id][0], ranges[self.first.id][0])
                self.assertEqual(ranges[embedded.id][1] - ranges[embedded.id][0] + 1, 4)
                for routine in self.document.program.assemblies[0].subroutines:
                    for statement in routine.statements:
                        start, end = ranges[statement.id]
                        expected = self.document.serializer.statement_source(statement).split("\n")
                        self.assertEqual([line.strip() for line in source[start - 1:end]],
                                         [line.strip() for line in expected])

    def test_manager_toggle_follows_statement_identity_after_line_change(self):
        manager = BreakpointManager([Breakpoint(self.file_id, 7, self.first.id)])
        self.assertIsNone(manager.toggle(self.file_id, 12, self.first.id))
        self.assertEqual(manager.all(), [])

    def test_invalid_persisted_breakpoints_are_ignored(self):
        entries = [Breakpoint(self.file_id, 7).to_dict(),
                   {"file_id": self.file_id, "line": "bad"},
                   {"file_id": self.file_id, "line": True},
                   {"file_id": self.file_id, "line": 2, "enabled": "false"},
                   {"file_id": [], "line": 5}]
        self.document.set_debug_breakpoints(entries)
        self.assertEqual(len(self.document.get_debug_breakpoints()), 1)

    def test_legacy_line_breakpoint_binds_before_body_insert_and_undo(self):
        old_line = self.line(self.second)
        self.document.program.metadata["debug_breakpoints"] = [{"file_id": self.file_id, "line": old_line}]
        SubroutineEditor(self.document, self.routine.id).replace_body("value = 0;\nvalue = 1;\nvalue = 2;")
        stored = self.document.get_debug_breakpoints()[0]
        self.assertEqual(stored["statement_id"], self.second.id)
        self.assertEqual(stored["line"], old_line + 1)
        self.assertEqual(len(self.document.history.past), 1)
        self.assertTrue(self.document.undo())
        self.assertEqual(self.document.get_debug_breakpoints()[0]["statement_id"], self.second.id)
        self.assertEqual(self.document.get_debug_breakpoints()[0]["line"], old_line)

    def test_legacy_line_breakpoint_binds_before_source_replacement(self):
        old_line = self.line(self.second)
        self.document.program.metadata["debug_breakpoints"] = [{"file_id": self.file_id, "line": old_line}]
        source = self.document.read_source().replace("value = 1;", "value = 0;\nvalue = 1;")
        self.document.write_source(source)
        stored = self.document.get_debug_breakpoints()[0]
        self.assertEqual(stored["statement_id"], self.second.id)
        self.assertEqual(stored["line"], old_line + 1)

    def test_legacy_breakpoint_binds_on_load_without_dirty_or_history(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "Breakpoints.eproj"
            self.document.save(path)
            self.document.program.metadata["debug_breakpoints"] = [{"file_id": self.file_id, "line": self.line(self.second)}]
            self.document.store.save_manifest(self.document.program, path)
            loaded = ProjectDocument.load(path)
        self.assertEqual(loaded.get_debug_breakpoints()[0]["statement_id"], self.second.id)
        self.assertFalse(loaded.dirty)
        self.assertFalse(loaded.history.can_undo)

    def test_legacy_line_breakpoint_follows_save_format_conversion(self):
        self.routine.parameters.append(Parameter(name="input", type=DataType("整数型")))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.document.save(root / "Breakpoints.eproj")
            old_line = self.line(self.second)
            self.document.program.metadata["debug_breakpoints"] = [{"file_id": self.file_id, "line": old_line}]
            self.document.save(root / "Breakpoints.suproj")
            stored = self.document.get_debug_breakpoints()[0]
            self.assertEqual(stored["statement_id"], self.second.id)
            self.assertEqual(stored["line"], old_line - 1)
            loaded = ProjectDocument.load(root / "Breakpoints.suproj")
            self.assertEqual(loaded.get_debug_breakpoints()[0]["line"], old_line - 1)
            self.document.program.metadata["debug_breakpoints"][0].pop("statement_id")
            self.document.save(root / "Breakpoints.eproj")
            self.assertEqual(self.document.get_debug_breakpoints()[0]["line"], old_line)

    def test_no_breakpoints_commit_does_not_compute_source_ranges(self):
        with patch.object(self.document.serializer, "statement_line_ranges") as ranges:
            self.document.commit("rename", lambda program: setattr(program, "name", "Renamed"))
        ranges.assert_not_called()


if __name__ == "__main__":
    unittest.main()

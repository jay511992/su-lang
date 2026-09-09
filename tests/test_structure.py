from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from model.ast import Assembly, DataType, Parameter, Program, SourcePosition, Statement, Subroutine, TypeDefinition, Variable
from model.data_types import type_choices
from state.document import ProjectDocument
from state.structure_editor import AssemblyEditor, SubroutineEditor


class StructuredCommandTests(unittest.TestCase):
    def setUp(self):
        self.routine = Subroutine(
            name="计算", parameters=[Parameter(name="数量", type=DataType("整数型"))],
            variables=[Variable(name="总价", type=DataType("小数型"))],
            statements=[Statement(text="返回（数量）", kind="return", metadata={"origin": "fixture"},
                                  source_position=SourcePosition(7, 1))],
        )
        self.assembly = Assembly(name="主程序集", subroutines=[self.routine],
                                 type_definitions=[TypeDefinition(name="人员信息")])
        self.document = ProjectDocument(Program(name="表格测试", assemblies=[self.assembly]))
        self.commands = SubroutineEditor(self.document, self.routine.id)

    def test_snapshot_is_detached_and_fields_keep_ids(self):
        snapshot = self.commands.snapshot()
        snapshot.parameters[0].name = "不能泄漏"
        self.assertEqual(self.commands.snapshot().parameters[0].name, "数量")
        parameter_id = self.routine.parameters[0].id
        self.assertTrue(self.commands.update_field("parameters", parameter_id, "name", "件数"))
        self.assertTrue(self.commands.update_field("parameters", parameter_id, "is_by_ref", True))
        self.assertEqual(self.commands.snapshot().parameters[0].id, parameter_id)
        self.assertFalse(self.commands.update_field("parameters", parameter_id, "is_by_ref", True))
        self.assertEqual(len(self.document.history.past), 2)
        self.document.undo()
        self.assertFalse(self.commands.snapshot().parameters[0].is_by_ref)
        self.document.redo()
        self.assertTrue(self.commands.snapshot().parameters[0].is_by_ref)

    def test_invalid_cell_rolls_back_without_history(self):
        before = self.document.snapshot().to_dict()
        for field, value in (("name", "数量"), ("name", "含 空格"), ("type", "无返回值"),
                             ("is_static", "true"), ("remark", "跨\n行"), ("id", "bad")):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                self.commands.update_field("variables", self.routine.variables[0].id, field, value)
            self.assertEqual(before, self.document.snapshot().to_dict())
            self.assertEqual(len(self.document.history.past), 0)
        self.assertFalse(self.document.dirty)

    def test_insert_move_delete_and_undo_stable_ids(self):
        inserted = self.commands.insert_row("parameters")
        self.assertEqual(len(self.commands.snapshot().parameters), 2)
        self.commands.move_row("parameters", inserted, -1)
        self.assertEqual(self.commands.snapshot().parameters[0].id, inserted)
        self.commands.delete_rows("parameters", [inserted])
        self.document.undo()
        self.assertEqual(self.commands.snapshot().parameters[0].id, inserted)
        self.document.undo()
        self.assertEqual(self.commands.snapshot().parameters[-1].id, inserted)

    def test_multirow_paste_is_one_atomic_transaction(self):
        history_size = len(self.document.history.past)
        self.commands.paste_cells("parameters", 0, 0, [
            ["新数量", "整数型", "1", "0", "1", "备注"],
            ["标题", "文本型", "0", "1", "0", "第二行"],
        ])
        self.assertEqual(len(self.document.history.past), history_size + 1)
        before = self.document.snapshot().to_dict()
        with self.assertRaises(ValueError):
            self.commands.paste_cells("parameters", 0, 0, [["重复", "整数型"], ["重复", "文本型"]])
        self.assertEqual(before, self.document.snapshot().to_dict())
        self.document.undo()
        self.assertEqual(self.commands.snapshot().parameters[0].name, "数量")
        self.assertEqual(len(self.commands.snapshot().parameters), 1)

    def test_custom_type_and_assembly_rename_preserve_qualification(self):
        parameter_id = self.routine.parameters[0].id
        self.assertIn("主程序集.人员信息", type_choices(self.document.program))
        self.commands.update_field("parameters", parameter_id, "type", "主程序集.人员信息")
        self.assertTrue(self.commands.snapshot().parameters[0].type.is_custom)
        AssemblyEditor(self.document, self.assembly.id).update_field("assembly", self.assembly.id, "name", "主模块")
        self.assertEqual(self.commands.snapshot().parameters[0].type.qualified_name, "主模块.人员信息")
        self.document.undo()
        self.assertEqual(self.commands.snapshot().parameters[0].type.qualified_name, "主程序集.人员信息")

    def test_body_preserves_blank_lines_metadata_and_statement_ids(self):
        before = self.commands.snapshot().statements[0]
        self.commands.replace_body("\n返回（数量）\n    \n")
        statements = self.commands.snapshot().statements
        self.assertEqual([node.text for node in statements], ["", "返回（数量）", "    ", ""])
        self.assertEqual(statements[1].id, before.id)
        self.assertEqual(statements[1].metadata, before.metadata)
        self.assertEqual(statements[1].source_position, before.source_position)
        self.commands.replace_body("\n返回（数量 + 1）\n    \n")
        self.assertEqual(self.commands.snapshot().statements[1].id, before.id)
        self.assertIsNone(self.commands.snapshot().statements[1].source_position)
        source = self.document.read_subroutine_source(self.routine.id)
        self.document.write_subroutine_source(self.routine.id, source)
        self.assertEqual([node.text for node in self.commands.snapshot().statements], ["", "返回（数量 + 1）", "    ", ""])

    def test_body_rejects_embedded_declaration_without_data_loss(self):
        before = self.document.snapshot().to_dict()
        with self.assertRaises(ValueError):
            self.commands.replace_body("调试输出（1）\n.参数 隐藏参数, 整数型")
        self.assertEqual(before, self.document.snapshot().to_dict())

    def test_source_switch_rejects_extra_unknown_or_incomplete_declarations(self):
        source = self.document.read_subroutine_source(self.routine.id)
        before = self.document.snapshot().to_dict()
        invalid = [
            source + ".子程序 偷加, 无返回值\n",
            source.replace(".参数 数量, 整数型", ".参数 数量, 整数型, 未知标志"),
            source.replace(".参数 数量, 整数型", ".参数 数量,"),
            ".全局变量 隐藏, 整数型\n" + source,
            source.replace(".程序集 主程序集", ".程序集 偷改名称"),
            source.replace(".子程序 计算,", ".子程序 有 空格,"),
        ]
        for draft in invalid:
            with self.subTest(draft=draft), self.assertRaises(ValueError):
                self.document.write_subroutine_source(self.routine.id, draft)
            self.assertEqual(before, self.document.snapshot().to_dict())
        self.assertFalse(self.document.history.can_undo)

    def test_noop_source_preserves_hidden_type_and_statement_metadata(self):
        self.commands.update_field("parameters", self.routine.parameters[0].id, "type", "主程序集.人员信息")
        before = self.document.snapshot().to_dict()
        self.document.write_subroutine_source(self.routine.id, self.document.read_subroutine_source(self.routine.id))
        self.assertEqual(before, self.document.snapshot().to_dict())

    def test_declaration_rejects_removed_package_field(self):
        before = self.document.snapshot().to_dict()
        with self.assertRaisesRegex(ValueError, "不允许修改字段"):
            self.commands.update_field("declaration", self.routine.id, "is_package", True)
        self.assertEqual(before, self.document.snapshot().to_dict())

    def test_subroutine_cpp_embed_round_trips_through_table_body(self):
        body = "返回（）\n#嵌入C开始 NativeCode2\nint value = 7;\n#嵌入C结束\n返回（value）"
        self.commands.replace_body(body)
        self.assertEqual(self.commands.read_body(), body)
        source = self.document.read_subroutine_source(self.routine.id)
        self.assertIn("#嵌入C开始 NativeCode2", source)
        self.document.write_subroutine_source(self.routine.id, source)
        self.assertEqual(self.commands.read_body(), body)
        self.assertEqual(
            self.commands.snapshot().statements[1].metadata["cpp_embed"]["content"],
            "int value = 7;",
        )

    def test_json_save_load_preserves_all_table_fields(self):
        parameter_id = self.routine.parameters[0].id
        for field in ("is_by_ref", "is_nullable", "is_array"):
            self.commands.update_field("parameters", parameter_id, field, True)
        self.commands.update_field("declaration", self.routine.id, "is_public", True)
        self.commands.replace_body("返回（数量）\n\n")
        before = self.document.snapshot().to_dict()
        with tempfile.TemporaryDirectory() as directory:
            target = self.document.save(Path(directory) / "表格测试.eproj")
            self.assertEqual(before, ProjectDocument.load(target).snapshot().to_dict())
            self.assertTrue(target.with_suffix(".eindex.sqlite").exists())
            self.assertIn(".参数 数量, 整数型, 参考, 可空, 数组", target.with_suffix(".e").read_text(encoding="utf-8"))

    def test_batch_source_write_is_atomic_and_retains_custom_type(self):
        second = Subroutine(name="读取")
        self.document.commit_validated("添加子程序", lambda program: program.assemblies[0].subroutines.append(second))
        first_source = self.document.read_subroutine_source(self.routine.id).replace(".子程序 计算,", ".子程序 改名,")
        second_source = self.document.read_subroutine_source(second.id)
        before = self.document.snapshot().to_dict()
        history_size = len(self.document.history.past)
        with self.assertRaises(ValueError):
            self.document.write_subroutine_sources({self.routine.id: first_source, second.id: second_source + ".参数 不合法, 整数型, 未知标志\n"})
        self.assertEqual(before, self.document.snapshot().to_dict())
        self.assertEqual(history_size, len(self.document.history.past))
        source = first_source.replace(".参数 数量, 整数型", ".参数 数量, 主程序集.人员信息")
        self.document.write_subroutine_sources({self.routine.id: source, second.id: second_source.replace(".子程序 读取,", ".子程序 加载,")})
        self.assertEqual(len(self.document.history.past), history_size + 1)
        self.assertEqual(self.commands.snapshot().parameters[0].type, DataType("人员信息", "主程序集.人员信息", True))
        self.assertIn("主程序集.人员信息", self.document.read_subroutine_source(self.routine.id))
        self.document.undo()
        self.assertEqual(before, self.document.snapshot().to_dict())

    def test_read_write_noop_does_not_normalize_existing_statement(self):
        self.document.commit("加载流程语句", lambda program: program.assemblies[0].subroutines[0].statements.append(Statement(kind="if", text="如果（数量 > 0）")))
        before = self.document.snapshot().to_dict()
        history_size = len(self.document.history.past)
        self.document.write_subroutine_source(self.routine.id, self.document.read_subroutine_source(self.routine.id))
        self.commands.replace_body(self.commands.read_body())
        self.assertEqual(before, self.document.snapshot().to_dict())
        self.assertEqual(history_size, len(self.document.history.past))

    def test_delete_last_subroutine_and_undo(self):
        commands = AssemblyEditor(self.document, self.assembly.id)
        commands.delete_subroutine(self.routine.id)
        self.assertEqual(commands.snapshot().subroutines, [])
        self.document.undo()
        self.assertEqual(commands.snapshot().subroutines[0].id, self.routine.id)
        new_id = commands.add_subroutine()
        self.assertNotEqual(new_id, self.routine.id)
        self.assertEqual(len(commands.snapshot().subroutines), 2)


if __name__ == "__main__":
    unittest.main()

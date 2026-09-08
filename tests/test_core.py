from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from model import DataType, ModelValidator, Parameter, Program, Statement, Subroutine, Variable
from state.document import ProjectDocument
from storage.project_store import ProjectStore
from storage.source_serializer import SourceSerializer


class AstStorageTests(unittest.TestCase):
    def make_program(self) -> Program:
        subroutine = Subroutine(
            name="计算总价",
            return_type=DataType("小数型"),
            is_public=True,
            parameters=[
                Parameter(name="单价", type=DataType("小数型")),
                Parameter(name="数量", type=DataType("整数型"), is_by_ref=True),
            ],
            variables=[Variable(name="总价", type=DataType("小数型"), is_static=True)],
            statements=[
                Statement(kind="if", text="如果（总价 > 100）"),
                Statement(kind="raw", text="    总价 ＝ 总价 × 0.9"),
                Statement(kind="return", text="返回（总价）"),
            ],
        )
        return Program(name="测试项目", assemblies=[
            __import__("model", fromlist=["Assembly"]).Assembly(name="程序集1", subroutines=[subroutine])
        ])

    def test_ast_json_round_trip_preserves_ids_and_fields(self):
        program = self.make_program()
        restored = Program.from_dict(program.to_dict())
        self.assertEqual(restored.to_dict(), program.to_dict())
        self.assertEqual(restored.assemblies[0].subroutines[0].parameters[1].id, program.assemblies[0].subroutines[0].parameters[1].id)

    def test_legacy_package_json_migrates_without_losing_ids(self):
        payload = self.make_program().to_dict()
        payload["schema_version"] = 3
        routine_data = payload["assemblies"][0]["subroutines"][0]
        routine_data["is_package"] = True
        routine_data["statements"][0]["text"] = ".如果（总价 > 100）"
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "旧项目.eproj"
            target.write_text(json.dumps({"format": "eide-project", "version": 2, "program": payload},
                                         ensure_ascii=False), encoding="utf-8")
            document = ProjectDocument.load(target)
            routine = document.get_subroutine(routine_data["id"])
            self.assertNotIn("is_package", routine.to_dict())
            self.assertTrue(routine.is_public)
            self.assertEqual(routine.parameters[1].id, routine_data["parameters"][1]["id"])
            self.assertEqual(document.program.schema_version, 4)
            document.save(target)
            self.assertNotIn("is_package", target.read_text(encoding="utf-8"))
            self.assertNotIn("易包", target.with_suffix(".e").read_text(encoding="utf-8"))
            self.assertEqual(document.snapshot().to_dict(), ProjectDocument.load(target).snapshot().to_dict())

    def test_legacy_package_in_code_file_is_normalized_only_on_save(self):
        document = ProjectDocument(self.make_program())
        with tempfile.TemporaryDirectory() as directory:
            target = document.save(Path(directory) / "迁移测试.eproj")
            code_file = document.program.code_files[0]
            source_path = document.source_path_for_code_file(code_file.id)
            normalized = source_path.read_text(encoding="utf-8")
            legacy = normalized.replace(".子程序 计算总价, 小数型, 公开", ".子程序 计算总价, 小数型, 公开, 易包", 1)
            self.assertNotEqual(legacy, normalized)
            source_path.write_text(legacy, encoding="utf-8")
            loaded = ProjectDocument.load(target)
            self.assertEqual(source_path.read_text(encoding="utf-8"), legacy)
            self.assertFalse(loaded.dirty)
            self.assertEqual(loaded.program.code_files[0].id, code_file.id)
            self.assertEqual(loaded.program.assemblies[0].subroutines[0].id,
                             document.program.assemblies[0].subroutines[0].id)
            self.assertEqual(loaded.read_code_file_source(code_file.id), normalized)
            loaded.save(target)
            self.assertEqual(source_path.read_text(encoding="utf-8"), normalized)
            self.assertEqual(loaded.snapshot().to_dict(), ProjectDocument.load(target).snapshot().to_dict())

    def test_legacy_package_source_is_read_but_not_written(self):
        serializer = SourceSerializer()
        legacy = ".子程序 读取配置, 整数型, 公开, 易包  // 易包迁移示例\n.参数 数量, 整数型, 参考\n返回（数量）\n"
        standalone = serializer.deserialize_subroutine(legacy)
        full = serializer.deserialize(".版本 2\n.程序集 主程序集\n\n" + legacy)
        for routine in (standalone, next(full.all_subroutines())):
            with self.subTest(routine=routine.id):
                self.assertTrue(routine.is_public)
                self.assertNotIn("is_package", routine.to_dict())
                normalized = serializer.serialize_subroutine(routine)
                self.assertTrue(normalized.startswith(".子程序 读取配置, 整数型, 公开  // 易包迁移示例\n"))
                self.assertIn(".参数 数量, 整数型, 参考", normalized)
                self.assertIn("返回（数量）", normalized)

    def test_source_round_trip_preserves_declarations(self):
        serializer = SourceSerializer()
        program = self.make_program()
        source = serializer.serialize(program)
        restored = serializer.deserialize(source)
        subroutine = restored.assemblies[0].subroutines[0]
        self.assertEqual(restored.name, "测试项目")
        self.assertEqual(subroutine.name, "计算总价")
        self.assertEqual(subroutine.return_type.name, "小数型")
        self.assertTrue(subroutine.is_public)
        self.assertTrue(subroutine.parameters[1].is_by_ref)
        self.assertTrue(subroutine.variables[0].is_static)
        self.assertEqual(len(subroutine.statements), 3)

    def test_json_and_sqlite_files_are_written(self):
        program = self.make_program()
        store = ProjectStore()
        with tempfile.TemporaryDirectory() as directory:
            project_path = Path(directory) / "测试项目.eproj"
            store.save_json(program, project_path)
            self.assertEqual(store.load_json(project_path).to_dict(), program.to_dict())
            index_path = store.rebuild_index(program, project_path)
            with sqlite3.connect(index_path) as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM subroutines").fetchone()[0], 1)
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM parameters").fetchone()[0], 2)
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM variables").fetchone()[0], 1)
            connection.close()

    def test_document_source_api_and_history(self):
        document = ProjectDocument(self.make_program())
        subroutine = next(document.program.all_subroutines())
        original = document.read_subroutine_source(subroutine.id)
        changed = original.replace("计算总价", "计算折扣")
        document.write_subroutine_source(subroutine.id, changed)
        self.assertEqual(document.get_subroutine(subroutine.id).name, "计算折扣")
        self.assertTrue(document.undo())
        self.assertEqual(document.get_subroutine(subroutine.id).name, "计算总价")
        self.assertTrue(document.redo())
        self.assertEqual(document.get_subroutine(subroutine.id).name, "计算折扣")

    def test_validator_rejects_duplicate_names(self):
        program = self.make_program()
        program.assemblies[0].subroutines.append(Subroutine(name="计算总价"))
        issues = ModelValidator().validate(program)
        self.assertTrue(any(issue.code == "duplicate_name" for issue in issues))


if __name__ == "__main__":
    unittest.main()

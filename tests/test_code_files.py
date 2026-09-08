from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from model import Assembly, Program, Statement, Subroutine
from state.document import ProjectDocument
from storage.project_store import ProjectStore
from storage.source_serializer import SourceSerializer


class CodeFileModelTests(unittest.TestCase):
    def make_program(self) -> Program:
        return Program(
            name="多文件工程",
            assemblies=[
                Assembly(name="主程序集", subroutines=[
                    Subroutine(name="启动", statements=[Statement(text='调试输出（"启动"）')]),
                ]),
                Assembly(name="配置程序集", subroutines=[Subroutine(name="读取配置")]),
            ],
        )

    def test_legacy_program_migrates_to_one_code_file_per_assembly(self):
        program = self.make_program()
        self.assertEqual(program.code_files, [])
        program.ensure_code_files()
        self.assertEqual(len(program.code_files), 2)
        self.assertEqual(
            [item.assembly_ids for item in program.code_files],
            [[assembly.id] for assembly in program.assemblies],
        )
        restored = Program.from_dict(program.to_dict())
        self.assertEqual(restored.to_dict(), program.to_dict())
        self.assertEqual(
            [item.id for item in restored.code_files],
            [item.id for item in program.code_files],
        )

    def test_create_code_file_gets_new_assembly_and_stable_source_scope(self):
        document = ProjectDocument(self.make_program())
        original_files = list(document.program.code_files)
        file_id = document.create_code_file()
        self.assertEqual(len(document.program.code_files), 3)
        created = document.get_code_file(file_id)
        self.assertEqual(created.assembly_ids, [document.program.assemblies[-1].id])
        self.assertEqual(document.code_file_for_node(document.program.assemblies[-1].id).id, file_id)
        source = document.read_code_file_source(file_id)
        self.assertIn(".程序集 程序集1", source)
        self.assertNotIn(".程序集 主程序集", source)
        self.assertEqual([item.id for item in document.program.code_files[:2]], [item.id for item in original_files])

    def test_aggregate_source_rename_preserves_code_file_identity(self):
        document = ProjectDocument(self.make_program())
        first_file = document.program.code_files[0]
        first_assembly = document.program.assemblies[0]
        source = document.read_source().replace(".程序集 主程序集", ".程序集 重命名程序集", 1)
        document.write_source(source)
        self.assertEqual(document.program.assemblies[0].id, first_assembly.id)
        self.assertEqual(document.program.code_files[0].id, first_file.id)
        self.assertEqual(document.program.code_files[0].relative_path, first_file.relative_path)
        self.assertEqual(document.program.code_files[0].assembly_ids, [first_assembly.id])

    def test_save_writes_each_code_file_and_index_relation(self):
        document = ProjectDocument(self.make_program())
        with tempfile.TemporaryDirectory() as directory:
            project_path = Path(directory) / "多文件工程.eproj"
            saved = document.save(project_path)
            self.assertEqual(saved, project_path)
            self.assertTrue((Path(directory) / "主程序集.e").exists())
            self.assertTrue((Path(directory) / "配置程序集.e").exists())
            self.assertTrue((Path(directory) / "多文件工程.e").exists())
            index_path = Path(directory) / "多文件工程.eindex.sqlite"
            with sqlite3.connect(index_path) as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM code_files").fetchone()[0], 2)
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM code_file_assemblies").fetchone()[0], 2)
            connection.close()
            loaded = ProjectDocument.load(saved)
            self.assertEqual(
                [(item.id, item.name, item.relative_path, item.assembly_ids) for item in loaded.program.code_files],
                [(item.id, item.name, item.relative_path, item.assembly_ids) for item in document.program.code_files],
            )

    def test_manifest_reopens_from_each_plain_text_code_file(self):
        document = ProjectDocument(self.make_program())
        with tempfile.TemporaryDirectory() as directory:
            project_path = document.save(Path(directory) / "纯文本工程.eproj")
            first_file, second_file = document.program.code_files
            first_source_path = Path(directory) / first_file.relative_path
            second_source_path = Path(directory) / second_file.relative_path
            first_source_path.write_text(
                first_source_path.read_text(encoding="utf-8").replace("启动", "启动改写"),
                encoding="utf-8",
            )
            reloaded = ProjectDocument.load(project_path)
            self.assertEqual(reloaded.get_subroutine(document.program.assemblies[0].subroutines[0].id).name, "启动改写")
            self.assertEqual(reloaded.get_subroutine(document.program.assemblies[1].subroutines[0].id).name, "读取配置")
            self.assertEqual(second_source_path.read_text(encoding="utf-8"), document.read_code_file_source(second_file.id))

    def test_invalid_code_file_source_keeps_ast_and_file_unchanged(self):
        document = ProjectDocument(self.make_program())
        code_file = document.program.code_files[0]
        before = document.snapshot().to_dict()
        with tempfile.TemporaryDirectory() as directory:
            project_path = document.save(Path(directory) / "解析失败.eproj")
            source_path = Path(directory) / code_file.relative_path
            original = source_path.read_text(encoding="utf-8")
            source_path.write_text(original + ".未知声明 不能静默丢弃\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                ProjectDocument.load(project_path)
            self.assertEqual(document.snapshot().to_dict(), before)
            self.assertEqual(source_path.read_text(encoding="utf-8"), original + ".未知声明 不能静默丢弃\n")

    def test_store_round_trip_accepts_explicit_code_file_records(self):
        program = self.make_program()
        program.ensure_code_files()
        program.code_files[0].name = "主代码"
        program.code_files[0].relative_path = "src/主代码.e"
        store = ProjectStore()
        with tempfile.TemporaryDirectory() as directory:
            project_path = Path(directory) / "项目.eproj"
            store.save_json(program, project_path)
            restored = store.load_json(project_path)
            self.assertEqual(restored.code_files[0].to_dict(), program.code_files[0].to_dict())
            self.assertEqual(SourceSerializer().serialize_code_file(restored, restored.code_files[0].id).count(".程序集"), 1)


if __name__ == "__main__":
    unittest.main()

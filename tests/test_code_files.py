from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from model import Assembly, DataType, Parameter, Program, Statement, Subroutine, TypeDefinition, Variable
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

    def test_source_folders_are_project_metadata_and_survive_round_trip(self):
        document = ProjectDocument(self.make_program())
        self.assertEqual(document.create_source_folder("src"), "src")
        self.assertEqual(document.create_source_folder("src/config"), "src/config")
        self.assertEqual(document.create_source_folder("src"), "src")
        self.assertEqual(document.program.metadata["source_folders"], ["src", "src/config"])
        with tempfile.TemporaryDirectory() as directory:
            project_path = document.save(Path(directory) / "目录工程.eproj")
            restored = ProjectDocument.load(project_path)
            self.assertEqual(restored.program.metadata["source_folders"], ["src", "src/config"])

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

    def test_snapshot_metadata_is_deeply_isolated(self):
        document = ProjectDocument.create_default()
        document.program.metadata["extension"] = {"values": [1]}
        snapshot = document.snapshot()
        snapshot.metadata["extension"]["values"].append(2)
        self.assertEqual(document.program.metadata["extension"]["values"], [1])

    def test_inserting_subroutine_does_not_shift_stable_ids(self):
        document = ProjectDocument(self.make_program())
        original_ids = {item.name: item.id for item in document.program.assemblies[0].subroutines}
        inserted = Subroutine(name="新增")
        document.commit_validated("插入子程序", lambda program: program.assemblies[0].subroutines.insert(0, inserted))
        self.assertEqual(
            {item.name: item.id for item in document.program.assemblies[0].subroutines},
            {"新增": inserted.id, **original_ids},
        )

    def test_moving_subroutines_preserves_stable_ids(self):
        document = ProjectDocument(Program(
            name="移动测试",
            assemblies=[Assembly(name="主程序集", subroutines=[
                Subroutine(name="Alpha"),
                Subroutine(name="Beta"),
            ])],
        ))
        first, second = document.program.assemblies[0].subroutines
        source = document.read_source()
        alpha_start = source.index(".子程序 Alpha")
        beta_start = source.index(".子程序 Beta")
        beta_block = source[beta_start:]
        alpha_block = source[alpha_start:beta_start]
        document.write_source(source[:alpha_start] + beta_block + "\n" + alpha_block)

        routines = document.program.assemblies[0].subroutines
        self.assertEqual([item.name for item in routines], ["Beta", "Alpha"])
        self.assertEqual(routines[0].id, second.id)
        self.assertEqual(routines[1].id, first.id)

    def test_full_code_file_source_resolves_custom_types(self):
        document = ProjectDocument(Program(
            name="类型解析测试",
            assemblies=[Assembly(name="主程序集", type_definitions=[
                TypeDefinition(name="人员信息", members=[Variable(name="姓名", type=DataType("文本型"))]),
            ], subroutines=[Subroutine(name="读取")])],
        ))
        code_file_id = document.program.code_files[0].id
        source = """.版本 2
.项目 类型解析测试

.程序集 主程序集
.数据类型 人员信息, struct
.成员 姓名, 文本型

.子程序 读取, 无返回值
.参数 item, 主程序集.人员信息
返回（）
"""

        document.write_code_file_source(code_file_id, source)
        parameter = document.program.assemblies[0].subroutines[0].parameters[0]
        member = document.program.assemblies[0].type_definitions[0].members[0]
        self.assertEqual(parameter.type, DataType("人员信息", "主程序集.人员信息", True))
        self.assertEqual(member.type, DataType("文本型", "", False))

    def test_windows_path_validation_is_case_insensitive_and_rejects_reserved_names(self):
        document = ProjectDocument(self.make_program())
        document.program.code_files[0].relative_path = "src/Alpha.e"
        document.program.code_files[1].relative_path = "src\\alpha.e"
        issues = document.validate()
        self.assertTrue(any(issue.code == "duplicate_name" for issue in issues))
        document.program.code_files[1].relative_path = "src/CON.e"
        issues = document.validate()
        self.assertTrue(any(issue.code == "reserved_path" for issue in issues))


if __name__ == "__main__":
    unittest.main()

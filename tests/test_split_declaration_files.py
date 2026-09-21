from __future__ import annotations

import json

from compiler.cpp_generator import CppGenerator
from model.ast import Assembly, DataType, Subroutine, TypeDefinition, Variable
from model.project_templates import create_project
from model.resources import ProjectResource
from state.document import ProjectDocument


def test_split_declaration_files_save_and_reload_with_stable_ids(tmp_path):
    """四类源码文件分别保存，重新载入后声明内容和稳定 ID 均不丢失。"""
    program = create_project("console", "拆分声明验证")
    assembly = program.assemblies[0]
    global_variable = Variable(name="应用名称", type=DataType("文本型"), remark="显示名称")
    type_definition = TypeDefinition(
        name="用户信息",
        remark="登录用户",
        members=[Variable(name="编号", type=DataType("整数型"))],
    )
    resource = ProjectResource(
        name="配置文件",
        kind="rcdata",
        path="resources/config.bin",
        resource_id="2000",
        remark="默认配置",
    )
    assembly.global_variables.append(global_variable)
    assembly.type_definitions.append(type_definition)
    program.resources.append(resource)
    resource_path = tmp_path / resource.path
    resource_path.parent.mkdir()
    resource_path.write_bytes(b"config")
    document = ProjectDocument(program)

    project_path = document.save(tmp_path / "拆分声明验证.suproj")
    manifest = json.loads(project_path.read_text(encoding="utf-8"))

    assert {path.name for path in tmp_path.glob("*.su")} == {
        "程序启动.su", "全局变量.su", "数据类型.su", "资源.su",
    }
    assert "resources" not in manifest
    assert manifest["resource_index"] == [{
        "id": resource.id,
        "fingerprint": manifest["resource_index"][0]["fingerprint"],
    }]
    assert "应用名称" not in project_path.read_text(encoding="utf-8")
    assert "用户信息" not in project_path.read_text(encoding="utf-8")
    assert "配置文件" not in project_path.read_text(encoding="utf-8")
    assert (tmp_path / "全局变量.su").read_text(encoding="utf-8") == (
        ".版本 2\n\n.全局变量 应用名称, 文本型  // 显示名称\n"
    )
    assert (tmp_path / "数据类型.su").read_text(encoding="utf-8") == (
        ".版本 2\n\n.数据类型 用户信息  // 登录用户\n.成员 编号, 整数型\n"
    )
    assert (tmp_path / "资源.su").read_text(encoding="utf-8") == (
        ".版本 2\n\n.文件 配置文件, 2000, resources/config.bin  // 默认配置\n"
    )

    reopened = ProjectDocument.load(project_path)
    restored_assembly = reopened.program.assemblies[0]

    assert restored_assembly.global_variables[0].id == global_variable.id
    assert restored_assembly.global_variables[0].remark == "显示名称"
    assert restored_assembly.type_definitions[0].id == type_definition.id
    assert restored_assembly.type_definitions[0].members[0].id == type_definition.members[0].id
    assert reopened.program.resources[0].id == resource.id
    assert reopened.program.resources[0].remark == "默认配置"


def test_multi_assembly_declarations_reload_to_original_owners(tmp_path):
    """多程序集共用独立声明文件时，保存重载后声明归属不能合并到首个程序集。"""
    first_global = Variable(name="主标题", type=DataType("文本型"))
    second_global = Variable(name="任务数量", type=DataType("整数型"))
    first_type = TypeDefinition(name="用户信息", members=[Variable(name="姓名")])
    second_type = TypeDefinition(name="任务信息", members=[Variable(name="编号")])
    program = create_project("console", "多程序集声明")
    first = program.assemblies[0]
    first.global_variables.append(first_global)
    first.type_definitions.append(first_type)
    second = Assembly(
        name="业务程序集",
        global_variables=[second_global],
        type_definitions=[second_type],
        subroutines=[Subroutine(name="处理任务")],
    )
    program.assemblies.append(second)
    program.ensure_code_files()
    document = ProjectDocument(program)

    project_path = document.save(tmp_path / "多程序集声明.suproj")
    reopened = ProjectDocument.load(project_path)
    restored = {assembly.name: assembly for assembly in reopened.program.assemblies}

    assert [item.name for item in restored[first.name].global_variables] == ["主标题"]
    assert [item.name for item in restored[second.name].global_variables] == ["任务数量"]
    assert [item.name for item in restored[first.name].type_definitions] == ["用户信息"]
    assert [item.name for item in restored[second.name].type_definitions] == ["任务信息"]
    assert restored[first.name].global_variables[0].id == first_global.id
    assert restored[second.name].global_variables[0].id == second_global.id
    assert restored[first.name].type_definitions[0].id == first_type.id
    assert restored[second.name].type_definitions[0].id == second_type.id


def test_cpp_generator_ignores_declaration_files():
    program = create_project("console", "生成验证")

    generated = CppGenerator().generate(program)

    assert len(generated.files) == 1
    assert not any(
        name in item.relative_path
        for item in generated.files
        for name in ("全局变量", "数据类型", "资源")
    )
    assert generated.diagnostics == []


def test_external_declaration_source_changes_are_merged_by_file_kind(tmp_path):
    program = create_project("console", "外部声明修改")
    document = ProjectDocument(program)
    globals_file = document.code_file_for_kind("globals")
    types_file = document.code_file_for_kind("types")
    resources_file = document.code_file_for_kind("resources")
    assert globals_file is not None and types_file is not None and resources_file is not None
    resource_path = tmp_path / "resources" / "external.bin"
    resource_path.parent.mkdir()
    resource_path.write_bytes(b"external")

    globals_path = tmp_path / globals_file.relative_path
    globals_path.write_text(
        ".版本 2\n\n.全局变量 外部变量, 文本型  // 外部修改\n",
        encoding="utf-8",
    )
    types_path = tmp_path / types_file.relative_path
    types_path.write_text(
        ".版本 2\n\n.数据类型 外部类型\n.成员 值, 整数型\n",
        encoding="utf-8",
    )
    resources_path = tmp_path / resources_file.relative_path
    resources_path.write_text(
        ".版本 2\n\n.文件 外部资源, 2100, resources/external.bin\n",
        encoding="utf-8",
    )

    assert document.load_code_file_source(globals_file.id, globals_path) is True
    assert document.load_code_file_source(types_file.id, types_path) is True
    assert document.load_code_file_source(resources_file.id, resources_path) is True

    assembly = document.program.assemblies[0]
    assert [(item.name, item.remark) for item in assembly.global_variables] == [
        ("外部变量", "外部修改"),
    ]
    assert assembly.type_definitions[0].name == "外部类型"
    assert assembly.type_definitions[0].members[0].name == "值"
    assert document.program.resources[0].name == "外部资源"


def test_minimal_declaration_sources_load_into_table_models(tmp_path):
    """三个用户示例文件应载入模型，供解决方案树对应表格直接显示。"""
    program = create_project("blank", "最简声明项目")
    document = ProjectDocument(program)
    sources = {
        "globals": ".版本 2\n\n.全局变量 全局变量1\n",
        "types": ".版本 2\n\n.数据类型 数据类型1\n",
        "resources": ".版本 2\n\n.图片 图片1\n",
    }

    for file_kind, source in sources.items():
        code_file = document.code_file_for_kind(file_kind)
        assert code_file is not None
        path = tmp_path / code_file.relative_path
        path.write_text(source, encoding="utf-8")
        assert document.load_code_file_source(code_file.id, path) is True

    assembly = document.program.assemblies[0]
    assert [(item.name, item.type.name) for item in assembly.global_variables] == [
        ("全局变量1", ""),
    ]
    assert [(item.name, item.kind) for item in assembly.type_definitions] == [
        ("数据类型1", "struct"),
    ]
    assert [(item.name, item.kind, item.resource_id, item.path) for item in document.program.resources] == [
        ("图片1", "bitmap", "", ""),
    ]


def test_legacy_declaration_source_with_assembly_and_resource_directive_still_loads(tmp_path):
    """旧声明格式继续可读，保存时再迁移到新格式。"""
    program = create_project("console", "旧格式兼容")
    document = ProjectDocument(program)
    legacy = {
        "globals": ".版本 2\n\n.程序集 主程序集\n.全局变量 旧变量, 文本型\n",
        "types": ".版本 2\n\n.程序集 主程序集\n.数据类型 旧类型, class\n",
        "resources": ".版本 2\n.资源 旧资源, rcdata, 2200, resources/legacy.bin\n",
    }
    resource_path = tmp_path / "resources" / "legacy.bin"
    resource_path.parent.mkdir()
    resource_path.write_bytes(b"legacy")

    for file_kind, source in legacy.items():
        code_file = document.code_file_for_kind(file_kind)
        assert code_file is not None
        path = tmp_path / code_file.relative_path
        path.write_text(source, encoding="utf-8")
        assert document.load_code_file_source(code_file.id, path) is True

    assembly = document.program.assemblies[0]
    assert assembly.global_variables[0].name == "旧变量"
    assert (assembly.type_definitions[0].name, assembly.type_definitions[0].kind) == ("旧类型", "class")
    assert document.program.resources[0].name == "旧资源"

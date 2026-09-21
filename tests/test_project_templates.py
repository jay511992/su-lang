"""内置项目模板的结构、生成目标和界面回归测试。"""

from pathlib import Path

import pytest

from compiler.cpp_generator import CppGenerator
from model import project_templates
from model.project_templates import create_project, load_templates
from services.project_service import ProjectService

EXPECTED_TEMPLATE_IDS = (
    "blank",
    "console",
    "window",
    "static_library",
    "dynamic_library",
    "module",
)


def test_builtin_project_templates_have_stable_display_order():
    templates = load_templates()

    assert tuple(item.id for item in templates[:6]) == EXPECTED_TEMPLATE_IDS
    assert all(item.description for item in templates)


@pytest.mark.parametrize("content", ["{损坏", "[]", "null", '"文本"', "42", "true"])
def test_broken_builtin_template_uses_internal_fallback(tmp_path: Path, monkeypatch, content):
    """语法损坏或根节点类型错误时，只回退对应的内置模板。"""
    (tmp_path / "console.json").write_text(content, encoding="utf-8")
    monkeypatch.setattr(project_templates, "TEMPLATE_DIRECTORY", tmp_path)

    templates = project_templates.load_templates()

    assert tuple(item.id for item in templates[:6]) == EXPECTED_TEMPLATE_IDS
    console = next(item for item in templates if item.id == "console")
    assert console.routine_name == "_启动子程序"


@pytest.mark.parametrize(
    ("template_id", "target_kind", "assembly_name", "file_name", "routine_name"),
    (
        ("console", "executable", "主程序集", "程序启动.su", "_启动子程序"),
        ("window", "executable", "主程序集", "程序集_启动窗口.su", "_启动窗口_创建完毕"),
        ("static_library", "static", "库程序集", "库接口.su", "示例函数"),
        ("dynamic_library", "shared", "库程序集", "库接口.su", "示例函数"),
        ("module", "module", "模块程序集", "模块入口.su", "模块入口"),
    ),
)
def test_project_template_creates_type_specific_initial_structure(
    template_id: str,
    target_kind: str,
    assembly_name: str,
    file_name: str,
    routine_name: str,
):
    program = create_project(template_id, f"{template_id}_项目")

    assert program.metadata["project_template"] == template_id
    assert program.metadata["target_kind"] == target_kind
    assert program.assemblies[0].name == assembly_name
    assert program.code_files[0].relative_path == file_name
    assert [item.file_kind for item in program.code_files] == [
        "code", "globals", "types", "resources",
    ]
    routine = program.assemblies[0].subroutines[0]
    assert routine.name == routine_name
    assert routine.is_public is (target_kind in {"static", "shared", "module"})
    assert "source_format" not in program.metadata
    assert not [issue for issue in ProjectService().create(program).validate() if issue.level == "error"]


def test_blank_project_has_no_generated_source_and_roundtrips(tmp_path: Path):
    service = ProjectService()
    document = service.create(create_project("blank", "空白项目验证"))

    assert document.program.assemblies == []
    assert [item.file_kind for item in document.program.code_files] == [
        "globals", "types", "resources",
    ]
    assert document.program.forms == []
    assert not [issue for issue in document.validate() if issue.level == "error"]

    project_path = service.save(document, tmp_path / "空白项目验证.suproj")
    assert {path.name for path in tmp_path.glob("*.su")} == {
        "全局变量.su", "数据类型.su", "资源.su",
    }
    reopened = service.open(project_path)

    assert reopened.program.metadata["project_template"] == "blank"
    assert reopened.program.assemblies == []
    assert [item.file_kind for item in reopened.program.code_files] == [
        "globals", "types", "resources",
    ]


@pytest.mark.parametrize(
    ("template_id", "cmake_target"),
    (
        ("console", "add_executable(${PROJECT_NAME}"),
        ("static_library", "add_library(${PROJECT_NAME} STATIC"),
        ("dynamic_library", "add_library(${PROJECT_NAME} SHARED"),
        ("module", "add_library(${PROJECT_NAME} MODULE"),
    ),
)
def test_project_templates_generate_expected_cpp_target(template_id: str, cmake_target: str):
    project = CppGenerator().generate(create_project(template_id, f"{template_id}_生成验证"))

    assert cmake_target in project.cmake
    assert project.diagnostics == []


def test_window_template_creates_mfc_target_and_form():
    program = create_project("window", "窗口模板验证")

    assert program.metadata["subsystem"] == "windows"
    assert program.metadata["ui_framework"] == "mfc"
    assert len(program.forms) == 1
    assert program.forms[0].title == "窗口模板验证"


@pytest.mark.ui
def test_new_project_dialog_lists_all_builtin_types(qtbot):
    from ui.project_template_dialog import ProjectTemplateDialog

    dialog = ProjectTemplateDialog()
    qtbot.addWidget(dialog)

    template_ids = tuple(
        str(dialog.template_list.item(index).data(0x0100))
        for index in range(dialog.template_list.count())
    )
    assert template_ids[:6] == EXPECTED_TEMPLATE_IDS
    assert all(
        not dialog.template_list.item(index).icon().isNull()
        for index in range(6)
    )

    dialog.template_list.setCurrentRow(0)
    assert dialog.template_info_title.text() == "空白项目"
    assert "创建空的全局变量.su、数据类型.su、资源.su" in dialog.template_info_description.text()


@pytest.mark.ui
def test_blank_project_first_subroutine_creates_buildable_startup(qtbot):
    """空白项目第一次新建子程序时应补齐源码归属和默认可执行入口。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create(create_project("blank", "空白入口验证"))
    window._activate_project_document(document)

    window.new_subroutine()

    assert len(document.program.assemblies) == 1
    assert len(document.program.code_files) == 4
    assert document.program.code_files[0].relative_path == "程序启动.su"
    routine = next(document.program.all_subroutines())
    assert routine.name == "_启动子程序"
    assert document.program.code_file_for_subroutine(routine.id) is document.program.code_files[0]
    assert CppGenerator().generate(document.program).diagnostics == []

    document.dirty = False


@pytest.mark.ui
def test_blank_project_first_code_file_still_creates_startup_subroutine(qtbot):
    """空白项目先建代码文件时，第一个子程序仍应成为默认可执行入口。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create(create_project("blank", "空白代码文件验证"))
    window._activate_project_document(document)
    code_file_id = document.create_code_file(relative_path="自定义入口.su")
    window.open_code_file(code_file_id)

    window.new_subroutine()

    routine = next(document.program.all_subroutines())
    assert routine.name == "_启动子程序"
    assert document.program.code_file_for_subroutine(routine.id) is document.get_code_file(code_file_id)
    assert CppGenerator().generate(document.program).diagnostics == []

    document.dirty = False


@pytest.mark.ui
def test_blank_project_declaration_then_subroutine_reuses_declaration_assembly(qtbot):
    """先录入工程声明再建函数时，函数文件应复用同一程序集。"""
    from state.structure_editor import DeclarationFileEditor
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create(create_project("blank", "声明后入口验证"))
    window._activate_project_document(document)
    globals_file = document.code_file_for_kind("globals")
    assert globals_file is not None
    DeclarationFileEditor(document, globals_file.id).insert_row("global_variables")
    declaration_assembly = document.program.assemblies[0]
    assert not document.program.code_file_for_assembly(declaration_assembly.id)

    window.new_subroutine()

    assert len(document.program.assemblies) == 1
    assert document.program.code_file_for_assembly(declaration_assembly.id) is not None
    current_assembly = document.program.assemblies[0]
    assert current_assembly.id == declaration_assembly.id
    assert current_assembly.subroutines
    assert document.program.code_file_for_subroutine(current_assembly.subroutines[0].id) is not None
    document.dirty = False

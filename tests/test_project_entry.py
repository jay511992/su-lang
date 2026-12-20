"""各类项目的标准入口、落盘、编译与进程退出码。"""

import subprocess
from dataclasses import replace

import pytest

from compiler.build_manager import BuildManager
from compiler.cpp_generator import CppGenerator
from compiler.dui_generator import DuiProjectGenerator
from model.ast import Assembly, DataType, Statement, Subroutine
from model.project_entry import entry_issue
from model.project_template_catalog import DEFAULT_TEMPLATES, TEMPLATE_ORDER
from model.project_templates import create_project, template_by_id
from state.document import ProjectDocument
from state.structure_editor import AssemblyEditor


@pytest.mark.parametrize("template", TEMPLATE_ORDER)
def test_entry_survives_save_and_generation(tmp_path, template):
    configured = template_by_id(template)
    expected = next(t for t in DEFAULT_TEMPLATES if t.id == template)
    if template in {"window", "window_win32"}:
        # 模板文件允许独立修改宽高，入口约定仍与内置模板一致。
        expected = replace(expected, window_width=configured.window_width, window_height=configured.window_height)
    assert configured == expected
    doc = ProjectDocument(create_project(template, "入口测试"))
    path = doc.save(tmp_path / "入口测试.suproj")
    loaded = ProjectDocument.load(path)
    is_window = template in {"window", "window_win32"}
    assert not loaded.load_diagnostics
    program = loaded.program
    assert not entry_issue(program)
    if is_window:
        assert [form.name for form in program.forms] == ["_启动窗口"]
        assert (program.forms[0].width, program.forms[0].height) == (configured.window_width, configured.window_height)
        assert not list(program.all_subroutines())
        if template == "window":
            assert not DuiProjectGenerator().generate(program).diagnostics
        return
    routine, = program.all_subroutines()
    assert routine.name == "_启动子程序"
    assert routine.return_type.name == "整数型"
    assert routine.statements[-1].text == "返回 (0)"
    library = template in {"module", "static_library", "dynamic_library"}
    assert routine.is_public == library
    project = CppGenerator().generate(program)
    assert not project.diagnostics
    assert sum(file.content.count("int main()") for file in project.files) == int(not library)


@pytest.mark.parametrize("template", TEMPLATE_ORDER)
def test_invalid_entry_is_reported_on_save_and_generation(tmp_path, template):
    doc = ProjectDocument(create_project(template))
    if template in {"window", "window_win32"}:
        doc.program.forms[0].name = "其他窗口"
        expected = "_启动窗口"
    else:
        next(doc.program.all_subroutines()).return_type = DataType("文本型")
        expected = "_启动子程序"
    with pytest.raises(ValueError, match=expected):
        doc.save(tmp_path / "错误.suproj")
    generator = DuiProjectGenerator() if template == "window" else CppGenerator()
    assert any(expected in message for message in generator.generate(doc.program).diagnostics)


def test_missing_duplicate_class_and_imported_entry():
    program = create_project("blank")
    original = program.assemblies[0]
    other = Assembly(name="其他", subroutines=[Subroutine(name="_启动子程序", return_type=DataType("整数型"))])
    program.assemblies.append(other)
    assert entry_issue(program)[0] == "duplicate_startup"
    original.subroutines.clear()
    other.is_class = True
    assert entry_issue(program)[0] == "missing_startup"
    other.is_class = False
    program.metadata["module_assembly_ids"] = {"模块": [other.id]}
    assert entry_issue(program)[0] == "missing_startup"
    doc = ProjectDocument(program)
    restored = AssemblyEditor(doc, original.id).add_subroutine()
    assert doc.get_subroutine(restored).name == "_启动子程序"
    assert not entry_issue(doc.program)


def test_startup_result_is_process_exit_code(tmp_path, llvm_tools):
    config, env = llvm_tools
    program = create_project("blank", "ExitCode")
    next(program.all_subroutines()).statements = [Statement(text="返回（37）")]
    result = BuildManager().build(program, tmp_path, config)
    assert result.success, result.output
    run = subprocess.run([str(result.output_path)], env=env, cwd=tmp_path, capture_output=True, timeout=10, check=False)
    assert run.returncode == 37


def test_legacy_entry_is_diagnosed_without_rewriting_source(tmp_path):
    doc = ProjectDocument(create_project("console"))
    routine = next(doc.program.all_subroutines())
    routine.return_type = DataType("无返回值")
    routine.statements.pop()
    path = doc.save(tmp_path / "旧项目.suproj", validate=False)
    sources = {p: p.read_bytes() for p in tmp_path.rglob("*.su")}
    loaded = ProjectDocument.load(path)
    assert any("_启动子程序" in msg and "整数型" in msg for msg in loaded.load_diagnostics)
    assert sources and all(p.read_bytes() == content for p, content in sources.items())
    routine = next(loaded.program.all_subroutines())
    routine.name = "_startup"
    assert entry_issue(loaded.program)[0] == "missing_startup"
    assert CppGenerator._find_startup(loaded.program) is None


def test_only_startup_can_fall_through_and_empty_return_is_invalid():
    doc = ProjectDocument(create_project("blank"))
    routine = next(doc.program.all_subroutines())
    routine.statements.clear()
    assert not doc.validator.validate(doc.program)
    generated = CppGenerator().generate(doc.program)
    assert any("return 0;" in file.content for file in generated.files)
    routine.statements.append(Statement(text="返回（）"))
    assert "empty_return_value" in {i.code for i in doc.validator.validate(doc.program)}
    routine.statements.clear()
    routine.name = "普通函数"
    assert "missing_return_value" in {i.code for i in doc.validator.validate(doc.program)}


def test_window_uses_form_even_if_an_ordinary_routine_has_the_startup_name():
    program = create_project("window")
    program.assemblies.append(Assembly(name="普通", subroutines=[Subroutine(name="_启动子程序")]))
    program.ensure_code_files()
    assert not entry_issue(program)
    assert CppGenerator._find_startup(program) is None
    program.forms.clear()
    with pytest.raises(ValueError, match="_启动窗口"):
        DuiProjectGenerator().generate(program)
    program.metadata.pop("ui_framework")
    program.metadata.pop("project_template")
    assert entry_issue(program)[0] == "missing_startup_form"


def test_dialog_describes_all_builtin_entries(qtbot):
    from ui.project_template_dialog import ProjectTemplateDialog

    dialog = ProjectTemplateDialog()
    qtbot.addWidget(dialog)
    checked = set()
    for index, template in enumerate(dialog.templates):
        if template.id not in TEMPLATE_ORDER:
            continue
        dialog.template_list.setCurrentRow(index)
        description = dialog.template_info_description.text()
        if template.id in {"window", "window_win32"}:
            assert "_启动窗口" in description and "_启动子程序" not in description
        else:
            assert "_启动子程序" in description and "整数型" in description
        checked.add(template.id)
    assert checked == set(TEMPLATE_ORDER)


@pytest.mark.parametrize("template", ["static_library", "dynamic_library", "module"])
def test_library_entry_builds_with_managed_llvm(tmp_path, llvm_tools, template):
    config, _env = llvm_tools
    result = BuildManager().build(create_project(template, "EntryLibrary"), tmp_path, config)
    assert result.success, result.output
    assert result.output_path.is_file()
    assert result.output_path.suffix == (".lib" if template == "static_library" else ".dll")


@pytest.mark.parametrize("name", ["_startup", "_window_created", "_启动窗口_创建完毕", "_启动子程序"])
def test_standalone_build_requires_current_integer_entry(name):
    program = create_project("blank")
    program.metadata.clear()
    routine = next(program.all_subroutines())
    routine.name = name
    if name == "_启动子程序":
        routine.return_type = DataType("无返回值")
        routine.statements.clear()
    generated = CppGenerator().generate(program)
    assert any("_启动子程序" in msg for msg in generated.diagnostics)
    assert all("int main()" not in file.content for file in generated.files)


def test_old_template_cannot_supply_an_alternative_entry(tmp_path, monkeypatch):
    import json

    from model import project_templates

    monkeypatch.setattr(project_templates, "TEMPLATE_DIRECTORY", tmp_path)
    for name, fields in [("flag", {"has_startup": True}), ("alias", {"initial_content": "startup", "routine_name": "_startup"})]:
        (tmp_path / f"{name}.json").write_text(json.dumps({"id": name, **fields}), encoding="utf8")
    assert {item.id for item in project_templates.load_templates()} == set(TEMPLATE_ORDER)

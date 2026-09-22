"""项目生命周期模块的保存失败、切换确认和主窗口集成测试。"""

from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from model.ast import Program
from services.project_service import ProjectService
from ui.project_lifecycle import ProjectLifecycleMixin


class _EmptyTabs:
    """提供无打开页面的最小标签容器。"""

    @staticmethod
    def count() -> int:
        return 0

    @staticmethod
    def widget(_index):
        return None


class _LifecycleHost(ProjectLifecycleMixin):
    """仅承载保存确认逻辑的轻量宿主。"""

    def __init__(self):
        self.project_service = ProjectService()
        self._startup_document = self.project_service.create(Program(name=""))
        self.document = self.project_service.create()
        self.document.dirty = True
        self.current_file: Path | None = Path("现有.suproj")
        self.code_tabs = _EmptyTabs()
        self.saved = False
        self.saved_as = False

    @property
    def has_open_project(self) -> bool:
        return True

    def _save_to(
        self,
        _path: Path,
        *,
        validate: bool = True,
        sync_pages: bool = True,
    ) -> bool:
        del validate, sync_pages
        self.saved = True
        return False

    def save_as_project(self) -> bool:
        self.saved_as = True
        return False

    def sync_all_pages(self, *, validate: bool = True) -> None:
        return None


def test_confirm_save_failure_blocks_project_switch(monkeypatch):
    """验证用户选择保存但保存失败时不能继续切换项目。"""
    host = _LifecycleHost()
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Save,
    )

    assert host._confirm_discard_or_save() is False
    assert host.saved is True


def test_unsaved_project_requires_save_as_before_switch(monkeypatch):
    """验证无路径项目不能用不存在的恢复文件伪装成已保存。"""
    host = _LifecycleHost()
    host.current_file = None
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Save,
    )

    assert host._confirm_discard_or_save() is False
    assert host.saved_as is True


def test_reference_sync_preserves_project_identity_and_uses_manifest_fields(tmp_path):
    """项目打开时同步支持库不能改变引用 ID、名称和启用状态。"""
    from model.ast import ModuleReference
    from modules.manifest import ModuleManifest
    from modules.reference_sync import synchronize_module_references

    include = tmp_path / "include"
    header = include / "control.h"
    source = tmp_path / "src" / "control.cpp"
    include.mkdir()
    header.write_text("class Control {};", encoding="utf-8")
    source.parent.mkdir()
    source.write_text("int value = 1;", encoding="utf-8")
    manifest = ModuleManifest(
        id="widgets",
        name="组件库",
        version="2.0.0",
        kind="component",
        component_mode="source",
        systems=("windows-x64",),
        platforms=("windows-x64",),
        include_dirs=("include",),
        headers=("include/control.h",),
        sources=("src/control.cpp",),
        files=("include/control.h", "src/control.cpp"),
        root=tmp_path,
    )
    reference = ModuleReference(
        id="ref_keep",
        name="用户名称",
        path=str(tmp_path),
        module_id="widgets",
        enabled=False,
    )
    program = Program(module_references=[reference])

    synchronized, changes = synchronize_module_references(program, {manifest.id: manifest})
    updated = synchronized.module_references[0]

    assert updated.id == "ref_keep"
    assert updated.name == "用户名称"
    assert updated.enabled is False
    assert updated.include_dirs == [str(include)]
    assert updated.sources == [str(source)]
    assert updated.module_component_mode == "source"
    assert changes == ("widgets 2.0.0",)


def test_default_support_library_initializes_once_and_respects_removal():
    """旧项目补齐核心支持库后，用户主动移除时不能再次自动加入。"""
    from modules.loader import ModuleLoader
    from modules.reference_sync import initialize_default_support_libraries

    registry = ModuleLoader().discover([Path("lib")])
    initialized, added = initialize_default_support_libraries(Program(), registry)

    assert added == ("sulang-core-support",)
    assert [item.module_id for item in initialized.module_references] == ["sulang-core-support"]
    initialized.module_references.clear()

    reopened, reopened_added = initialize_default_support_libraries(initialized, registry)

    assert reopened_added == ()
    assert reopened.module_references == []


def test_close_save_failure_blocks_window_exit():
    """验证关闭前保存失败会传递失败状态。"""
    host = _LifecycleHost()

    assert host._save_on_close() is False
    assert host.saved is True


@pytest.mark.ui
def test_main_window_save_reports_failure_and_keeps_dirty_document(qtbot, tmp_path, monkeypatch):
    """验证真实主窗口保存错误不会把页面或文档误标为已保存。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create()
    window._activate_project_document(document)
    window.document.program.metadata["default_support_initialized"] = True
    document.dirty = True
    messages: list[str] = []
    sync_calls: list[dict] = []
    monkeypatch.setattr(window, "sync_all_pages", lambda **kwargs: sync_calls.append(kwargs))
    monkeypatch.setattr(document, "save", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("磁盘失败")))
    monkeypatch.setattr(QMessageBox, "critical", lambda _parent, _title, message: messages.append(str(message)))

    assert window._save_to(tmp_path / "失败.suproj", sync_pages=False) is False
    assert document.dirty is True
    assert window.current_file is None
    assert messages == ["磁盘失败"]
    assert sync_calls == []

    document.dirty = False


@pytest.mark.ui
def test_main_window_layout_prioritizes_startup_and_editor_space(qtbot):
    """启动页默认显示项目，进入项目后恢复其他侧栏并按需打开输出区。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window.show()

    assert window.project_dock.isVisible()
    assert window.left_tabs.currentIndex() == window.project_panel.project_tab_index
    assert window.left_tabs.tabText(window.project_panel.project_tab_index) == "项目"
    assert window.project_dock.windowTitle() == "项目"
    assert window.project_panel.tree.accessibleName() == "项目"
    assert window.project_panel.search.accessibleName() == "搜索项目"
    assert window.property_dock.isHidden()
    assert window.bottom_dock.isHidden()

    document = window.project_service.create()
    window._activate_project_document(document)

    assert window.project_dock.isVisible()
    assert window.property_dock.isVisible()
    assert window.bottom_dock.isHidden()

    window.show_output_tab("输出")
    assert window.bottom_dock.isVisible()

    document.dirty = False


@pytest.mark.ui
@pytest.mark.parametrize("cancel", [False, True])
def test_opening_another_project_replaces_current_project_unless_cancelled(
    qtbot, tmp_path, monkeypatch, cancel,
):
    """真实打开入口只保留一个项目；取消切换时保留旧文档、标签及筛选。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    monkeypatch.setattr(window, "_save_on_close", lambda: True)
    monkeypatch.setattr(window.recent_projects, "add", lambda _path: None)
    for name in ("旧项目", "新项目"):
        program = Program.create_default()
        program.name = name
        document = window.project_service.create(program)
        window.project_service.save(document, tmp_path / name / f"{name}.suproj")
    first_path = tmp_path / "旧项目" / "旧项目.suproj"
    second_path = tmp_path / "新项目" / "新项目.suproj"
    assert window.open_project_path(str(first_path))
    first_document = window.document
    first_file = first_document.program.code_files[0]
    first_page = window.code_tabs.currentWidget()
    window.project_panel.search.setText("不存在的旧项目筛选")
    first_document.dirty = True
    confirmations = []

    def confirm(_parent, title, _text, _buttons):
        confirmations.append(title)
        return QMessageBox.StandardButton.Cancel if cancel else QMessageBox.StandardButton.Discard

    monkeypatch.setattr(QMessageBox, "question", confirm)

    assert window.open_project_path(str(second_path)) is (not cancel)
    assert confirmations == ["未保存修改"]
    assert window.code_tabs.count() == 1
    assert window.project_panel.tree.topLevelItemCount() == 7
    if cancel:
        assert window.document is first_document
        assert window.document.dirty
        assert window.current_file == first_path
        assert window.code_tabs.currentWidget() is first_page
        assert window.project_panel.search.text() == "不存在的旧项目筛选"
        assert ("code_file", first_file.id) in window.project_panel._nodes
    else:
        assert window.document is not first_document
        assert window.document.program.name == "新项目"
        assert window.current_file == second_path
        assert window.code_tabs.currentWidget() is not first_page
        assert window.code_tabs.currentWidget().document is window.document
        assert window.project_panel.search.text() == ""
        assert ("sources_root", first_document.program.id) not in window.project_panel._nodes
        assert ("code_file", first_file.id) not in window.project_panel._nodes


@pytest.mark.ui
def test_workspace_session_restores_open_tabs_and_active_page(qtbot):
    """项目只记录内容区标签及活动页，并能恢复代码、窗口和资源编辑器。"""
    from model.project_templates import create_project
    from ui.main_window import MainWindow
    from ui.resource_editor import ResourceEditorPage

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create(create_project("window", "会话项目"))
    window._activate_project_document(document)
    form = document.program.forms[0]
    window.open_form_designer(form.id)
    window.open_resource_editor()

    window._capture_workspace_session()
    session = document.program.metadata["workspace_session"]
    assert [item["kind"] for item in session["tabs"]] == ["code_file", "form", "resources"]
    assert session["active"]["kind"] == "resources"

    window._close_all_tabs_without_prompt()
    assert window._restore_workspace_session() is True
    assert window.code_tabs.count() == 3
    assert isinstance(window.code_tabs.currentWidget(), ResourceEditorPage)
    document.dirty = False


@pytest.mark.ui
def test_workspace_session_restores_declaration_view_mode(qtbot):
    """声明文件标签恢复后应保留用户上次查看的源码模式。"""
    from model.project_templates import create_project
    from ui.declaration_file_page import DeclarationFilePage
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create(create_project("console", "声明会话项目"))
    window._activate_project_document(document)
    types_file = document.code_file_for_kind("types")
    assert types_file is not None

    window.open_code_file(types_file.id)
    page = window.current_declaration_page()
    assert isinstance(page, DeclarationFilePage)
    assert page.set_mode("cpp_source")

    window._capture_workspace_session()
    window._close_all_tabs_without_prompt()

    assert window._restore_workspace_session() is True
    restored = window.current_declaration_page()
    assert isinstance(restored, DeclarationFilePage)
    assert restored.code_file_id == types_file.id
    assert restored.mode == "cpp_source"
    assert restored.cpp_source_button.isChecked()
    document.dirty = False


@pytest.mark.ui
def test_clicking_code_file_shows_all_routines(qtbot):
    """项目树选择代码文件必须打开完整文件范围。"""
    from model.ast import Statement, Subroutine
    from model.project_templates import create_project
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    program = create_project("console", "代码文件显示测试")
    assembly = program.assemblies[0]
    second = Subroutine(name="第二个函数", statements=[Statement(text="输出（2）")])
    assembly.subroutines.append(second)
    document = window.project_service.create(program)
    window._activate_project_document(document)
    page = window.current_page()
    assert page is not None
    assert set(page.structured.blocks) == {item.id for item in assembly.subroutines}
    assert all(not block.isHidden() for block in page.structured.blocks.values())

    window._on_node_selected("code_file", program.code_files[0].id)

    assert set(page.structured.blocks) == {item.id for item in assembly.subroutines}
    assert all(not block.isHidden() for block in page.structured.blocks.values())
    document.dirty = False


@pytest.mark.ui
def test_open_project_defaults_to_complete_code_file(qtbot):
    """项目首次打开代码文件时默认创建并显示全部函数。"""
    from model.ast import Statement, Subroutine
    from model.project_templates import create_project
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    program = create_project("console", "默认完整源码测试")
    assembly = program.assemblies[0]
    assembly.subroutines.append(
        Subroutine(name="第二个函数", statements=[Statement(text="输出（2）")])
    )
    document = window.project_service.create(program)
    window._activate_project_document(document)

    page = window.current_page()
    assert page is not None
    assert set(page.structured.blocks) == {item.id for item in assembly.subroutines}
    assert all(not block.isHidden() for block in page.structured.blocks.values())
    document.dirty = False


@pytest.mark.ui
def test_clicking_subroutine_focuses_target_without_hiding_other_routines(qtbot):
    """项目树选择函数时只定位目标，完整代码仍保持可见。"""
    from model.ast import Statement, Subroutine
    from model.project_templates import create_project
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    program = create_project("console", "函数定位测试")
    assembly = program.assemblies[0]
    first = assembly.subroutines[0]
    second = Subroutine(name="第二个函数", statements=[Statement(text="输出（2）")])
    assembly.subroutines.append(second)
    document = window.project_service.create(program)
    window._activate_project_document(document)
    page = window.current_page()
    assert page is not None

    window._on_node_selected("subroutine", second.id)

    assert window.current_page() is page
    assert page.subroutine_id == second.id
    assert page.structured.active_id == second.id
    assert set(page.structured.blocks) == {first.id, second.id}
    assert all(not block.isHidden() for block in page.structured.blocks.values())
    document.dirty = False


@pytest.mark.ui
def test_project_tree_new_commands_insert_after_editor_cursor(qtbot, monkeypatch):
    """项目树新增函数和参数时应沿用编辑器当前函数及当前行位置。"""
    from model.ast import Parameter, Subroutine
    from model.project_templates import create_project
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    monkeypatch.setattr(window, "_save_on_close", lambda: True)
    program = create_project("console", "树形插入测试")
    assembly = program.assemblies[0]
    first = assembly.subroutines[0]
    first_parameter = Parameter(name="参数一")
    last_parameter = Parameter(name="参数三")
    first.parameters = [first_parameter, last_parameter]
    second = Subroutine(name="第二个函数")
    assembly.subroutines.append(second)
    document = window.project_service.create(program)
    window._activate_project_document(document)
    page = window.current_page()
    assert page is not None
    page.structured.show_all_subroutines()
    parameter_table = page.structured.blocks[first.id].tables["parameters"]
    parameter_table.setCurrentIndex(parameter_table.model().index(0, 0))
    parameter_table.setFocus()
    qtbot.wait(0)

    window.add_declaration_for_node("subroutine", first.id, "parameters")
    window.new_subroutine_for_node("subroutine", first.id)

    assert document.program.assemblies[0].subroutines[0].id == first.id
    assert document.program.assemblies[0].subroutines[2].id == second.id
    assert len(document.program.assemblies[0].subroutines) == 3
    parameters = document.get_subroutine(first.id).parameters
    assert parameters[0].id == first_parameter.id
    assert parameters[2].id == last_parameter.id
    assert len(parameters) == 3
    document.dirty = False


@pytest.mark.ui
def test_support_library_page_adds_to_project_and_refreshes_candidates(qtbot):
    """验证详情页一键加入、停用引用和候选范围形成完整闭环。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create()
    window._activate_project_document(document)
    manifest = window.module_registry.get("testlib")
    assert manifest is not None
    window.support_library_page.show_manifest(manifest)

    assert window.support_library_page.add_button.isEnabled() is True
    assert "SuTestAdd" not in window.syntax_registry.names("library_function")

    window.support_library_page.add_button.click()

    reference = next(
        item for item in document.program.module_references
        if item.module_id == "testlib"
    )
    assert reference.module_id == "testlib"
    assert window.support_library_page.add_button.isEnabled() is False
    assert window.support_library_page.add_button.text() == "已加入当前项目"
    assert "SuTestAdd" in window.syntax_registry.names("library_function")

    window.toggle_module_reference(reference.id)
    assert "SuTestAdd" not in window.syntax_registry.names("library_function")
    document.dirty = False


@pytest.mark.ui
def test_switching_projects_discards_previous_private_support_libraries(qtbot, tmp_path):
    """验证项目支持库发现每次重建，不会把旧项目私有库带入新项目。"""
    from ui.main_window import MainWindow

    first_root = tmp_path / "first"
    second_root = tmp_path / "second"
    library_root = first_root / "modules" / "private_lib"
    library_root.mkdir(parents=True)
    second_root.mkdir()
    (library_root / "private.sulib").write_text(
        '{"id":"private_lib","name":"项目私有库","systems":["native"]}',
        encoding="utf-8",
    )
    window = MainWindow()
    qtbot.addWidget(window)

    window._activate_project_document(
        window.project_service.create(),
        discover_root=first_root,
    )
    assert window.module_registry.get("private_lib") is not None

    window._activate_project_document(
        window.project_service.create(),
        discover_root=second_root,
    )
    assert window.module_registry.get("private_lib") is None
    window.document.dirty = False

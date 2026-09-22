"""模块引用对话框与主窗口用例的回归测试。"""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QMessageBox

from model.ast import Assembly, ModuleReference, Program
from model.component_events import (
    ComponentEventDefinition,
    EventParameterDefinition,
)
from model.window_form import (
    ComponentDefinition,
    ComponentInterfaceDefinition,
    ComponentMfcDefinition,
)
from modules.loader import ModuleRegistry
from modules.manifest import ModuleManifest
from modules.symbols import LibraryConstant, LibraryFunction, LibrarySymbolSet, LibraryType
from state.document import ProjectDocument
from ui.module_reference_mixin import ModuleReferenceMixin
from ui.panels import NODE_ROLE, ProjectPanel, SupportLibraryPage, walk_tree
from ui.project_dialogs import ModuleReferenceDialog


@pytest.mark.ui
def test_module_reference_dialog_roundtrip_runtime_files_and_remark(qtbot):
    reference = ModuleReference(
        name="网络库",
        runtime_files=["runtime/a.dll", "runtime/b.dll"],
        remark="运行时依赖",
    )
    dialog = ModuleReferenceDialog(reference)
    qtbot.addWidget(dialog)

    values = dialog.values()

    assert values["runtime_files"] == ["runtime/a.dll", "runtime/b.dll"]
    assert values["remark"] == "运行时依赖"


@pytest.mark.ui
def test_module_reference_dialog_rejects_empty_name_without_closing(qtbot, monkeypatch):
    dialog = ModuleReferenceDialog(ModuleReference())
    qtbot.addWidget(dialog)
    dialog.name_edit.clear()
    warnings: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, message: warnings.append(str(message)))

    dialog._accept_values()

    assert dialog.result() != QDialog.DialogCode.Accepted
    assert warnings == ["模块引用名称不能为空。"]


class _ReferenceHost(ModuleReferenceMixin):
    """模块引用用例的轻量宿主。"""

    def __init__(self):
        self.document = ProjectDocument(Program(name="示例", assemblies=[Assembly(name="程序集1")]))
        self.has_open_project = True
        self.refreshed = 0

    def refresh_project_tree(self) -> None:
        self.refreshed += 1

    def _update_window_title(self) -> None:
        self.refreshed += 1


class _StatusBar:
    def __init__(self):
        self.message = ""

    def showMessage(self, message, _timeout=0) -> None:
        self.message = str(message)


class _SupportLibraryHost(_ReferenceHost):
    def __init__(self, registry):
        super().__init__()
        self.module_registry = registry
        self.syntax_registry = None
        self.messages: list[str] = []
        self._status_bar = _StatusBar()

    def statusBar(self):
        return self._status_bar

    def output_message(self, message: str) -> None:
        self.messages.append(message)


class _SupportLibraryProjectPanel:
    def __init__(self):
        self.has_project = False
        self.states: dict[str, bool] = {}

    def set_support_library_project_state(self, has_project, states) -> None:
        self.has_project = bool(has_project)
        self.states = dict(states)


def test_module_reference_mixin_adds_all_dialog_values_atomically(monkeypatch):
    values = {
        "name": "网络库",
        "kind": "dynamic_library",
        "path": "lib/network",
        "include_dirs": [],
        "library_dirs": [],
        "libraries": [],
        "compile_definitions": [],
        "headers": [],
        "runtime_files": ["runtime/network.dll"],
        "remark": "网络运行库",
    }

    class _AcceptedDialog:
        DialogCode = QDialog.DialogCode

        def __init__(self, _reference, _parent):
            pass

        @staticmethod
        def exec():
            return QDialog.DialogCode.Accepted

        @staticmethod
        def values():
            return values

    monkeypatch.setattr("ui.module_reference_mixin.ModuleReferenceDialog", _AcceptedDialog)
    host = _ReferenceHost()

    host.add_module_reference()

    reference = host.document.program.module_references[0]
    assert reference.runtime_files == ["runtime/network.dll"]
    assert reference.remark == "网络运行库"
    assert host.refreshed == 2


def test_module_reference_mixin_cancel_does_not_mutate_document(monkeypatch):
    class _CancelledDialog:
        DialogCode = QDialog.DialogCode

        def __init__(self, _reference, _parent):
            pass

        @staticmethod
        def exec():
            return QDialog.DialogCode.Rejected

    monkeypatch.setattr("ui.module_reference_mixin.ModuleReferenceDialog", _CancelledDialog)
    host = _ReferenceHost()
    before = host.document.snapshot().to_dict()

    host.add_module_reference()

    assert host.document.snapshot().to_dict() == before
    assert host.refreshed == 0


def test_add_support_library_adds_dependencies_in_one_document_transaction(tmp_path):
    registry = ModuleRegistry()
    registry.register(ModuleManifest(
        id="base",
        name="基础库",
        systems=("native",),
        platforms=("native",),
        root=tmp_path,
    ))
    registry.register(ModuleManifest(
        id="network",
        name="网络库",
        systems=("native",),
        platforms=("native",),
        dependencies=("base",),
        root=tmp_path,
    ))
    host = _SupportLibraryHost(registry)

    host.add_support_library("network")

    references = host.document.program.module_references
    assert [reference.module_id for reference in references] == ["base", "network"]
    assert len(host.document.history.past) == 1
    assert "基础库、网络库" in host.messages[0]
    assert host.syntax_registry is not None


def test_add_support_library_reenables_existing_disabled_reference_atomically(tmp_path):
    manifest = ModuleManifest(
        id="widgets",
        name="组件库",
        systems=("native",),
        platforms=("native",),
        root=tmp_path,
    )
    registry = ModuleRegistry()
    registry.register(manifest)
    host = _SupportLibraryHost(registry)
    reference = manifest.to_reference()
    reference.enabled = False
    host.document.program.module_references.append(reference)

    host.add_support_library("widgets")

    assert host.document.program.module_references[0].enabled is True
    assert len(host.document.history.past) == 1
    assert host.messages == ["已加入支持库：组件库"]


def test_support_library_checkbox_updates_current_project_reference(tmp_path):
    """支持库勾选状态通过文档事务写入当前项目，并刷新项目级候选状态。"""
    manifest = ModuleManifest(
        id="widgets",
        name="组件库",
        systems=("native",),
        platforms=("native",),
        root=tmp_path,
    )
    registry = ModuleRegistry()
    registry.register(manifest)
    host = _SupportLibraryHost(registry)
    host.project_panel = _SupportLibraryProjectPanel()
    host.document.program.module_references.append(manifest.to_reference())

    host.set_support_library_enabled("widgets", False)

    assert host.document.program.module_references[0].enabled is False
    assert host.document.dirty is True
    assert host.project_panel.states == {"widgets": False}

    host.set_support_library_enabled("widgets", True)

    assert host.document.program.module_references[0].enabled is True
    assert host.project_panel.states == {"widgets": True}


def test_support_library_checkbox_adds_missing_library_with_dependencies(tmp_path):
    """勾选尚未加入项目的支持库时，复用加入支持库及依赖的完整流程。"""
    manifest = ModuleManifest(
        id="widgets",
        name="组件库",
        systems=("native",),
        platforms=("native",),
        root=tmp_path,
    )
    registry = ModuleRegistry()
    registry.register(manifest)
    host = _SupportLibraryHost(registry)

    host.set_support_library_enabled("widgets", True)

    assert [item.module_id for item in host.document.program.module_references] == ["widgets"]
    assert host.document.program.module_references[0].enabled is True


def test_support_library_enabled_state_roundtrips_through_project_file(tmp_path):
    """支持库勾选状态写入项目配置，重开项目后仍按项目恢复。"""
    reference = ModuleReference(name="示例库", module_id="sample", enabled=False)
    document = ProjectDocument(Program.create_default())
    document.program.module_references.append(reference)
    project_path = tmp_path / "勾选状态.suproj"

    document.save(project_path)
    restored = ProjectDocument.load(project_path)

    assert restored.program.module_references[0].module_id == "sample"
    assert restored.program.module_references[0].enabled is False


@pytest.mark.ui
def test_support_library_page_distinguishes_disabled_project_reference(qtbot, tmp_path):
    manifest = ModuleManifest(
        id="sample",
        name="示例库",
        systems=("native",),
        root=tmp_path,
    )
    page = SupportLibraryPage()
    qtbot.addWidget(page)
    page.show_manifest(manifest)

    page.set_project_state(True, {"sample": False})

    assert page.add_button.text() == "已加入（已禁用）"
    assert page.add_button.isEnabled() is False
    assert "不会进入代码候选" in page.project_status.text()

    page.set_project_state(True, {"sample": True})
    assert page.add_button.text() == "已加入当前项目"
    assert "会进入代码候选" in page.project_status.text()

    page.set_project_state(True, {})
    assert page.add_button.text() == "添加到当前项目"
    assert "尚未加入" in page.project_status.text()


@pytest.mark.ui
def test_project_panel_keeps_support_library_tab_visible_when_narrow(qtbot, tmp_path):
    """左侧面板缩窄时三个选择页仍应同时可见，支持库入口不能进入滚动区。"""
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    panel.resize(190, 520)
    panel.set_support_libraries([
        ModuleManifest(id="sample", name="示例组件库", systems=("native",), root=tmp_path),
    ])
    panel.show()
    qtbot.waitExposed(panel)

    tab_bar = panel.tabs.tabBar()
    assert tab_bar.usesScrollButtons() is False
    assert panel.tabs.isTabVisible(panel.support_library_tab_index) is True
    assert tab_bar.tabRect(panel.support_library_tab_index).right() < tab_bar.width()
    assert "已发现 1 个支持库" in panel.tabs.tabToolTip(panel.support_library_tab_index)

    panel.show_support_libraries()
    assert panel.tabs.currentIndex() == panel.support_library_tab_index


@pytest.mark.ui
def test_support_library_tree_checkbox_tracks_current_project_and_starts_collapsed(qtbot, tmp_path):
    """支持库顶层勾选框只表示当前项目启用状态，树形重建后保持默认收缩。"""
    manifest = ModuleManifest(
        id="sample",
        name="示例支持库",
        systems=("native",),
        root=tmp_path,
    )
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    panel.set_support_libraries([manifest])
    item = panel.library_tree.topLevelItem(0)
    assert item.checkState(0) == Qt.CheckState.Unchecked
    assert item.isExpanded() is False

    states = []
    panel.support_library_enabled_changed.connect(
        lambda module_id, enabled: states.append((module_id, enabled))
    )
    panel.set_support_library_project_state(True, {manifest.id: True})
    assert item.checkState(0) == Qt.CheckState.Checked
    assert states == []

    item.setCheckState(0, Qt.CheckState.Unchecked)
    assert states == [(manifest.id, False)]
    item.setExpanded(True)
    panel.set_support_libraries([manifest])
    assert panel.library_tree.topLevelItem(0).isExpanded() is False


@pytest.mark.ui
def test_project_panel_does_not_add_builtin_commands_to_support_library_tree(qtbot):
    """流程控制、调试命令和数据类型只属于系统语法，不伪装成支持库节点。"""
    panel = ProjectPanel()
    qtbot.addWidget(panel)

    assert panel.library_tree.topLevelItemCount() == 0

    categories = {
        panel.syntax_tree.topLevelItem(i).text(0)
        for i in range(panel.syntax_tree.topLevelItemCount())
    }
    assert categories == {"流程控制", "数据类型", "核心函数"}


@pytest.mark.ui
def test_support_library_tree_groups_by_source_name_and_shows_symbol_icons(qtbot):
    """支持库按 TXT 来源名称分类，分类下直接显示带类型图标的符号。"""
    manifest = ModuleManifest.load("lib/core_support/core_support.sulib")
    panel = ProjectPanel()
    qtbot.addWidget(panel)

    panel.set_support_libraries([manifest])

    items = list(walk_tree(panel.library_tree))
    texts = {item.text(0) for item in items}
    assert "文本操作 (27)" in texts
    assert "常量 (335)" in texts
    assert not any(text.startswith("函数 (") for text in texts)
    text_category = next(item for item in items if item.text(0) == "文本操作 (27)")
    constant_category = next(item for item in items if item.text(0) == "常量 (335)")
    symbol_items = [
        text_category.child(index)
        for index in range(text_category.childCount())
        if text_category.child(index).data(0, NODE_ROLE)[0] == "support_library_symbol"
    ]
    assert symbol_items
    function_item = next(item for item in symbol_items if "取文本长度" in item.text(0))
    constant_item = next(
        constant_category.child(index)
        for index in range(constant_category.childCount())
        if "换行符" in constant_category.child(index).text(0)
    )
    assert function_item.icon(0).isNull() is False
    assert constant_item.icon(0).isNull() is False
    assert function_item.text(0) == "取文本长度"
    assert constant_item.text(0) == "换行符"
    assert "CoreTextLength" not in function_item.text(0)
    assert "CoreConstant" not in constant_item.text(0)

    selections: list[tuple[str, str, object]] = []
    panel.support_library_selected.connect(
        lambda module_id, kind, name: selections.append((module_id, kind, name))
    )
    panel.library_tree.setCurrentItem(function_item)
    assert selections[-1] == (manifest.id, "library_function", "CoreTextLength")

    panel.library_tree.setCurrentItem(text_category)
    assert selections[-1] == (manifest.id, "group", "文本操作")


@pytest.mark.ui
def test_support_library_tree_only_shows_symbols_with_chinese_public_names(
    qtbot,
    monkeypatch,
    tmp_path,
):
    """未声明中文公开名称的实现符号不能进入树，也不能占用分类数量。"""
    manifest = ModuleManifest(
        id="sample-library",
        name="示例支持库",
        capabilities=("symbol_categories",),
        headers=("include/公开分类.h",),
        root=tmp_path,
    )
    symbols = LibrarySymbolSet(
        functions=[
            LibraryFunction("VisibleFunction", display_name="公开函数", category="公开分类"),
            LibraryFunction("InternalFunction", category="公开分类"),
        ],
        types=[
            LibraryType("VisibleType", display_name="公开类型", category="公开分类"),
            LibraryType("InternalType", category="内部分类"),
        ],
        constants=[
            LibraryConstant("VISIBLE_VALUE", display_name="公开常量"),
            LibraryConstant("INTERNAL_VALUE"),
        ],
        # 模拟旧符号索引漏写公开符号所属分类的情况。
        categories=["内部分类"],
    )
    monkeypatch.setattr(ModuleManifest, "parse_symbols", lambda _manifest: symbols)
    panel = ProjectPanel()
    qtbot.addWidget(panel)

    panel.set_support_libraries([manifest])

    items = list(walk_tree(panel.library_tree))
    texts = {item.text(0) for item in items}
    assert "公开分类 (2)" in texts
    assert "内部分类 (0)" not in texts
    assert {"公开函数", "公开类型", "公开常量"} <= texts
    assert "未设置中文名称" not in texts
    assert not any("Internal" in text or "INTERNAL" in text for text in texts)

    page = SupportLibraryPage()
    qtbot.addWidget(page)
    page.show_symbol(manifest, "group", "公开分类")
    category_text = page.browser.toPlainText()
    assert "函数 (1)" in category_text
    assert "数据类型 (1)" in category_text
    assert "include/公开分类.h" in category_text
    assert "InternalFunction" not in category_text
    assert "InternalType" not in category_text

    page.show_manifest(manifest)
    manifest_text = page.browser.toPlainText()
    assert "函数数量\n1" in manifest_text
    assert "数据类型数量\n1" in manifest_text
    assert "常量数量\n1" in manifest_text
    assert "未设置中文名称" not in manifest_text
    assert "INTERNAL_VALUE" not in manifest_text


@pytest.mark.ui
def test_support_library_information_page_shows_development_details(qtbot):
    """树形保持中文显示，信息页公开来源文件、英文符号和函数签名。"""
    manifest = ModuleManifest.load("lib/core_support/core_support.sulib")
    page = SupportLibraryPage()
    qtbot.addWidget(page)

    page.show_symbol(manifest, "group", "文本操作")

    text = page.browser.toPlainText()
    assert "文本操作" in text
    assert "取文本长度" in text
    assert "CoreTextLength" in text
    assert "include/text.h" in text
    assert "include/variables.h" not in text
    assert "文件清单" not in text

    page.show_symbol(manifest, "library_function", "CoreTextLength")
    function_text = page.browser.toPlainText()
    assert "取文本长度" in function_text
    assert "文本数据" in function_text
    assert "CoreTextLength" in function_text
    assert "std::" in function_text

    page.show_manifest(manifest)
    manifest_text = page.browser.toPlainText()
    assert "取文本长度" in manifest_text
    assert "CoreTextLength" in manifest_text
    assert "include/text.h" in manifest_text
    assert "src/text.cpp" in manifest_text
    assert "sulang-core-support" in manifest_text
    assert "原始清单" not in manifest_text


@pytest.mark.ui
def test_support_library_tree_shows_component_interfaces_and_routes_selection(
    qtbot,
    tmp_path,
):
    """组件支持库应在左侧树中公开组件、属性、方法和事件。"""
    (tmp_path / "sample_button.h").write_text(
        """
#pragma once
inline int internal_helper(int value) {
    return call_common_method(value);
}
// @component sample_button
// @name 示例按钮
class CSampleButton {
public:
    // @name 强调色
    SULANG_MFC_PROPERTY(accent);
};
""",
        encoding="utf-8",
    )
    manifest = ModuleManifest(
        id="sample-widgets",
        name="示例组件库",
        kind="component",
        capabilities=("mfc_components",),
        headers=("sample_button.h",),
        component_mode="source",
        systems=("native",),
        root=tmp_path,
    )
    component = ComponentDefinition(
        key="sample_button",
        display_name="示例按钮",
        description="演示组件",
        name_prefix="按钮",
        default_text="确定",
        default_width=100,
        default_height=32,
        events=("click",),
        methods=("set_accent",),
        properties=("accent",),
        mfc=ComponentMfcDefinition(
            class_name="CSampleButton",
            header="sample_button.h",
        ),
        module_id=manifest.id,
        property_defaults=(("accent", "blue"),),
        property_interfaces=(ComponentInterfaceDefinition(
            "accent", "强调色", "按钮颜色", "文本型"
        ),),
        method_interfaces=(ComponentInterfaceDefinition(
            "set_accent",
            "设置强调色",
            "修改按钮颜色",
            parameters=(EventParameterDefinition("颜色", "文本型", key="value"),),
            return_display_name="是否成功",
            return_display_type="逻辑型",
        ),),
    )
    click_event = ComponentEventDefinition(
        "click",
        "被单击",
        (EventParameterDefinition("发送者"),),
    )
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    panel.set_support_libraries([manifest], [component], {"click": click_event})

    items = list(walk_tree(panel.library_tree))
    texts = {item.text(0) for item in items}
    assert "组件 (1)" in texts
    assert "示例按钮" in texts
    assert "属性 (1)" in texts
    assert "强调色" in texts
    assert "方法 (1)" in texts
    assert "设置强调色" in texts
    assert "事件 (1)" in texts
    assert "被单击" in texts
    assert not any("sample_button" in text or "set_accent" in text for text in texts)
    assert not any(text.startswith("函数 (") for text in texts)
    assert not any("internal_helper" in text or "call_common_method" in text for text in texts)

    selections: list[tuple[str, str, object]] = []
    panel.support_library_selected.connect(
        lambda module_id, kind, name: selections.append((module_id, kind, name))
    )
    event_item = next(
        item
        for item in items
        if item.data(0, NODE_ROLE)
        == (
            "support_library_component_interface",
            manifest.id,
            "component_event",
            component.key,
            "click",
        )
    )
    panel.library_tree.setCurrentItem(event_item)

    assert selections[-1] == (
        manifest.id,
        "component_event",
        (component.key, "click"),
    )


@pytest.mark.ui
def test_support_library_page_shows_component_and_event_details(qtbot, tmp_path):
    """点击组件接口后，中央详情页应显示构建与事件参数信息。"""
    manifest = ModuleManifest(
        id="sample-widgets",
        name="示例组件库",
        kind="component",
        capabilities=("mfc_components",),
        headers=("sample_button.h",),
        component_mode="source",
        systems=("native",),
        root=tmp_path,
    )
    component = ComponentDefinition(
        key="sample_button",
        display_name="示例按钮",
        description="演示组件",
        name_prefix="按钮",
        default_text="确定",
        default_width=100,
        default_height=32,
        events=("click",),
        methods=("set_accent",),
        properties=("accent",),
        mfc=ComponentMfcDefinition(
            class_name="CSampleButton",
            header="sample_button.h",
        ),
        module_id=manifest.id,
        property_defaults=(("accent", "blue"),),
        property_interfaces=(ComponentInterfaceDefinition(
            "accent", "强调色", "按钮颜色", "文本型"
        ),),
        method_interfaces=(ComponentInterfaceDefinition(
            "set_accent",
            "设置强调色",
            "修改按钮颜色",
            parameters=(EventParameterDefinition("颜色", "文本型", key="value"),),
            return_display_name="是否成功",
            return_display_type="逻辑型",
        ),),
    )
    click_event = ComponentEventDefinition(
        "click",
        "被单击",
        (EventParameterDefinition("发送者", remark="触发事件的组件", key="sender"),),
        "用户单击组件时触发",
    )
    registry = ModuleRegistry()
    registry.register(manifest)
    registry.component_definitions[component.key] = component
    registry.component_event_definitions[click_event.key] = click_event
    page = SupportLibraryPage(registry)
    qtbot.addWidget(page)

    page.show_symbol(manifest, "component", component.key)
    component_text = page.browser.toPlainText()
    assert "示例按钮" in component_text
    assert "CSampleButton" in component_text
    assert "sample_button.h" in component_text
    assert "sample_button" in component_text
    assert "强调色" in component_text
    assert "设置强调色" in component_text
    assert "演示组件" in component_text

    page.show_symbol(
        manifest,
        "component_property",
        (component.key, "accent"),
    )
    property_text = page.browser.toPlainText()
    assert "文本型" in property_text
    assert "按钮颜色" in property_text

    page.show_symbol(
        manifest,
        "component_method",
        (component.key, "set_accent"),
    )
    method_text = page.browser.toPlainText()
    assert "修改按钮颜色" in method_text
    assert "set_accent" in method_text
    assert "value" in method_text
    assert "是否成功" in method_text

    page.show_symbol(
        manifest,
        "component_event",
        (component.key, click_event.key),
    )
    event_text = page.browser.toPlainText()
    assert "被单击" in event_text
    assert "发送者" in event_text
    assert "click" in event_text
    assert "sender" in event_text
    assert "用户单击组件时触发" in event_text
    assert "触发事件的组件" in event_text

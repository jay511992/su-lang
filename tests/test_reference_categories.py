"""参考、SuLang 模块与 C++ 构建依赖的分类和编辑入口测试。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QTreeWidgetItemIterator

from model.ast import ModuleReference, Program
from model.reference_kinds import (
    MODULE_CATEGORY,
    NATIVE_DEPENDENCY_CATEGORY,
    REFERENCE_CATEGORY,
    SUPPORT_LIBRARY_CATEGORY,
    reference_category,
)
from modules.manifest import ModuleManifest
from ui.module_reference_mixin import ModuleReferenceMixin
from ui.project_dialogs import ModuleReferenceDialog
from ui.solution_tree import build_modern_solution_tree


def test_reference_category_matches_generator_consumption() -> None:
    assert reference_category("project") == REFERENCE_CATEGORY
    assert reference_category("module_library") == MODULE_CATEGORY
    assert reference_category("module_library", "e-module-zyjsonvalue") == MODULE_CATEGORY
    assert reference_category("static_library", "sulang-core-support") == SUPPORT_LIBRARY_CATEGORY
    assert reference_category("dynamic_library", "sulang-dui") == SUPPORT_LIBRARY_CATEGORY
    for kind in ("include_directory", "source_directory", "static_library", "dynamic_library", "package"):
        assert reference_category(kind) == NATIVE_DEPENDENCY_CATEGORY


def test_real_static_support_manifest_stays_in_support_library_table() -> None:
    manifest_path = Path(__file__).resolve().parents[1] / "lib" / "core_support" / "core_support.sulib"
    reference = ModuleManifest.load(manifest_path).to_reference()
    assert reference.kind == "static_library"
    assert reference.module_id == "sulang-core-support"
    assert reference_category(reference.kind, reference.module_id) == SUPPORT_LIBRARY_CATEGORY

    root = build_modern_solution_tree(Program(name="支持库分类", module_references=[reference]))
    by_kind = {item.kind: item for item in root.children}
    assert by_kind["modules_root"].label == "模块"
    assert by_kind["support_libraries_root"].label == "支持库"
    assert by_kind["native_dependencies_root"].label == "C++依赖"
    assert by_kind["support_libraries_root"].children[0].label == reference.name
    assert by_kind["support_libraries_root"].children[0].children == []


def test_project_support_library_double_click_locates_existing_library(qtbot) -> None:
    from ui.main_window import MainWindow
    from ui.module_code_view_dialog import ModuleCodeViewDialog
    from ui.panels import NODE_ROLE
    from ui.structured_editor import StructuredCodeEditor
    from ui.table_view import CellDelegate, StructureTableView

    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    manifest = window.module_registry.modules["sulang-core-support"]
    reference = manifest.to_reference()
    module = ModuleReference(name="文本模块", kind="module_library", module_id="text-module")
    program = Program(name="定位支持库", module_references=[reference, module])
    window.document = window.project_service.create(program)
    window.refresh_project_tree()
    window.show()
    before = window.code_tabs.currentWidget()

    for kind in ("modules_root", "support_libraries_root"):
        parent = window.project_panel._nodes[(kind, program.id)]
        parent.setExpanded(False)
        window.project_tree.scrollToItem(parent)
        position = window.project_tree.visualItemRect(parent).center()
        qtbot.mouseClick(window.project_tree.viewport(), Qt.MouseButton.LeftButton, pos=position)
        qtbot.mouseDClick(window.project_tree.viewport(), Qt.MouseButton.LeftButton, pos=position)
        qtbot.mouseRelease(window.project_tree.viewport(), Qt.MouseButton.LeftButton, pos=position)
        assert parent.isExpanded()
        assert window.project_panel.tabs.currentIndex() == window.project_panel.project_tab_index
        assert window.code_tabs.currentWidget() is before
        assert not window.findChildren(ModuleCodeViewDialog)

    item = window.project_panel._nodes[("module_reference", reference.id)]
    window.project_tree.setCurrentItem(item)
    assert window.project_panel.tabs.currentIndex() == window.project_panel.project_tab_index
    window.project_tree.itemDoubleClicked.emit(item, 0)

    assert window.project_panel.tabs.currentIndex() == window.project_panel.support_library_tab_index
    assert window.library_tree.currentItem().data(0, NODE_ROLE) == ("support_library", manifest.id)
    assert window.code_tabs.currentWidget() is window.support_library_page
    assert window.support_library_page._current_module_id == manifest.id
    assert not window.findChildren(ModuleCodeViewDialog)
    page = window.support_library_page
    assert page.detail_stack.currentWidget() is page.detail_tables
    assert manifest.name in page.detail_header.text()
    assert "统计：函数 " in page.detail_header.text()
    assert page.detail_tables.count() == 0

    function = next(item for item in manifest.parse_symbols().functions if item.display_name and item.parameters)
    iterator = QTreeWidgetItemIterator(window.library_tree)
    while (node := iterator.value()) is not None:
        if node.data(0, NODE_ROLE) == ("support_library_symbol", manifest.id, "library_function", function.name):
            break
        iterator += 1
    assert node is not None
    group = node.parent()
    if group.data(0, NODE_ROLE)[0] == "support_library_group":
        window.library_tree.setCurrentItem(group)
        assert "统计：" in page.detail_header.text()
        assert page.detail_tables.count() == 0
    window.library_tree.setCurrentItem(node)
    view = page.detail_stack.currentWidget()
    assert isinstance(view, StructuredCodeEditor)
    assert view.shared_line_number_area.isHidden()
    block, = view.blocks.values()
    table = block.tables["declaration"]
    assert isinstance(table, StructureTableView)
    assert isinstance(table.itemDelegate(), CellDelegate)
    assert table.model().rowCount() == 1
    assert table.model().index(0, 0).data() == function.display_name
    assert function.display_name in page.detail_header.text()
    assert block.body.isHidden()
    assert not block.tables["parameters"].isHidden()
    qtbot.waitUntil(lambda: block.tables["parameters"].y() >= table.geometry().bottom())
    params = block.tables["parameters"].model()
    assert params.rowCount() == len(function.parameters)
    parameter = function.parameters[0]
    assert params.index(0, 0).data() == (parameter.display_name or parameter.name)
    assert parameter.name in params.index(0, 5).data()
    assert window.project_panel.locate_support_library(manifest.id)
    library = window.library_tree.currentItem()
    labels = [library.child(i).text(0) for i in range(library.childCount())]
    assert labels.count("常量表") == 1
    assert "常量" not in labels and "DLL目录" not in labels
    window.library_tree.setCurrentItem(library.child(labels.index("常量表")))
    assert page._declaration_view is None
    assert page.detail_tables.currentWidget().model().rowCount() > 1


def test_native_dialog_restricts_types_to_native_dependencies(qtbot) -> None:
    dialog = ModuleReferenceDialog(
        ModuleReference(kind="static_library"),
        allowed_kinds=("include_directory", "source_directory", "static_library", "dynamic_library", "package"),
    )
    qtbot.addWidget(dialog)
    kinds = [dialog.kind_edit.itemData(index) for index in range(dialog.kind_edit.count())]
    assert kinds == ["include_directory", "source_directory", "static_library", "dynamic_library", "package"]
    assert dialog.kind_edit.currentData() == "static_library"
    assert dialog.windowTitle() == "配置C++依赖"
    assert dialog.values()["kind"] == "static_library"


def test_module_dialog_cannot_change_into_native_library(qtbot) -> None:
    dialog = ModuleReferenceDialog(ModuleReference(kind="module_library"), allowed_kinds=("module_library",))
    qtbot.addWidget(dialog)
    assert dialog.kind_edit.count() == 1
    assert dialog.kind_edit.currentData() == "module_library"
    assert dialog.windowTitle() == "配置模块引用"


def test_module_category_uses_sulib_import_instead_of_empty_reference() -> None:
    owner = SimpleNamespace(
        has_open_project=True,
        import_sulang_module=Mock(),
    )
    owner.add_module_reference = lambda **kwargs: ModuleReferenceMixin.add_module_reference(owner, **kwargs)

    ModuleReferenceMixin.add_module_reference_for_node(owner, "modules_root", "")

    owner.import_sulang_module.assert_called_once_with(MODULE_CATEGORY)


def test_support_library_category_uses_sulib_import() -> None:
    owner = SimpleNamespace(
        has_open_project=True,
        import_sulang_module=Mock(),
    )

    ModuleReferenceMixin.add_module_reference(owner, category=SUPPORT_LIBRARY_CATEGORY)

    owner.import_sulang_module.assert_called_once_with(SUPPORT_LIBRARY_CATEGORY)


def test_existing_module_reference_refreshes_to_new_manifest_path(tmp_path: Path) -> None:
    manifest = ModuleManifest(
        id="su_test_module",
        name="测试模块",
        kind="module",
        systems=("windows-x64",),
        root=tmp_path,
    )
    reference = ModuleReference(
        name="测试模块",
        kind="module_library",
        path="old/build/lib",
        module_id=manifest.id,
    )
    document = SimpleNamespace(update_module_reference=Mock())
    owner = SimpleNamespace(document=document)

    changed = ModuleReferenceMixin._synchronize_existing_reference(owner, reference, manifest)

    assert changed is True
    document.update_module_reference.assert_called_once()
    reference_id, values = document.update_module_reference.call_args.args
    assert reference_id == reference.id
    assert values["path"] == str(tmp_path)


def test_imported_module_manifest_replaces_stale_same_id(tmp_path: Path) -> None:
    from modules.loader import ModuleRegistry

    owner = SimpleNamespace(module_registry=ModuleRegistry())
    first = ModuleManifest(
        id="su_same_id", name="旧模块", kind="module",
        systems=("windows-x64",), root=tmp_path / "old",
    )
    second = ModuleManifest(
        id="su_same_id", name="新模块", kind="module",
        systems=("windows-x64",), root=tmp_path / "new",
    )

    ModuleReferenceMixin._register_imported_manifest(owner, first)
    ModuleReferenceMixin._register_imported_manifest(owner, second)

    assert owner.module_registry.get("su_same_id") == second


def test_native_group_add_uses_group_kind(monkeypatch) -> None:
    import ui.module_reference_mixin as mixin_module

    created = []

    class AcceptedDialog:
        def __init__(self, reference, parent=None, *, allowed_kinds=None):
            self.reference = reference
            self.allowed_kinds = allowed_kinds
            created.append(self)

        def exec(self):
            return QDialog.DialogCode.Accepted

        def values(self):
            return {"name": "测试静态库", "kind": self.reference.kind, "path": "lib/test.lib"}

    monkeypatch.setattr(mixin_module, "ModuleReferenceDialog", AcceptedDialog)
    document = SimpleNamespace(add_module_reference=Mock())
    owner = SimpleNamespace(
        has_open_project=True,
        document=document,
        _refresh_module_references=Mock(),
    )
    owner.add_module_reference = lambda **kwargs: ModuleReferenceMixin.add_module_reference(owner, **kwargs)

    ModuleReferenceMixin.add_module_reference_for_node(owner, "native_dependency_group", "static_library")

    assert len(created) == 1
    assert created[0].reference.kind == "static_library"
    assert "module_library" not in created[0].allowed_kinds
    document.add_module_reference.assert_called_once_with(
        "测试静态库", "static_library", "lib/test.lib",
        values={"name": "测试静态库", "kind": "static_library", "path": "lib/test.lib"},
    )
    owner._refresh_module_references.assert_called_once_with()

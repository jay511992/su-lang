"""模块引用对话框与主窗口用例的回归测试。"""

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox

from model.ast import Assembly, ModuleReference, Program
from modules.loader import ModuleRegistry
from modules.manifest import ModuleManifest
from state.document import ProjectDocument
from ui.module_reference_mixin import ModuleReferenceMixin
from ui.panels import SupportLibraryPage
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

    page.set_project_state(True, {"sample": True})
    assert page.add_button.text() == "已加入当前项目"

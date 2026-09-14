"""模块引用对话框与主窗口用例的回归测试。"""

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox

from model.ast import Assembly, ModuleReference, Program
from state.document import ProjectDocument
from ui.module_reference_mixin import ModuleReferenceMixin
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

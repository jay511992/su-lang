"""主窗口的模块引用新增、配置、启停与移除流程。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QDialog, QMessageBox

from model.ast import ModuleReference
from ui.project_dialogs import ModuleReferenceDialog

if TYPE_CHECKING:
    from ui.main_window_protocol import MainWindowProtocol


class ModuleReferenceMixin:
    """集中模块引用界面用例，使主窗口只负责动作分发。"""

    def _module_reference(self: MainWindowProtocol, reference_id: str) -> ModuleReference:
        reference = next(
            (item for item in self.document.program.module_references if item.id == reference_id),
            None,
        )
        if reference is None:
            raise KeyError(f"找不到模块引用：{reference_id}")
        return reference

    def _refresh_module_references(self: MainWindowProtocol) -> None:
        self.refresh_project_tree()
        self._update_window_title()

    def configure_module_reference(self: MainWindowProtocol, reference_id: str) -> None:
        reference = self._module_reference(reference_id)
        dialog = ModuleReferenceDialog(reference, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.document.update_module_reference(reference_id, dialog.values())
        except (KeyError, ValueError) as error:
            QMessageBox.critical(self, "配置模块引用失败", str(error))
            return
        self._refresh_module_references()

    def toggle_module_reference(self: MainWindowProtocol, reference_id: str) -> None:
        reference = self._module_reference(reference_id)
        self.document.set_module_reference_enabled(reference_id, not reference.enabled)
        self._refresh_module_references()

    def remove_module_reference(self: MainWindowProtocol, reference_id: str) -> None:
        reference = self._module_reference(reference_id)
        answer = QMessageBox.question(
            self,
            "移除模块引用",
            f"确定移除模块引用“{reference.name}”吗？可通过撤销恢复。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.document.remove_module_reference(reference_id)
        self._refresh_module_references()

    def add_module_reference(self: MainWindowProtocol) -> None:
        if not self.has_open_project:
            return
        dialog = ModuleReferenceDialog(ModuleReference(), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        try:
            self.document.add_module_reference(
                str(values.get("name") or "模块引用"),
                str(values.get("kind") or "project"),
                str(values.get("path") or ""),
                values=values,
            )
        except (KeyError, ValueError) as error:
            QMessageBox.critical(self, "模块引用失败", str(error))
            return
        self._refresh_module_references()

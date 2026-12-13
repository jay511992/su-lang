"""主窗口的模块引用新增、配置、启停与移除流程。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QDialog, QMessageBox

from model.ast import ModuleReference
from model.reference_kinds import (
    MODULE_CATEGORY,
    NATIVE_DEPENDENCY_CATEGORY,
    REFERENCE_CATEGORY,
    SUPPORTED_REFERENCE_KINDS,
    category_label,
    kinds_for_category,
    reference_category,
)
from modules.compatibility import detect_toolchain
from modules.syntax_registry import build_syntax_registry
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
        if hasattr(self, "module_registry"):
            self._refresh_project_syntax_registry()
        self.refresh_project_tree()
        self._update_window_title()

    def _enabled_support_library_ids(self: MainWindowProtocol) -> tuple[str, ...]:
        """返回项目中已启用且具有稳定支持库 ID 的引用。"""
        return tuple(dict.fromkeys(
            reference.module_id
            for reference in self.document.program.module_references
            if reference.enabled and reference.module_id
        ))

    def _refresh_project_syntax_registry(self: MainWindowProtocol) -> None:
        """按项目启用引用重建候选，并同步所有已经打开的代码页。"""
        module_ids = self._enabled_support_library_ids() if self.has_open_project else ()
        self.syntax_registry = build_syntax_registry(self.module_registry, module_ids)
        if hasattr(self, "code_tabs"):
            from ui.table_code_page import TableCodePage

            for index in range(self.code_tabs.count()):
                page = self.code_tabs.widget(index)
                if isinstance(page, TableCodePage) and page.document is self.document:
                    page.set_syntax_registry(self.syntax_registry)
        support_page = getattr(self, "support_library_page", None)
        project_panel = getattr(self, "project_panel", None)
        module_states = {
            reference.module_id: reference.enabled
            for reference in self.document.program.module_references
            if reference.module_id
        }
        if project_panel is not None:
            project_panel.set_support_library_project_state(
                self.has_open_project,
                module_states,
            )
        if support_page is not None:
            support_page.set_project_state(
                self.has_open_project,
                module_states,
            )

    def set_support_library_enabled(
        self: MainWindowProtocol,
        module_id: str,
        enabled: bool,
    ) -> None:
        """按当前项目勾选状态启用或停用支持库，状态随项目清单保存。"""
        if not self.has_open_project:
            return
        references = [
            reference
            for reference in self.document.program.module_references
            if reference.module_id == module_id
        ]
        if enabled and not references:
            self.add_support_library(module_id)
            # 加入失败时复选框已经先收到 Qt 的勾选事件，重新同步可把它恢复为
            # 项目真实状态；加入成功时这里也只是再次刷新当前项目状态。
            self._refresh_project_syntax_registry()
            return
        changed = False
        for reference in references:
            if reference.enabled == enabled:
                continue
            self.document.set_module_reference_enabled(reference.id, enabled)
            changed = True
        if changed:
            self._refresh_module_references()

    def add_support_library(self: MainWindowProtocol, module_id: str) -> None:
        """把支持库及其依赖作为一次事务加入当前项目。"""
        if not self.has_open_project:
            return
        try:
            manifest = self.module_registry.get(module_id)
            if manifest is None:
                raise ValueError(f"找不到支持库：{module_id}")
            manifests = self.module_registry.resolve_dependencies(module_id)
            available_ids = set(self.module_registry.modules)
            issues = [
                f"{item.name}：{message}"
                for item in manifests
                for message in item.diagnostics(available_ids)
            ]
            if issues:
                raise ValueError("支持库清单不完整：\n" + "\n".join(issues))
            configuration = self.document.get_build_configuration()
            toolchain = detect_toolchain(
                configuration.compiler,
                uses_dui=self.document.program.metadata.get("ui_framework") == "dui",
            )
            incompatible = [
                f"{item.name}：{message}"
                for item in manifests
                for message in item.compatibility_issues(
                    configuration.platform,
                    configuration.name,
                    toolchain,
                )
            ]
            if incompatible:
                raise ValueError("支持库与当前构建环境不兼容：\n" + "\n".join(incompatible))
            existing_references = {
                reference.module_id: reference
                for reference in self.document.program.module_references
                if reference.module_id
            }
            references = [
                reference
                for reference in manifest.to_reference_tree(self.module_registry)
                if reference.module_id not in existing_references
            ]
            disabled_references = [
                existing_references[item.id]
                for item in manifests
                if item.id in existing_references and not existing_references[item.id].enabled
            ]
            if not references and not disabled_references:
                self.statusBar().showMessage(f"支持库“{manifest.name}”已在当前项目中", 3000)
                return
            self.document.add_module_references(
                references,
                enable_reference_ids=(
                    reference.id for reference in disabled_references
                ),
            )
        except (KeyError, OSError, ValueError) as error:
            QMessageBox.critical(self, "添加支持库失败", str(error))
            return
        self._refresh_module_references()
        changed_names = [
            *(reference.name for reference in references),
            *(reference.name for reference in disabled_references),
        ]
        self.output_message(
            "已加入支持库：" + "、".join(changed_names)
        )
        self.statusBar().showMessage(f"已加入支持库“{manifest.name}”", 3000)

    def configure_module_reference(self: MainWindowProtocol, reference_id: str) -> None:
        reference = self._module_reference(reference_id)
        category = reference_category(reference.kind, reference.module_id)
        allowed_kinds = kinds_for_category(category)
        if reference.kind not in allowed_kinds:
            allowed_kinds = (*allowed_kinds, reference.kind)
        dialog = ModuleReferenceDialog(reference, self, allowed_kinds=allowed_kinds)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.document.update_module_reference(reference_id, dialog.values())
        except (KeyError, ValueError) as error:
            QMessageBox.critical(self, f"配置{category_label(category)}失败", str(error))
            return
        self._refresh_module_references()

    def toggle_module_reference(self: MainWindowProtocol, reference_id: str) -> None:
        reference = self._module_reference(reference_id)
        self.document.set_module_reference_enabled(reference_id, not reference.enabled)
        self._refresh_module_references()

    def remove_module_reference(self: MainWindowProtocol, reference_id: str) -> None:
        reference = self._module_reference(reference_id)
        label = category_label(reference_category(reference.kind))
        answer = QMessageBox.question(
            self,
            f"移除{label}",
            f"确定移除{label}“{reference.name}”吗？可通过撤销恢复。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.document.remove_module_reference(reference_id)
        self._refresh_module_references()

    def add_module_reference_for_node(
        self: MainWindowProtocol,
        kind: str,
        node_id: str,
    ) -> None:
        """按项目树分类打开对应的新建对话框。"""
        categories = {
            "references_root": REFERENCE_CATEGORY,
            "reference_group": REFERENCE_CATEGORY,
            "modules_root": MODULE_CATEGORY,
            "module_group": MODULE_CATEGORY,
            "native_dependencies_root": NATIVE_DEPENDENCY_CATEGORY,
            "native_dependency_group": NATIVE_DEPENDENCY_CATEGORY,
        }
        category = categories.get(kind)
        preferred_kind = node_id if kind.endswith("_group") else ""
        self.add_module_reference(category=category, preferred_kind=preferred_kind)

    def add_module_reference(
        self: MainWindowProtocol,
        category: str | None = None,
        preferred_kind: str = "",
    ) -> None:
        if not self.has_open_project:
            return
        allowed_kinds = (
            kinds_for_category(category)
            if category is not None
            else tuple(sorted(SUPPORTED_REFERENCE_KINDS))
        )
        initial_kind = (
            preferred_kind
            if preferred_kind in allowed_kinds
            else "project" if category is None and "project" in allowed_kinds else allowed_kinds[0]
        )
        reference = ModuleReference(kind=initial_kind)
        dialog = ModuleReferenceDialog(reference, self, allowed_kinds=allowed_kinds)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        label = category_label(category) if category is not None else "项目依赖"
        try:
            self.document.add_module_reference(
                str(values.get("name") or label),
                str(values.get("kind") or initial_kind),
                str(values.get("path") or ""),
                values=values,
            )
        except (KeyError, ValueError) as error:
            QMessageBox.critical(self, f"添加{label}失败", str(error))
            return
        self._refresh_module_references()

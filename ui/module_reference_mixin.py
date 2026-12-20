"""主窗口的模块引用新增、配置、启停与移除流程。"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox

from model import project_metadata
from model.ast import ModuleReference
from model.reference_kinds import (
    MODULE_CATEGORY,
    NATIVE_DEPENDENCY_CATEGORY,
    REFERENCE_CATEGORY,
    SUPPORT_LIBRARY_CATEGORY,
    SUPPORTED_REFERENCE_KINDS,
    category_label,
    kinds_for_category,
    reference_category,
)
from modules.compatibility import detect_toolchain
from modules.manifest import ModuleManifest
from modules.syntax_registry import build_syntax_registry
from storage.atomic_file import atomic_write_text
from ui.project_dialogs import ModuleManifestEditorDialog, ModuleReferenceDialog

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
            from ui.dll_declaration_page import DllDeclarationPage
            from ui.table_code_page import TableCodePage

            for index in range(self.code_tabs.count()):
                page = self.code_tabs.widget(index)
                if isinstance(page, (TableCodePage, DllDeclarationPage)) and page.document is self.document:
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

    def add_support_library(self: MainWindowProtocol, module_id: str, *, defer_refresh: bool = False) -> None:
        """把支持库及其依赖作为一次事务加入当前项目。"""
        if not self.has_open_project:
            return
        try:
            manifest = self.module_registry.get(module_id)
            if manifest is None:
                raise ValueError(f"找不到支持库：{module_id}")
            manifests = self.module_registry.resolve_dependencies(module_id)
            framework = project_metadata.ui_framework(self.document.program.metadata)
            for item in manifests:
                if item.is_component_library and framework != ("win32" if item.is_win32_component else "dui"):
                    raise ValueError(f"{item.name} 与当前项目的界面框架不匹配")
            available_ids = set(self.module_registry.modules)
            issues = [
                f"{item.name}：{message}"
                for item in manifests
                for message in item.diagnostics(available_ids)
            ]
            if issues:
                raise ValueError("支持库清单不完整：\n" + "\n".join(issues))
            configuration = self._effective_build_configuration()
            toolchain = detect_toolchain(
                configuration.compiler,
                uses_dui=project_metadata.ui_framework(self.document.program.metadata) == "dui",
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
                existing = existing_references.get(manifest.id)
                changed = (
                    self._synchronize_existing_reference(existing, manifest)
                    if existing is not None
                    else False
                )
                if changed:
                    self._refresh_module_references()
                    self.statusBar().showMessage(
                        f"支持库“{manifest.name}”的引用路径已更新", 3000
                    )
                else:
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
        if defer_refresh:
            # 放置组件先完成文档事务，随后在释放事件返回后更新其他标签的语法。
            document = self.document
            QTimer.singleShot(0, lambda: self._refresh_module_references() if self.document is document else None)
        else:
            self._refresh_module_references()
        changed_names = [
            *(reference.name for reference in references),
            *(reference.name for reference in disabled_references),
        ]
        self.output_message(
            "已加入支持库：" + "、".join(changed_names)
        )
        self.statusBar().showMessage(f"已加入支持库“{manifest.name}”", 3000)

    def _synchronize_existing_reference(
        self: MainWindowProtocol,
        reference: ModuleReference,
        manifest: ModuleManifest,
    ) -> bool:
        """重导入或重新发现同一模块时，把项目引用刷新到最新清单路径。"""
        replacement = manifest.to_reference()
        values = {
            field_name: getattr(replacement, field_name)
            for field_name in (
                "kind", "path", "include_dirs", "library_dirs", "libraries",
                "compile_definitions", "headers", "sources", "runtime_files",
                "module_id", "module_version", "module_api_version",
                "module_ide_version", "module_manifest_version", "module_abi",
                "module_capabilities", "module_systems", "module_toolchains",
                "module_configurations", "module_component_mode",
                "module_component_runtime", "module_component_entry",
            )
            if getattr(reference, field_name, None) != getattr(replacement, field_name)
        }
        if not values:
            return False
        self.document.update_module_reference(reference.id, values)
        return True

    def _register_imported_manifest(
        self: MainWindowProtocol,
        manifest: ModuleManifest,
    ) -> None:
        """导入的清单替换同 ID 的旧注册，避免继续引用已移动的模块。"""
        existing = self.module_registry.get(manifest.id)
        if existing is None:
            self.module_registry.register(manifest)
            return
        if existing == manifest:
            return
        # 同一模块重新构建后清单内容会变化；显式导入必须以用户选中的
        # .sulib 为准，不能继续复用内存里的旧清单。
        self.module_registry.unregister(manifest.id)
        self.module_registry.register(manifest)

    def import_sulang_module(
        self: MainWindowProtocol,
        category: str | None = None,
    ) -> None:
        """从 .sulib 清单导入速语言模块或 C++ 支持库。"""
        if not self.has_open_project:
            return
        target = "支持库" if category == SUPPORT_LIBRARY_CATEGORY else "SuLang 模块"
        file_name, _ = QFileDialog.getOpenFileName(
            self,
            f"导入{target}",
            str(self.current_file.parent if self.current_file else ""),
            "SuLang 模块 (*.sulib *.sumod);;所有文件 (*.*)",
        )
        if not file_name:
            return
        try:
            manifest = ModuleManifest.load(file_name)
            if category == SUPPORT_LIBRARY_CATEGORY and manifest.kind == "module":
                raise ValueError("这是速语言模块，请从“模块引用表”导入。")
            if category == MODULE_CATEGORY and manifest.kind != "module":
                raise ValueError("这是 C++ 支持库，请从“支持库引用”导入。")
            self._register_imported_manifest(manifest)
        except (KeyError, OSError, TypeError, ValueError) as error:
            QMessageBox.critical(self, f"导入{target}失败", str(error))
            return
        self.add_support_library(manifest.id)

    def import_support_library(self: MainWindowProtocol) -> None:
        """只允许从支持库分类导入 C++ 封装的 .sulib。"""
        self.import_sulang_module(SUPPORT_LIBRARY_CATEGORY)

    def _module_manifest_path(self: MainWindowProtocol, module_id: str) -> Path | None:
        manifest = self.module_registry.get(module_id)
        if manifest is None:
            return None
        root = Path(manifest.root)
        preferred = root / f"{module_id}.sulib"
        if preferred.is_file():
            return preferred
        return next(iter(sorted(root.glob("*.sulib"))), None)

    def edit_sulang_module(self: MainWindowProtocol, module_id: str) -> None:
        """在 IDE 内直接编辑模块清单，保存前校验 JSON 与模块 ID。"""
        path = self._module_manifest_path(module_id)
        if path is None:
            QMessageBox.warning(self, "编辑模块", "找不到模块清单文件。")
            return
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as error:
            QMessageBox.critical(self, "读取模块清单失败", str(error))
            return
        dialog = ModuleManifestEditorDialog(path, text, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        edited_text = dialog.text()
        if not edited_text.strip():
            QMessageBox.warning(self, "编辑模块", "模块清单不能为空。")
            return
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", suffix=".sulib", dir=path.parent,
                delete=False,
            ) as handle:
                handle.write(edited_text)
                temporary = Path(handle.name)
            edited = ModuleManifest.load(temporary)
            if edited.id != module_id:
                raise ValueError("模块 ID 不能修改，否则现有引用会失效。")
            atomic_write_text(path, edited_text if edited_text.endswith("\n") else f"{edited_text}\n")
        except (OSError, TypeError, ValueError) as error:
            QMessageBox.critical(self, "保存模块清单失败", str(error))
            return
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        self._reload_support_library_registry(self.current_file.parent if self.current_file else None)
        self._refresh_project_syntax_registry()
        self._show_support_library(module_id)
        self.statusBar().showMessage("模块清单已保存，重新构建后生效", 4000)

    def open_sulang_module_directory(self: MainWindowProtocol, module_id: str) -> None:
        """在系统文件管理器中定位模块目录，便于查看头文件、库和 DLL。"""
        manifest = self.module_registry.get(module_id)
        if manifest is None or not Path(manifest.root).is_dir():
            QMessageBox.warning(self, "打开模块目录", "模块目录不存在。")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(manifest.root))))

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
        label = category_label(reference_category(reference.kind, reference.module_id))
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
            "support_libraries_root": SUPPORT_LIBRARY_CATEGORY,
            "support_library_group": SUPPORT_LIBRARY_CATEGORY,
            "native_dependencies_root": NATIVE_DEPENDENCY_CATEGORY,
            "native_dependency_group": NATIVE_DEPENDENCY_CATEGORY,
        }
        category = categories.get(kind)
        preferred_kind = node_id if kind.endswith("_group") else ""
        if kind == "native_dependency_group" and preferred_kind == "project":
            category = REFERENCE_CATEGORY
        self.add_module_reference(category=category, preferred_kind=preferred_kind)

    def add_module_reference(
        self: MainWindowProtocol,
        category: str | None = None,
        preferred_kind: str = "",
    ) -> None:
        if not self.has_open_project:
            return
        # SuLang 模块和支持库都由 .sulib 清单生成完整构建字段；普通
        # “路径+链接库”对话框无法绑定 module_id，会产生无法解析的空引用。
        if category in {MODULE_CATEGORY, SUPPORT_LIBRARY_CATEGORY}:
            self.import_sulang_module(category)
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

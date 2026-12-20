"""主窗口的项目创建、打开、恢复、保存与关闭前持久化流程。"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog, QMessageBox

from compiler.environment import ide_application_root
from model import project_metadata
from model.project_templates import create_project, template_by_id
from modules.compatibility import detect_toolchain
from modules.reference_sync import (
    discover_reference_manifests,
    initialize_default_support_libraries,
    synchronize_module_references,
)
from project_formats import PROJECT_SUFFIX, SOURCE_SUFFIX, project_path
from services.e_module_import import EModuleImportError
from services.e_module_import import import_e_module as import_e_module_file
from services.e_project_import import (
    E_PROJECT_TEMPLATE_ID,
    EProjectImportError,
    import_e_project,
)
from state.document import ProjectDocument
from storage.project_staging import staged_new_project
from ui.constant_table_page import ConstantTablePage
from ui.dll_declaration_page import DllDeclarationPage
from ui.form_designer import FormDesignerPage
from ui.project_template_dialog import ProjectTemplateDialog, project_target_error
from ui.recovery_inputs import pending_edits
from ui.resource_editor import ResourceEditorPage
from ui.table_code_page import TableCodePage

if TYPE_CHECKING:
    from ui.main_window_protocol import MainWindowProtocol


class ProjectLifecycleMixin:
    """项目生命周期相关界面用例，保持主窗口只负责控件编排。"""

    _module_registry_bootstrap_root: Path | None

    def _reload_support_library_registry(
        self: MainWindowProtocol,
        project_root: Path | None,
    ) -> None:
        """按当前项目重新发现支持库，避免跨项目保留私有清单。"""
        directories = self.module_loader.default_directories(
            project_root=project_root,
            application_root=ide_application_root(),
        )
        normalized_directories = tuple(path.resolve() for path in directories if path.is_dir())
        # 文件关联启动时主窗口已经按同一个项目目录完成过一次发现；复用这次
        # 结果，避免窗口刚创建就同步扫描、解析全部支持库两遍。
        framework = project_metadata.ui_framework(self.document.program.metadata) if hasattr(self, "document") else ""
        bootstrap_root = getattr(self, "_module_registry_bootstrap_root", None)
        if (
            bootstrap_root is not None
            and self.module_registry.ui_framework == framework
            and project_root is not None
            and Path(project_root).resolve() == bootstrap_root
            and getattr(self, "_module_registry_directories", ()) == normalized_directories
        ):
            self._module_registry_bootstrap_root = None
        else:
            self.module_registry = self.module_loader.discover(normalized_directories, ui_framework=framework)
            self._module_registry_directories = normalized_directories
        # 模块可以放在任意目录，只通过项目引用记录路径；发现全局目录后
        # 再把引用清单注册进来，保证重新打开项目时仍能查看和参与构建。
        if project_root is not None and hasattr(self, "document"):
            referenced, _diagnostics = discover_reference_manifests(
                self.document.program, project_root,
            )
            for manifest in referenced.values():
                if manifest.id in self.module_registry.modules:
                    continue
                try:
                    self.module_registry.register(manifest)
                except (OSError, ValueError) as error:
                    self.module_registry.diagnostics.append(str(error))
        if hasattr(self, "support_library_page"):
            self.support_library_page.registry = self.module_registry
        if hasattr(self, "project_panel"):
            self.project_panel.set_support_libraries(
                self.module_registry.modules.values(),
                component_catalog=self.module_registry.component_catalog(),
            )
        if hasattr(self, "code_tabs"):
            from ui.form_designer import FormDesignerPage

            for index in range(self.code_tabs.count()):
                page = self.code_tabs.widget(index)
                if isinstance(page, FormDesignerPage):
                    page.reload_components()

    def _support_library_diagnostics(self: MainWindowProtocol) -> list[str]:
        """汇总发现诊断以及项目引用和当前清单不一致的问题。

        非关键诊断（如支持库目录不存在）不显示到错误面板，避免打开项目时
        输出大量无关信息。
        """
        messages = [
            message for message in self.module_registry.diagnostics
            if not message.startswith("支持库目录不存在")
        ]
        configuration = self._effective_build_configuration()
        toolchain = detect_toolchain(
            configuration.compiler,
            uses_dui=project_metadata.ui_framework(self.document.program.metadata) == "dui",
        )
        for reference in self.document.program.module_references:
            if not reference.module_id:
                continue
            manifest = self.module_registry.get(reference.module_id)
            if manifest is None:
                messages.append(
                    f"项目引用的支持库不存在：{reference.module_id}"
                )
                continue
            if reference.module_version and reference.module_version != manifest.version:
                messages.append(
                    f"支持库 {reference.module_id} 版本不一致："
                    f"项目为 {reference.module_version}，当前为 {manifest.version}"
                )
            if reference.enabled:
                messages.extend(
                    f"支持库 {reference.module_id}：{message}"
                    for message in manifest.compatibility_issues(
                        configuration.platform,
                        configuration.name,
                        toolchain,
                    )
                )
        return messages

    def _autosave_document(self: MainWindowProtocol) -> None:
        if not self.has_open_project or self.document.path is None:
            return
        try:
            self.project_service.autosave(self.document, pending_edits(self.code_tabs, self.property_panel))
        except (OSError, ValueError) as error:
            self.statusBar().showMessage(f"自动保存失败：{error}", 5000)

    def open_project_path(self: MainWindowProtocol, file_name: str) -> bool:
        path = Path(file_name)
        if not path.exists():
            QMessageBox.warning(self, "项目不存在", f"找不到项目文件：{path}")
            return False
        if self._execution_active() or not self._confirm_discard_or_save():
            return False
        return self._load_project_path(path)

    def _load_project_path(self: MainWindowProtocol, path: Path) -> bool:
        """打开已确认存在的项目，并处理恢复草稿和界面激活。"""
        try:
            document = self.project_service.open(path)
            candidates = document.recovery_candidates()
            selected = candidates[0] if candidates else None
            if len(candidates) > 1:
                labels = [
                    f"{datetime.fromtimestamp(item.modified_ns / 1e9, timezone.utc).astimezone():%Y-%m-%d %H:%M:%S}  {item.path.name}"
                    for item in candidates
                ]
                label, accepted = QInputDialog.getItem(
                    self, "选择恢复版本", "按保存时间排列。取消可直接打开磁盘版本并保留所有草稿。",
                    labels, 0, False,
                )
                selected = candidates[labels.index(label)] if accepted else None
            if selected:
                answer = QMessageBox.question(
                    self,
                    "发现自动保存草稿",
                    f"是否恢复此草稿？选择“否”会删除此版本，取消则保留草稿并打开磁盘版本。\n{selected.path}",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Yes,
                )
                if answer == QMessageBox.StandardButton.Yes:
                    if self.project_service.recover(document, selected):
                        self.statusBar().showMessage("已恢复自动保存草稿，请保存项目", 5000)
                elif answer == QMessageBox.StandardButton.No:
                    self.project_service.discard_recovery(document, selected)
            self._activate_project_document(document, recent_path=path, discover_root=path.parent)
            if document.recovered_inputs:
                notice = QMessageBox(self)
                notice.setIcon(QMessageBox.Icon.Warning)
                notice.setWindowTitle("恢复未提交的输入")
                notice.setText("部分表格、正文、窗体属性或调用参数输入未能合并。请展开详细信息，复制原文后再保存项目。")
                # 长正文放入可滚动的纯文本区，避免代码中的标签被解释成富文本。
                notice.setDetailedText("\n\n".join(document.recovered_inputs))
                notice.exec()
            self.output_message(f"已打开：{path}")
            if document.load_diagnostics:
                self.show_output_tab("错误列表")
            return True
        except (OSError, ValueError) as error:
            QMessageBox.critical(self, "打开失败", str(error))
            return False

    def _activate_project_document(
        self: MainWindowProtocol,
        document: ProjectDocument,
        *,
        recent_path: Path | None = None,
        discover_root: Path | None = None,
    ) -> None:
        """每个 IDE 窗口只保留一个项目，替换文档并重建标签页及项目树。"""
        self._launch_debug_after_config = False
        self._clear_pending_debug()
        previous_document = self.document
        self.document = document
        self.current_file = document.path
        self._restore_workspace_panels()
        self._close_all_tabs_without_prompt()
        self._reload_support_library_registry(discover_root)
        initialized, default_references = initialize_default_support_libraries(
            self.document.program,
            self.module_registry,
        )
        self.document.replace_program(initialized, "初始化默认支持库")
        synchronized, reference_changes = synchronize_module_references(
            self.document.program,
            self.module_registry.modules,
        )
        if reference_changes:
            self.document.replace_program(synchronized, "同步支持库清单")
        self._refresh_project_syntax_registry()
        diagnostics = [
            *(f"[代码] {message}" for message in document.load_diagnostics),
            *(f"[支持库] {message.removeprefix('支持库 ')}" for message in self._support_library_diagnostics()),
        ]
        self.output_panel.errors.clear()
        if diagnostics:
            self.output_panel.errors.appendPlainText(
                "项目已打开，请检查以下提示："
            )
            self.output_panel.errors.appendPlainText("\n".join(diagnostics))
            self.show_output_tab("错误列表")
        if reference_changes:
            self.output_message(
                "[支持库] 已同步当前清单：" + "、".join(reference_changes)
            )
        if default_references:
            self.output_message(
                "[支持库] 已加入项目默认支持库：" + "、".join(default_references)
            )
        self.refresh_project_tree()
        if not self._restore_workspace_session():
            program = self.document.program
            first_file = next(iter(program.code_files), None)
            if program.forms and (first_file is None or first_file.file_kind != "code"):
                self.open_form_designer(program.forms[0].id)
            elif first_file:
                # 小文件继续一次性展示全部函数；大型代码文件只先创建当前
                # 函数块，其他函数在滚动、导航或显式打开文件时按需创建。
                # 每个正文编辑器都会初始化文档、高亮器、补全模型和流程布局，
                # 启动时批量创建会把项目加载放大为 O(函数数) 的同步 UI 工作。
                assembly = next(
                    (
                        item
                        for item in self.document.program.assemblies
                        if item.id in first_file.assembly_ids
                    ),
                    None,
                )
                show_all = bool(assembly is None or len(assembly.subroutines) <= 12)
                self.open_code_file(first_file.id, show_all=show_all)
            else:
                self.on_code_tab_changed(-1)
        if recent_path is not None:
            self.recent_projects.add(recent_path)
            self.startup_page.refresh()
        self._update_window_title()
        if previous_document is not None and previous_document.path != document.path:
            previous_document.discard_owned_draft()

    def new_project(self: MainWindowProtocol) -> None:
        self.new_project_from_template()

    def new_project_from_template(self: MainWindowProtocol, dialog_parent=None) -> bool:
        if self._execution_active():
            return False
        dialog = ProjectTemplateDialog(dialog_parent or self)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return False
            values = dialog.values()
            template_id, name = values[:2]
            location = Path(values[2]).expanduser().resolve() if len(values) > 2 else None
            source = values[3] if len(values) > 3 else ""
            project_file = location / name / f"{name}{PROJECT_SUFFIX}" if location is not None else None
            target_error = project_target_error(location, name) if location is not None else None
            if target_error is not None:
                QMessageBox.warning(self, "新建项目", target_error)
                return False
            if not self._confirm_discard_or_save():
                return False
            warnings: list[str] = []
            if template_id == E_PROJECT_TEMPLATE_ID:
                if project_file is None:
                    raise ValueError("从易项目创建需要指定项目保存位置")
                with staged_new_project(project_file) as staged:
                    from model.window_form import isolated_component_definitions
                    from modules.loader import ModuleLoader

                    # 易项目窗体仍按 DUI 语义导入，不改变当前项目的组件注册表。
                    with isolated_component_definitions():
                        ModuleLoader().discover([ide_application_root() / "lib"], ui_framework="dui")
                        imported = import_e_project(source, staged.parent, name)
                    program, _ = initialize_default_support_libraries(imported.program, self.module_registry)
                    self.project_service.save(self.project_service.create(program), staged)
                    # 发布前验证分文件源码可以完整重开。
                    self.project_service.open(staged)
                document = self.project_service.open(project_file)
                warnings = imported.warnings
                template_name = "从易项目创建"
            else:
                program = create_project(template_id, name)
                program, _ = initialize_default_support_libraries(program, self.module_registry)
                template_name = template_by_id(template_id).name
                document = self.project_service.create(program)
                if project_file is not None:
                    self.project_service.save(document, project_file)
            self._activate_project_document(
                document,
                recent_path=project_file,
                discover_root=project_file.parent if project_file is not None else None,
            )
            self.output_message(f"已新建项目：{name}（{template_name}）")
            if warnings:
                self.output_panel.errors.appendPlainText(
                    "易项目导入提示：\n" + "\n".join(f"· {line}" for line in warnings)
                )
                self.show_output_tab("错误列表")
            return True
        except (OSError, ValueError, EProjectImportError) as error:
            QMessageBox.warning(self, "新建项目失败", str(error))
            return False
        finally:
            dialog.deleteLater()

    def import_e_module(self: MainWindowProtocol) -> bool:
        """解包易模块并把代码并入当前项目，同时在模块引用表登记。"""
        if self._execution_active():
            return False
        if self.document is None or self.current_file is None:
            QMessageBox.warning(self, "导入易模块", "请先保存当前项目，再导入易模块。")
            return False
        file_name, _ = QFileDialog.getOpenFileName(
            self,
            "从易模块解包并引用",
            "",
            "易模块/易工程 (*.ec *.e);;所有文件 (*.*)",
        )
        if not file_name:
            return False
        root = self._project_root().resolve()
        try:
            self.sync_all_pages(validate=False)
            result = import_e_module_file(file_name, self.document.program, root)
            self.document.publish_module_sources(root, result.files)
            self.document.replace_program(
                result.program,
                f"导入易模块：{result.module_name}",
            )
            self.refresh_project_tree()
            if result.code_file_ids:
                self.open_code_file(result.code_file_ids[0])
            self.output_message(
                f"已导入易模块：{result.module_name}（{result.directory}）"
            )
            if result.warnings:
                self.output_panel.errors.appendPlainText(
                    "易模块导入提示：\n"
                    + "\n".join(f"· {line}" for line in result.warnings)
                )
                self.show_output_tab("错误列表")
            return True
        except (OSError, ValueError, EProjectImportError, EModuleImportError) as error:
            QMessageBox.warning(self, "导入易模块失败", str(error))
            return False

    def open_project(self: MainWindowProtocol) -> None:
        if self._execution_active():
            return
        file_name, _ = QFileDialog.getOpenFileName(
            self,
            "打开项目或源码",
            "",
            "SuLang 项目/源码 (*.suproj *.su);;所有文件 (*.*)",
        )
        if file_name:
            self.open_project_path(file_name)

    def save_project(self: MainWindowProtocol) -> bool:
        if not self.has_open_project:
            return False
        if self.current_file is None:
            return self.save_as_project()
        return self._save_to(self.current_file)

    def save_as_project(self: MainWindowProtocol) -> bool:
        if not self.has_open_project:
            return False
        file_name, _ = QFileDialog.getSaveFileName(
            self,
            "保存项目",
            f"项目{PROJECT_SUFFIX}",
            "SuLang 项目 (*.suproj);;所有文件 (*.*)",
        )
        if file_name:
            return self._save_to(project_path(file_name))
        return False

    def _save_to(
        self: MainWindowProtocol,
        path: Path,
        *,
        validate: bool = True,
        sync_pages: bool = True,
    ) -> bool:
        if not self.has_open_project:
            return False
        try:
            self._capture_workspace_session()
            if sync_pages:
                self.sync_all_pages(validate=validate)
            saved = self.document.save(path, validate=validate)
            previous_root = self.current_file.parent if self.current_file is not None else None
            self.current_file = saved
            if previous_root != saved.parent:
                self._reload_support_library_registry(saved.parent)
                self._refresh_project_syntax_registry()
            self.recent_projects.add(saved)
            self.startup_page.refresh()
            for index in range(self.code_tabs.count()):
                page = self.code_tabs.widget(index)
                if isinstance(page, TableCodePage):
                    page.mark_saved()
            self._update_tab_titles()
            self._update_window_title()
            self.output_message(f"项目已保存：{saved}")
            self.statusBar().showMessage("项目已保存")
            return True
        except (OSError, ValueError, KeyError) as error:
            QMessageBox.critical(self, "保存失败", str(error))
            return False

    def save_source_file(self: MainWindowProtocol) -> None:
        if not self.has_open_project:
            return
        try:
            self.sync_all_pages()
        except (KeyError, ValueError) as error:
            QMessageBox.critical(self, "导出源码失败", str(error))
            return
        file_name, _ = QFileDialog.getSaveFileName(
            self,
            "保存源码",
            f"项目{SOURCE_SUFFIX}",
            "SuLang 源码 (*.su);;所有文件 (*.*)",
        )
        if file_name:
            try:
                saved = self.document.save_source(file_name)
                self.output_message(f"源码已保存：{saved}")
            except (OSError, ValueError) as error:
                QMessageBox.critical(self, "保存源码失败", str(error))

    def _confirm_discard_or_save(self: MainWindowProtocol) -> bool:
        if not self.has_open_project:
            return True
        has_pending = any(
            isinstance((page := self.code_tabs.widget(index)), (TableCodePage, ConstantTablePage, DllDeclarationPage))
            and page.has_pending
            for index in range(self.code_tabs.count())
        )
        if not self.document.dirty and not has_pending:
            if self.current_file is not None:
                self._capture_workspace_session()
                if self.document.dirty:
                    return self._save_to(self.current_file, validate=False, sync_pages=False)
            return True
        result = QMessageBox.question(
            self,
            "未保存修改",
            "项目有未保存修改，是否保存？",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
        )
        if result == QMessageBox.StandardButton.Cancel:
            return False
        if result == QMessageBox.StandardButton.Save:
            # 项目切换属于关闭流程，允许保留尚未通过校验的编辑草稿。
            if self.current_file is not None:
                return self._save_to(self.current_file, validate=False)
            if self.document.dirty or has_pending:
                return self.save_as_project()
        return True

    def _save_on_close(self: MainWindowProtocol) -> bool:
        """窗口退出前持久化编辑器修改，失败时阻止关闭。"""
        if not self.has_open_project:
            return True
        try:
            if self.current_file is not None:
                self._capture_workspace_session()
            self.sync_all_pages(validate=False)
            if self.current_file is not None and (self.document.dirty or any(
                isinstance((page := self.code_tabs.widget(index)), (TableCodePage, ConstantTablePage, DllDeclarationPage))
                and page.has_pending
                for index in range(self.code_tabs.count())
            )):
                return self._save_to(self.current_file, validate=False)
            if self.current_file is None and self.document.dirty:
                # 无路径项目无法生成恢复副本，必须显式选择保存位置后才能安全退出。
                return self.save_as_project()
            return True
        except (OSError, ValueError, KeyError) as error:
            QMessageBox.critical(self, "自动保存失败", str(error))
            return False

    def _capture_workspace_session(self: MainWindowProtocol) -> None:
        """只保存内容区标签顺序和当前页，不保存项目树展开状态。"""
        if not self.has_open_project:
            return
        tabs: list[dict[str, str]] = []
        current = self.code_tabs.currentWidget() if hasattr(self.code_tabs, "currentWidget") else None
        active: dict[str, str] | None = None
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            item: dict[str, str] | None = None
            if isinstance(page, TableCodePage) and page.document is self.document:
                item = {"kind": "code_file", "id": page.code_file_id, "mode": page.mode}
            elif isinstance(page, FormDesignerPage) and page.document is self.document:
                item = {"kind": "form", "id": page.form_id}
            elif isinstance(page, ResourceEditorPage) and page.document is self.document:
                item = {"kind": "resources", "id": self.document.program.id}
            elif isinstance(page, DllDeclarationPage) and page.document is self.document:
                item = {"kind": "dll_commands", "id": self.document.program.id}
            if item is None:
                continue
            tabs.append(item)
            if page is current:
                active = dict(item)
        session: dict[str, object] = {"tabs": tabs, "active": active}
        self.document.set_workspace_session(session)

    def _restore_workspace_session(self: MainWindowProtocol) -> bool:
        """按项目清单恢复内容区页面；旧项目没有会话时返回 False。"""
        session = self.document.program.metadata.get("workspace_session")
        if not isinstance(session, dict) or not isinstance(session.get("tabs"), list):
            return False
        opened = False
        for item in session["tabs"]:
            if not isinstance(item, dict):
                continue
            kind, node_id = str(item.get("kind", "")), str(item.get("id", ""))
            if kind == "code_file" and self.document.program.find_code_file(node_id) is not None:
                self.open_code_file(node_id, show_all=True)
                page = self.code_tabs.currentWidget()
                mode = str(item.get("mode", ""))
                if isinstance(page, TableCodePage) and mode:
                    page.set_mode(mode)
                opened = True
            elif kind == "form" and self.document.program.find_form(node_id) is not None:
                self.open_form_designer(node_id)
                opened = True
            elif kind == "resources":
                self.open_resource_editor()
                opened = True
            elif kind == "dll_commands":
                self.open_dll_declarations()
                opened = True
        active = session.get("active")
        if isinstance(active, dict):
            kind, node_id = str(active.get("kind", "")), str(active.get("id", ""))
            if kind == "code_file":
                self.open_code_file(node_id, show_all=True)
                page = self.code_tabs.currentWidget()
                mode = str(active.get("mode", ""))
                if isinstance(page, TableCodePage) and mode:
                    page.set_mode(mode)
            elif kind == "form":
                self.open_form_designer(node_id)
            elif kind == "resources":
                self.open_resource_editor()
            elif kind == "dll_commands":
                self.open_dll_declarations()
        return opened

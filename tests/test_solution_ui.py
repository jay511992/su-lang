from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSize, Qt
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox

from app import MainWindow
from model import CppEmbed, ModuleReference
from state.document import ProjectDocument
from tests.test_solution_tree import make_solution_program
from ui.panels import NODE_ROLE, walk_tree


class SolutionUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])
        cls.application.setStyle("Fusion")

    def setUp(self):
        self.window = MainWindow()
        self.window.document = ProjectDocument.create_default()
        self.window.refresh_project_tree()
        self.window.open_code_file(self.window.document.program.code_files[0].id)
        self.window.show()
        self.application.processEvents()

    def tearDown(self):
        self.window._close_all_tabs_without_prompt()
        self.window.document.dirty = False
        self.window.close()
        self.window.deleteLater()
        self.application.processEvents()

    def test_vs_style_menus_toolbars_and_solution_groups(self):
        menu_titles = [menu.title() for menu in self.window.menuBar().findChildren(QMenu)]
        self.assertTrue(any("文件" in title for title in menu_titles))
        self.assertTrue(any("项目" in title for title in menu_titles))
        self.assertTrue(any("构建" in title for title in menu_titles))
        self.assertIs(self.window.findChild(type(self.window.toolbar), "MainToolbar"), self.window.toolbar)
        self.assertIs(self.window.findChild(type(self.window.toolbar), "DebugToolbar"), self.window.debug_toolbar)
        self.assertIsNone(self.window.findChild(type(self.window.toolbar), "BuildToolbar"))
        self.assertIn(self.window.build_action, self.window.toolbar.actions())
        self.assertIn(self.window.run_action, self.window.debug_toolbar.actions())
        kinds = {item.data(0, NODE_ROLE)[0] for item in walk_tree(self.window.project_tree) if item.data(0, NODE_ROLE)}
        self.assertTrue({"sources_root", "references_root", "generated_root", "build_root"}.issubset(kinds))
        self.assertNotIn("cpp_root", kinds)

    def test_solution_tree_keeps_cpp_embed_source_only(self):
        document = ProjectDocument.create_default()
        code_file_id = document.program.code_files[0].id
        reference_id = document.add_module_reference("基础模块")
        document.add_cpp_embed(code_file_id, "NativeCode", "int value = 1;")
        self.window._close_all_tabs_without_prompt()
        self.window.document = document
        self.window.refresh_project_tree()
        nodes = {
            item.data(0, NODE_ROLE)
            for item in walk_tree(self.window.project_tree)
            if item.data(0, NODE_ROLE)
        }
        self.assertIn(("module_reference", reference_id), nodes)
        self.assertNotIn("cpp_embeds", {kind for kind, _node_id in nodes})
        self.assertNotIn("cpp_embed", {kind for kind, _node_id in nodes})
        self.window.property_panel.show_node(document.program, "module_reference", reference_id)
        self.assertEqual(self.window.property_panel.title.text(), "模块引用")
        self.window.property_panel.show_node(document.program, "code_file", code_file_id)
        self.assertEqual(self.window.property_panel.title.text(), "代码文件")

    def context_action_texts(self, kind, node_id):
        menu = self.window.project_panel.build_context_menu(self.node(kind, node_id))
        return [action.text() for action in menu.actions() if not action.isSeparator()]

    def trigger_context_action(self, kind, node_id, text):
        menu = self.window.project_panel.build_context_menu(self.node(kind, node_id))
        action = next(action for action in menu.actions() if action.text() == text)
        action.trigger()
        self.application.processEvents()

    def test_context_menus_are_type_specific_and_right_click_is_non_navigating(self):
        program = self.install_solution()
        file_id = program.code_files[0].id
        routine_id = program.assemblies[0].subroutines[0].id
        reference_id = program.module_references[0].id
        self.assertEqual(self.window.code_tabs.count(), 0)
        file_actions = self.context_action_texts("code_file", file_id)
        self.assertIn("打开代码文件", file_actions)
        self.assertIn("重命名…", file_actions)
        self.assertIn("从项目移除", file_actions)
        self.assertNotIn("添加模块引用", file_actions)
        self.assertNotIn("添加 C++ 嵌入", file_actions)
        self.assertIn("添加参数", self.context_action_texts("subroutine", routine_id))
        self.assertIn("配置模块引用…", self.context_action_texts("module_reference", reference_id))
        panel = self.window.project_panel
        panel.context_node_selected.emit("code_file", file_id)
        self.assertEqual(self.window.code_tabs.count(), 0)

    def test_context_actions_change_document_through_history(self):
        program = self.install_solution()
        reference_id = program.module_references[0].id
        self.trigger_context_action("module_reference", reference_id, "禁用模块引用")
        self.assertFalse(next(item for item in self.window.document.program.module_references if item.id == reference_id).enabled)
        self.window.undo_current()
        self.assertTrue(next(item for item in self.window.document.program.module_references if item.id == reference_id).enabled)

        file_id = program.code_files[0].id
        original_name = program.code_files[0].name
        with patch("ui.main_window.QInputDialog.getText", return_value=("重命名文件", True)):
            self.trigger_context_action("code_file", file_id, "重命名…")
        renamed = self.window.document.get_code_file(file_id)
        self.assertEqual(renamed.name, "重命名文件")
        self.assertTrue(renamed.relative_path.endswith("重命名文件.su"))
        self.window.undo_current()
        self.assertEqual(self.window.document.get_code_file(file_id).name, original_name)

    def test_context_actions_add_items_in_selected_scope(self):
        program = self.install_solution()
        assembly_id = program.assemblies[0].id
        routine_id = program.assemblies[0].subroutines[0].id
        initial_globals = len(program.assemblies[0].global_variables)
        initial_parameters = len(program.assemblies[0].subroutines[0].parameters)
        initial_variables = len(program.assemblies[0].subroutines[0].variables)
        self.trigger_context_action("assembly", assembly_id, "添加全局变量")
        self.assertEqual(len(self.window.document.program.assemblies[0].global_variables), initial_globals + 1)
        self.trigger_context_action("subroutine", routine_id, "添加参数")
        self.assertEqual(len(self.window.document.program.find_subroutine(routine_id)[1].parameters), initial_parameters + 1)
        self.trigger_context_action("subroutine", routine_id, "添加局部变量")
        self.assertEqual(len(self.window.document.program.find_subroutine(routine_id)[1].variables), initial_variables + 1)

    def test_context_action_creates_source_folder(self):
        program = self.install_solution()
        with patch("ui.main_window.QInputDialog.getText", return_value=("components", True)):
            self.trigger_context_action("sources_root", program.id, "新建文件夹")
        self.assertIn("components", self.window.document.program.metadata["source_folders"])
        folder = self.node("source_folder", "components")
        self.assertEqual(folder.text(0), "components")

    def test_context_new_code_file_uses_selected_folder_and_writes_source(self):
        program = self.install_solution()
        self.window.document.create_source_folder("src/components")
        self.window.refresh_project_tree()
        with tempfile.TemporaryDirectory() as directory:
            project_path = Path(directory) / "工程.suproj"
            self.window._save_to(project_path)
            with patch("ui.main_window.NewCodeFileDialog") as dialog_type:
                dialog = dialog_type.return_value
                dialog.exec.return_value = QDialog.DialogCode.Accepted
                dialog.target_path = Path(directory) / "src/components/网络.su"
                self.window._on_project_node_action("new_code_file", "source_folder", "src/components")
            created = self.window.document.program.code_files[-1]
            self.assertEqual(created.relative_path, "src/components/网络.su")
            self.assertTrue((Path(directory) / created.relative_path).exists())
            self.assertEqual(self.window.current_page().code_file_id, created.id)

    def test_context_new_code_file_rejects_existing_target(self):
        program = self.install_solution()
        with tempfile.TemporaryDirectory() as directory:
            project_path = Path(directory) / "工程.suproj"
            self.window._save_to(project_path)
            existing = Path(directory) / "已存在.su"
            existing.write_text("原文件", encoding="utf-8")
            before = len(self.window.document.program.code_files)
            with patch("ui.main_window.NewCodeFileDialog") as dialog_type, \
                    patch("ui.main_window.QMessageBox.critical") as critical:
                dialog = dialog_type.return_value
                dialog.exec.return_value = QDialog.DialogCode.Accepted
                dialog.target_path = existing
                self.window._on_project_node_action("new_code_file", "sources_root", program.id)
            self.assertEqual(len(self.window.document.program.code_files), before)
            critical.assert_called_once()
            self.assertEqual(existing.read_text(encoding="utf-8"), "原文件")

    def test_modern_solution_tree_exposes_expected_roots(self):
        self.install_solution()
        labels = {item.text(0).split(" (")[0] for item in walk_tree(self.window.project_tree)}
        self.assertTrue({"资源", "代码", "引用", "全局变量", "数据类型", "模块", "生成文件", "构建配置"}.issubset(labels))

    def test_context_remove_code_file_keeps_disk_scope_and_closes_tab(self):
        program = self.install_solution()
        file_id = program.code_files[0].id
        self.window.open_code_file(file_id)
        self.assertEqual(self.window.code_tabs.count(), 1)
        with patch("ui.main_window.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            self.trigger_context_action("code_file", file_id, "从项目移除")
        self.assertIsNone(self.window.document.program.find_code_file(file_id))
        self.assertEqual(self.window.code_tabs.count(), 0)

    def install_solution(self):
        self.window._close_all_tabs_without_prompt()
        self.window.document = ProjectDocument(make_solution_program())
        self.window.refresh_project_tree()
        return self.window.document.program

    def node(self, kind, node_id):
        return next(item for item in walk_tree(self.window.project_tree) if item.data(0, NODE_ROLE) == (kind, node_id))

    def expansion(self):
        return {item.data(0, NODE_ROLE): item.isExpanded() for item in walk_tree(self.window.project_tree)}

    def test_initial_and_tab_navigation_keep_symbol_details_collapsed(self):
        program = self.install_solution()
        self.window.open_code_file(program.code_files[0].id)
        self.application.processEvents()
        self.assertFalse(self.node("code_file", program.code_files[0].id).isExpanded())
        self.assertFalse(self.node("assembly", program.assemblies[0].id).isExpanded())
        self.window.open_code_file(program.code_files[1].id)
        self.assertFalse(self.node("code_file", program.code_files[1].id).isExpanded())
        self.assertEqual(self.window.code_tabs.count(), 2)

    def test_search_by_path_signature_and_reference_restores_expansion(self):
        program = self.install_solution()
        panel = self.window.project_panel
        routine = program.assemblies[1].subroutines[0]
        self.node("source_folder", "src").setExpanded(False)
        before = self.expansion()
        panel.search.setText("读取配置")
        self.assertFalse(self.node("subroutine", routine.id).isHidden())
        self.assertTrue(self.node("source_folder", "src").isExpanded())
        self.assertTrue(self.node("code_file", program.code_files[0].id).isHidden())
        panel.search.setText("src\\config\\config10.e")
        self.assertFalse(self.node("code_file", program.code_files[1].id).isHidden())
        self.assertTrue(self.node("code_file", program.code_files[2].id).isHidden())
        panel.search.setText("标题: 文本型")
        self.assertFalse(self.node("subroutine", program.assemblies[0].subroutines[0].id).isHidden())
        panel.search.setText("NATIVE/IMAGE.LIB")
        self.assertFalse(self.node("module_reference", program.module_references[1].id).isHidden())
        panel.search.clear()
        self.assertEqual(self.expansion(), before)

    def test_refresh_preserves_filtered_selection_and_unfiltered_expansion(self):
        program = self.install_solution()
        panel = self.window.project_panel
        before = self.expansion()
        panel.search.setText("读取配置")
        selected_key = "subroutine", program.assemblies[1].subroutines[0].id
        panel.select_node(*selected_key)
        self.window.refresh_project_tree()
        self.assertEqual(panel.search.text(), "读取配置")
        self.assertEqual(panel.tree.currentItem().data(0, NODE_ROLE), selected_key)
        self.assertTrue(self.node("source_folder", "src/config").isExpanded())
        panel.search.clear()
        self.assertEqual(self.expansion(), before)

    def test_empty_search_and_project_switch_do_not_hide_new_project(self):
        self.install_solution()
        panel = self.window.project_panel
        panel.search.setText("不存在的符号")
        self.assertTrue(panel.filter_hint.isVisible())
        panel.refresh(ProjectDocument.create_default().program)
        self.assertEqual(panel.search.text(), "")
        self.assertFalse(panel.filter_hint.isVisible())
        self.assertFalse(panel.tree.topLevelItem(0).isHidden())

    def test_collapse_and_locate_actions_preserve_document_and_tabs(self):
        program = self.install_solution()
        panel = self.window.project_panel
        self.window.open_code_file(program.code_files[1].id)
        before = self.window.document.snapshot().to_dict()
        selected = QSignalSpy(panel.node_selected)
        panel.search.setText("标题")
        panel.collapse_action.trigger()
        self.assertEqual(panel.search.text(), "")
        self.assertTrue(panel.tree.topLevelItem(0).isExpanded())
        self.assertFalse(any(item.isExpanded() for item in walk_tree(panel.tree) if item.parent() is not None))
        panel.search.setText("没有匹配")
        panel.tabs.setCurrentIndex(1)
        panel.locate_action.trigger()
        self.assertEqual(panel.tabs.currentIndex(), 0)
        self.assertEqual(panel.search.text(), "")
        self.assertEqual(panel.tree.currentItem().data(0, NODE_ROLE), ("code_file", program.code_files[1].id))
        self.assertTrue(self.node("source_folder", "src/config").isExpanded())
        self.assertFalse(self.node("code_file", program.code_files[1].id).isExpanded())
        self.assertEqual(self.window.code_tabs.count(), 1)
        self.assertEqual(selected.count(), 0)
        self.assertEqual(self.window.document.snapshot().to_dict(), before)
        self.window.close_current_page()
        self.assertFalse(panel.locate_action.isEnabled())

    def test_group_selection_does_not_open_pages_or_mutate_document(self):
        program = self.install_solution()
        before = self.window.document.snapshot().to_dict()
        selections = [
            ("source_folder", "src", "源码目录"),
            ("reference_group", "project", "项目引用"),
            ("globals", program.assemblies[0].id, "全局变量"),
            ("types", program.assemblies[0].id, "数据类型"),
            ("subroutines", program.assemblies[0].id, "子程序"),
            ("parameters", program.assemblies[0].subroutines[0].id, "参数"),
            ("variables", program.assemblies[0].subroutines[0].id, "局部变量"),
            ("generated_cpp", program.id, "生成文件"),
            ("build_config", program.id, "构建配置"),
        ]
        for kind, node_id, title in selections:
            with self.subTest(kind=kind):
                self.window.project_tree.setCurrentItem(self.node(kind, node_id))
                self.assertEqual(self.window.property_panel.title.text(), title)
                self.assertEqual(self.window.code_tabs.count(), 0)
        self.assertEqual(self.window.document.snapshot().to_dict(), before)

    def test_mouse_file_navigation_has_unique_code_file_targets(self):
        program = self.install_solution()
        file_node = self.node("code_file", program.code_files[1].id)
        self.application.processEvents()
        position = self.window.project_tree.visualItemRect(file_node).center()
        QTest.mouseClick(self.window.project_tree.viewport(), Qt.MouseButton.LeftButton, pos=position)
        self.assertEqual(self.window.current_page().code_file_id, program.code_files[1].id)
        self.window.project_tree.itemActivated.emit(file_node, 0)
        self.assertEqual(self.window.code_tabs.count(), 1)
        self.assertEqual(
            sum(item.data(0, NODE_ROLE)[0] == "cpp_embed" for item in walk_tree(self.window.project_tree)
                if item.data(0, NODE_ROLE)),
            0,
        )

    def test_tree_activation_opens_symbol_code_page(self):
        program = self.install_solution()
        assembly = program.assemblies[0]
        routine = assembly.subroutines[0]
        variable = routine.variables[0]
        global_variable = assembly.global_variables[0]
        type_definition = assembly.type_definitions[0]
        for kind, node_id, expected_file_id in (
            ("global_variable", global_variable.id, program.code_files[0].id),
            ("type_definition", type_definition.id, program.code_files[0].id),
            ("variable", variable.id, program.code_files[0].id),
        ):
            with self.subTest(kind=kind):
                self.window.project_panel.node_activated.emit(kind, node_id)
                self.application.processEvents()
                self.assertIsNotNone(self.window.current_page())
                self.assertEqual(self.window.current_page().code_file_id, expected_file_id)

        self.window.project_panel.node_activated.emit("globals", assembly.id)
        self.application.processEvents()
        self.assertEqual(self.window.current_page().code_file_id, program.code_files[0].id)

    def test_tree_activation_opens_code_page_for_project_categories(self):
        program = self.install_solution()
        self.window._close_all_tabs_without_prompt()
        for kind in ("resources_root", "modules_root", "references_root", "source_folder"):
            node_id = program.id if kind != "source_folder" else "src"
            self.window.project_panel.node_activated.emit(kind, node_id)
            self.application.processEvents()
            self.assertIsNotNone(self.window.current_page(), kind)
            self.assertEqual(self.window.current_page().code_file_id, program.code_files[0].id)

    def test_semantic_icons_remain_distinct_at_high_dpi(self):
        self.install_solution()
        for item in walk_tree(self.window.project_tree):
            self.assertFalse(item.icon(0).isNull(), item.text(0))
        icons = self.window.project_panel.icons
        kinds = ("program", "source_folder", "code_file", "assembly", "subroutine", "parameter",
                 "variable", "type_definition", "references_root", "build_root")
        images = []
        for kind in kinds:
            icon = icons.icon(kind)
            for scale in (1.0, 1.25, 1.5, 2.0):
                pixmap = icon.pixmap(QSize(16, 16), scale)
                self.assertEqual(pixmap.width(), round(16 * scale))
                self.assertEqual(pixmap.devicePixelRatio(), scale)
            images.append(bytes(icon.pixmap(QSize(16, 16)).toImage().constBits()))
        self.assertEqual(len(images), len(set(images)))
        normal = icons.icon("library").pixmap(QSize(16, 16)).toImage()
        muted = icons.icon("library", muted=True).pixmap(QSize(16, 16)).toImage()
        self.assertNotEqual(normal, muted)

    def test_build_and_generate_actions_are_exposed(self):
        self.assertEqual(self.window.generate_cpp_action.shortcut().toString(), "Ctrl+F7")
        self.assertEqual(self.window.build_action.shortcut().toString(), "Ctrl+Shift+B")
        self.assertIn("C++", self.window.generate_cpp_action.text())
        self.assertEqual("构建 C++", self.window.build_action.text())


if __name__ == "__main__":
    unittest.main()

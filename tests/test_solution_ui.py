from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMenu

from app import MainWindow
from model import CppEmbed, ModuleReference
from state.document import ProjectDocument
from ui.panels import NODE_ROLE, walk_tree


class SolutionUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])
        cls.application.setStyle("Fusion")

    def setUp(self):
        self.window = MainWindow()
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
        self.assertIsNotNone(self.window.findChild(type(self.window.toolbar), "BuildToolbar"))
        kinds = {item.data(0, NODE_ROLE)[0] for item in walk_tree(self.window.project_tree) if item.data(0, NODE_ROLE)}
        self.assertTrue({"sources_root", "references_root", "cpp_root", "generated_root", "build_root"}.issubset(kinds))

    def test_solution_tree_reflects_module_and_cpp_embed(self):
        document = ProjectDocument.create_default()
        code_file_id = document.program.code_files[0].id
        reference_id = document.add_module_reference("基础模块")
        embed_id = document.add_cpp_embed(code_file_id, "NativeCode", "int value = 1;")
        self.window._close_all_tabs_without_prompt()
        self.window.document = document
        self.window.refresh_project_tree()
        nodes = {
            item.data(0, NODE_ROLE)
            for item in walk_tree(self.window.project_tree)
            if item.data(0, NODE_ROLE)
        }
        self.assertIn(("module_reference", reference_id), nodes)
        self.assertIn(("cpp_embed", embed_id), nodes)
        self.window.property_panel.show_node(document.program, "module_reference", reference_id)
        self.assertEqual(self.window.property_panel.title.text(), "模块引用")
        self.window.property_panel.show_node(document.program, "cpp_embed", embed_id)
        self.assertEqual(self.window.property_panel.title.text(), "C++ 嵌入")

    def test_build_and_generate_actions_are_exposed(self):
        self.assertEqual(self.window.generate_cpp_action.shortcut().toString(), "Ctrl+F7")
        self.assertEqual(self.window.build_action.shortcut().toString(), "Ctrl+Shift+B")
        self.assertIn("C++", self.window.generate_cpp_action.text())
        self.assertIn("dry-run", self.window.build_action.text())


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QLabel, QPushButton

from storage.recent_projects import RecentProjects
from model.project_templates import PROJECT_TEMPLATES
from ui.project_template_dialog import ProjectTemplateDialog
from ui.startup_page import StartupPage, StartupWindow


class StartupPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])
        cls.application.setStyle("Fusion")
        if not QFontDatabase.families():
            for filename in ("msyh.ttc", "msyhbd.ttc", "consola.ttf"):
                font_path = Path("C:/Windows/Fonts") / filename
                if font_path.exists():
                    QFontDatabase.addApplicationFont(str(font_path))

    def test_narrow_startup_keeps_actions_and_recent_projects_visible(self):
        with tempfile.TemporaryDirectory() as directory:
            page = StartupPage(RecentProjects(Path(directory) / "recent.json"))
            self.addCleanup(page.close)
            page.setFont(QFont("Microsoft YaHei UI", 9))
            theme = Path(__file__).resolve().parents[1] / "ui" / "theme.qss"
            page.setStyleSheet(theme.read_text(encoding="utf-8-sig").replace(
                "${UI_ASSETS}", (theme.parent / "assets").as_posix()))
            page.resize(462, 345)
            page.show()
            self.application.processEvents()
            for width in (462, 400):
                with self.subTest(width=width):
                    page.resize(width, 345)
                    self.application.processEvents()
                    self.assertEqual(page.width(), width)
                    self.assertEqual(page.height(), 345)
                    self.assertTrue(page.brand.isHidden())
                    self.assertTrue(page.shortcut_hint.isHidden())
                    new_card, open_card = page.action_cards
                    self.assertGreater(open_card.y(), new_card.geometry().bottom())
                    self.assertGreaterEqual(page.projects.height(), 60)
                    self.assertGreaterEqual(page.projects.width(), width - 32)
                    heading = page.findChild(QLabel, "StartupHeading")
                    text_rect = heading.fontMetrics().boundingRect(
                        heading.contentsRect(), Qt.TextFlag.TextWordWrap, heading.text())
                    self.assertLessEqual(text_rect.width(), heading.contentsRect().width())
                    self.assertLessEqual(text_rect.height(), heading.contentsRect().height())
                    for card in page.action_cards:
                        button = card.findChild(QPushButton, "StartupActionButton")
                        self.assertTrue(button.isVisible())
                        self.assertGreaterEqual(button.width(), button.fontMetrics().horizontalAdvance(button.text()))
                        self.assertGreaterEqual(button.height(), button.fontMetrics().height())
            created = QSignalSpy(page.new_project_requested)
            opened = QSignalSpy(page.open_project_requested)
            QTest.mouseClick(page.action_cards[0], Qt.MouseButton.LeftButton)
            with patch("ui.startup_page.QFileDialog.getOpenFileName", return_value=("project.suproj", "")):
                QTest.mouseClick(page.action_cards[1], Qt.MouseButton.LeftButton)
            self.assertEqual(created.count(), 1)
            self.assertEqual(opened.count(), 1)
            self.assertEqual(opened.at(0)[0], "project.suproj")
            page.resize(1100, 620)
            self.application.processEvents()
            self.assertFalse(page.brand.isHidden())
            self.assertFalse(page.shortcut_hint.isHidden())
            self.assertEqual(page.action_cards[0].y(), page.action_cards[1].y())
            for card in page.action_cards:
                self.assertTrue(card.hint.isVisible())

    def test_empty_history_has_actionable_start_page(self):
        with tempfile.TemporaryDirectory() as directory:
            page = StartupPage(RecentProjects(Path(directory) / "recent.json"))
            page.show()
            self.application.processEvents()
            self.assertEqual(page.projects.count(), 1)
            self.assertFalse(page.pin_button.isEnabled())
            self.assertFalse(page.remove_button.isEnabled())
            self.assertTrue(page.new_project_requested)
            page.close()

    def test_action_cards_activate_when_clicking_card_surface(self):
        with tempfile.TemporaryDirectory() as directory:
            page = StartupPage(RecentProjects(Path(directory) / "recent.json"))
            page.show()
            self.application.processEvents()
            created = QSignalSpy(page.new_project_requested)
            opened = QSignalSpy(page.open_project_requested)
            from PySide6.QtWidgets import QFrame
            new_card = page.findChild(QFrame, "StartupNewProjectCard")
            open_card = page.findChild(QFrame, "StartupOpenProjectCard")
            self.assertIsNotNone(new_card)
            self.assertIsNotNone(open_card)
            QTest.mouseClick(new_card, Qt.MouseButton.LeftButton)
            self.assertEqual(created.count(), 1)
            hint = new_card.findChild(QLabel, "StartupActionHint")
            self.assertIsNotNone(hint)
            QTest.mouseClick(hint, Qt.MouseButton.LeftButton)
            self.assertEqual(created.count(), 2)
            page.close()

    def test_new_project_dialog_displays_all_project_types(self):
        dialog = ProjectTemplateDialog()
        self.assertEqual(dialog.template_list.count(), len(PROJECT_TEMPLATES))
        self.assertEqual(
            [dialog.template_list.item(index).data(Qt.ItemDataRole.UserRole)
             for index in range(dialog.template_list.count())],
            [template.id for template in PROJECT_TEMPLATES],
        )
        self.assertEqual(dialog.template_list.currentItem().data(Qt.ItemDataRole.UserRole), "window")
        self.assertEqual(dialog.template_list.item(0).text(), "窗口程序")
        self.assertTrue(dialog.description.text())
        self.assertEqual(dialog.template_info_title.text(), "窗口程序")
        dialog.template_list.setCurrentRow(2)
        self.assertEqual(dialog.template_info_title.text(), "动态库")
        dialog.close()

    def test_history_can_pin_remove_and_open_with_keyboard(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "demo.suproj"
            project.write_text("{}", encoding="utf-8")
            history = RecentProjects(root / "recent.json")
            history.add(project)
            page = StartupPage(history)
            page.show()
            page.projects.setCurrentRow(0)
            self.application.processEvents()
            self.assertEqual(page.selected_path(), str(project.resolve()))
            page.pin_button.click()
            self.assertTrue(history.load()[0]["pinned"])
            opened = QSignalSpy(page.open_project_requested)
            QTest.keyClick(page.projects, Qt.Key.Key_Return)
            self.assertEqual(opened.count(), 1)
            self.assertEqual(opened.at(0)[0], str(project.resolve()))
            page.remove_button.click()
            self.assertEqual(history.load(), [])
            page.close()

    def test_refresh_removes_missing_history_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            history = RecentProjects(root / "recent.json")
            missing = root / "removed.suproj"
            history.add(missing)
            page = StartupPage(history)
            self.assertEqual(history.load(), [])
            self.assertEqual(page.projects.count(), 1)
            self.assertFalse(page.selected_path())
            page.close()

    def test_startup_window_keeps_launcher_when_open_fails(self):
        window = StartupWindow()
        window.show()
        self.application.processEvents()
        with patch.object(window, "_create_workspace") as create:
            workspace = create.return_value
            workspace.open_project_path.return_value = False
            window._open_project("missing.suproj")
            self.assertTrue(window.isVisible())
            workspace.hide.assert_called_once()
        window.close()

    def test_startup_new_project_uses_launcher_as_dialog_parent(self):
        window = StartupWindow()
        workspace = MagicMock()
        workspace.new_project_from_template.return_value = False
        with patch.object(window, "_create_workspace", return_value=workspace), \
             patch.object(window, "show"), patch.object(window, "raise_"), \
             patch.object(window, "activateWindow"):
            window._new_project()
        workspace.new_project_from_template.assert_called_once_with(window)
        workspace.hide.assert_called_once()
        window.close()


if __name__ == "__main__":
    unittest.main()

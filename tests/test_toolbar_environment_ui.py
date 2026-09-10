from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QAction, QFont, QFontDatabase
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QMenu, QSizePolicy,
    QStyle, QStyleOptionComboBox, QStyleOptionToolButton, QToolBar, QToolButton,
)

from model.build_configuration import BuildConfiguration
from state.document import ProjectDocument
from ui.build_environment_dialog import BuildConfigurationDialog
from ui.main_window import MainWindow
from ui.panels import NODE_ROLE, walk_tree


class ToolbarEnvironmentUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])
        cls.application.setStyle("Fusion")
        if not QFontDatabase.families():
            for filename in ("msyh.ttc", "msyhbd.ttc", "consola.ttf"):
                font_path = Path("C:/Windows/Fonts") / filename
                if font_path.exists():
                    QFontDatabase.addApplicationFont(str(font_path))

    def setUp(self):
        # Toolbar behavior is independent of which portable tools happen to be
        # installed on this machine. Exercise bundle resolution separately.
        resolver = patch("ui.main_window.resolve_toolchain_configuration", side_effect=lambda config, _root: config)
        resolver.start()
        self.addCleanup(resolver.stop)
        build_resolver = patch("compiler.build_manager.resolve_toolchain_configuration", side_effect=lambda config, _root: config)
        build_resolver.start()
        self.addCleanup(build_resolver.stop)
        self.window = MainWindow()
        self.window.document = ProjectDocument.create_default()
        self.window.refresh_project_tree()
        self.window.open_code_file(self.window.document.program.code_files[0].id)
        self.window.show()
        self.application.processEvents()

    def tearDown(self):
        self.window._restart_requested = False
        self.window.process_runner.shutdown()
        self.window._close_all_tabs_without_prompt()
        self.window.document.dirty = False
        self.window.close()
        self.window.deleteLater()
        self.application.processEvents()

    def wait_until(self, predicate, timeout=6):
        deadline = time.monotonic() + timeout
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertTrue(predicate())

    def test_toolbars_menus_and_shortcuts_share_actions(self):
        window = self.window
        self.assertEqual(window.toolbar.objectName(), "MainToolbar")
        self.assertEqual(window.debug_toolbar.objectName(), "DebugToolbar")
        self.assertIn(window.save_all_action, window.toolbar.actions())
        self.assertIn(window.rebuild_action, window.toolbar.actions())
        self.assertIn(window.stop_action, window.debug_toolbar.actions())
        self.assertIn(window.remove_breakpoints_action, window.debug_toolbar.actions())
        menus = window.menuBar().findChildren(QMenu)
        debug = next(menu for menu in menus if menu.title().startswith("调试"))
        self.assertIn(window.run_action, debug.actions())
        self.assertNotIn(window.check_action, debug.actions())
        self.assertEqual(window.run_action.shortcut().toString(), "F5")
        self.assertEqual(window.start_without_debug_action.shortcut().toString(), "Ctrl+F5")
        shortcuts = [action.shortcut().toString() for action in window.findChildren(QAction) if not action.shortcut().isEmpty()]
        self.assertEqual(len(shortcuts), len(set(shortcuts)))
        for action in (window.run_action, window.environment_action, window.stop_action, window.step_into_action):
            self.assertFalse(action.icon().isNull())

    def test_main_and_debug_toolbar_order_excludes_duplicate_output_entries(self):
        window = self.window
        toolbars = window.findChildren(QToolBar, options=Qt.FindChildOption.FindDirectChildrenOnly)
        self.assertEqual(toolbars, [window.toolbar, window.debug_toolbar])
        self.assertIsNone(window.findChild(QToolBar, "BuildToolbar"))
        self.assertEqual(window.toolbars_menu.actions(), [window.toolbar.toggleViewAction(),
                                                          window.debug_toolbar.toggleViewAction()])
        for toolbar in (window.toolbar, window.debug_toolbar):
            self.assertFalse(toolbar.isMovable())
            self.assertFalse(toolbar.isFloatable())
            self.assertEqual(toolbar.orientation(), Qt.Orientation.Horizontal)
        self.assertEqual(window.run_button.toolButtonStyle(), Qt.ToolButtonStyle.ToolButtonIconOnly)
        for combo in (window.configuration_combo, window.platform_combo):
            self.assertEqual(combo.sizeAdjustPolicy(), QComboBox.SizeAdjustPolicy.AdjustToContents)
            self.assertEqual(combo.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Fixed)
        self.assertEqual(window.toolBarArea(window.toolbar), Qt.ToolBarArea.TopToolBarArea)
        groups = [[]]
        for action in window.toolbar.actions():
            if action.isSeparator():
                groups.append([])
            else:
                widget = window.toolbar.widgetForAction(action)
                groups[-1].append(widget if isinstance(widget, type(window.configuration_combo)) else action)
        self.assertEqual(groups, [
            [window.new_action, window.open_action, window.save_action, window.save_all_action],
            [window.undo_action, window.redo_action, window.cut_action, window.copy_action, window.paste_action, window.rename_action],
            [window.configuration_combo, window.platform_combo],
            [window.generate_cpp_action, window.build_action, window.rebuild_action,
             window.clean_action, window.check_action, window.preview_action],
            [window.environment_action, window.detect_environment_action],
        ])
        debug_groups = [[]]
        for action in window.debug_toolbar.actions():
            if action.isSeparator():
                debug_groups.append([])
            else:
                debug_groups[-1].append(action)
        self.assertEqual(debug_groups, [
            [window.run_action, window.start_without_debug_action, window.restart_debug_action, window.stop_action],
            [window.break_debug_action, window.step_over_action, window.step_into_action, window.step_out_action],
            [window.breakpoint_action, window.remove_breakpoints_action],
        ])
        toolbar_actions = window.toolbar.actions() + window.debug_toolbar.actions() + [
            action for toolbar in (window.toolbar, window.debug_toolbar)
            for menu in toolbar.findChildren(QMenu) for action in menu.actions()
        ]
        for action, page in ((window.show_call_stack_action, window.output_panel.call_stack),
                             (window.show_watch_action, window.output_panel.watch),
                             (window.show_variables_action, window.output_panel.variables),
                             (window.show_errors_action, window.output_panel.errors),
                             (window.show_build_log_action, window.output_panel.build_log)):
            self.assertNotIn(action, toolbar_actions)
            action.trigger()
            self.assertIs(window.bottom_tabs.currentWidget(), page)
        self.assertTrue(window.statusBar().isAncestorOf(window.debug_status))

    def test_toolbar_dropdowns_keep_shared_actions_and_preview_state(self):
        window = self.window
        window._apply_build_configuration(replace(window.document.get_build_configuration(), dry_run=True))
        menus = (
            (window.new_button, window.new_action, [window.new_action, window.new_file_action,
             window.new_page_action, window.add_reference_action]),
            (window.run_button, window.run_action, [window.run_action, window.start_without_debug_action,
             ]),
        )
        for button, default, actions in menus:
            with self.subTest(action=default.text()):
                self.assertIs(button.defaultAction(), default)
                self.assertEqual(button.popupMode(), QToolButton.ToolButtonPopupMode.MenuButtonPopup)
                self.assertEqual([action for action in button.menu().actions() if not action.isSeparator()], actions)
        window.preview_action.trigger()
        self.assertFalse(window.document.get_build_configuration().dry_run)
        self.assertNotIn("dry-run", window.build_action.text())
        self.assertIn("构建 C++  Ctrl+Shift+B", window.toolbar.widgetForAction(window.build_action).toolTip())
        window.undo_current()
        self.assertTrue(window.preview_action.isChecked())
        self.assertIn("dry-run", window.toolbar.widgetForAction(window.build_action).toolTip())

    def test_build_and_environment_commands_are_separate_buttons(self):
        window = self.window
        menu_actions = [action for menu in window.toolbar.findChildren(QMenu) for action in menu.actions()]
        for action in (window.generate_cpp_action, window.build_action, window.rebuild_action, window.clean_action,
                       window.check_action, window.preview_action, window.environment_action, window.detect_environment_action):
            with self.subTest(action=action.text()):
                self.assertEqual(window.toolbar.actions().count(action), 1)
                button = window.toolbar.widgetForAction(action)
                self.assertIs(button.defaultAction(), action)
                self.assertIsNone(button.menu())
                self.assertNotIn(action, menu_actions)
                self.assertFalse(action.icon().isNull())
        for action, operation in ((window.rebuild_action, "rebuild"), (window.clean_action, "clean")):
            with patch.object(window, "build_cpp_project") as build:
                QTest.mouseClick(window.toolbar.widgetForAction(action), Qt.MouseButton.LeftButton)
                build.assert_called_once_with(operation)
        with patch("ui.main_window.BuildConfigurationDialog.exec", return_value=QDialog.DialogCode.Rejected) as configure:
            QTest.mouseClick(window.toolbar.widgetForAction(window.environment_action), Qt.MouseButton.LeftButton)
            configure.assert_called_once()
        with patch("ui.main_window.environment_report", return_value=["环境检测正常"]) as detect:
            QTest.mouseClick(window.toolbar.widgetForAction(window.detect_environment_action), Qt.MouseButton.LeftButton)
            detect.assert_called_once()
            self.assertIn("环境检测正常", window.output.toPlainText())

    def test_combobox_width_fits_every_label_and_is_stable_during_selection(self):
        window = self.window
        before = window.document.snapshot().to_dict()
        for combo in (window.configuration_combo, window.platform_combo):
            original_index = combo.currentIndex()
            original_width = combo.width()
            with QSignalBlocker(combo):
                for index in range(combo.count()):
                    with self.subTest(combo=combo.objectName(), label=combo.itemText(index)):
                        combo.setCurrentIndex(index)
                        self.application.processEvents()
                        option = QStyleOptionComboBox()
                        combo.initStyleOption(option)
                        text_rect = combo.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                            QStyle.SubControl.SC_ComboBoxEditField, combo)
                        arrow_rect = combo.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                            QStyle.SubControl.SC_ComboBoxArrow, combo)
                        self.assertGreaterEqual(text_rect.width(), combo.fontMetrics().horizontalAdvance(combo.currentText()))
                        self.assertLess(text_rect.right(), arrow_rect.left())
                        self.assertTrue(combo.rect().contains(arrow_rect))
                        self.assertEqual(combo.width(), original_width)
                combo.setCurrentIndex(original_index)
        self.assertEqual(window.document.snapshot().to_dict(), before)

    def test_combobox_font_change_and_popup_preserve_complete_options(self):
        for combo in (self.window.configuration_combo, self.window.platform_combo):
            with self.subTest(combo=combo.objectName()):
                original_font = combo.font()
                original_width = combo.width()
                larger_font = QFont(original_font)
                larger_font.setPointSizeF(original_font.pointSizeF() * 1.4)
                combo.setFont(larger_font)
                self.application.processEvents()
                self.assertGreater(combo.width(), original_width)
                option = QStyleOptionComboBox()
                combo.initStyleOption(option)
                text_rect = combo.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                    QStyle.SubControl.SC_ComboBoxEditField, combo)
                longest = max(combo.fontMetrics().horizontalAdvance(combo.itemText(index)) for index in range(combo.count()))
                self.assertGreaterEqual(text_rect.width(), longest)
                combo.showPopup()
                self.application.processEvents()
                view = combo.view()
                self.assertTrue(view.isVisible())
                self.assertEqual(view.font(), combo.font())
                self.assertGreaterEqual(view.viewport().width(), view.sizeHintForColumn(0))
                self.assertFalse(view.horizontalScrollBar().isVisible())
                combo.hidePopup()
                combo.setFont(original_font)
                self.application.processEvents()
                self.assertEqual(combo.width(), original_width)

    def test_split_button_icon_and_dropdown_have_separate_click_targets(self):
        window = self.window
        for button in (window.new_button, window.run_button):
            with self.subTest(action=button.defaultAction().text()):
                option = QStyleOptionToolButton()
                button.initStyleOption(option)
                arrow_rect = button.style().subControlRect(QStyle.ComplexControl.CC_ToolButton, option,
                    QStyle.SubControl.SC_ToolButtonMenu, button)
                self.assertGreaterEqual(arrow_rect.left(), button.iconSize().width() + 4)
                self.assertGreaterEqual(arrow_rect.width(), 12)
                self.assertTrue(button.rect().contains(arrow_rect))
                icon_center = QPoint(arrow_rect.left() // 2, button.height() // 2)
                self.assertEqual(button.style().hitTestComplexControl(QStyle.ComplexControl.CC_ToolButton,
                    option, icon_center, button), QStyle.SubControl.SC_ToolButton)
                opened = QSignalSpy(button.menu().aboutToShow)
                triggered = QSignalSpy(button.defaultAction().triggered)
                button.menu().aboutToShow.connect(lambda menu=button.menu(): QTimer.singleShot(0, menu.close))
                QTest.mouseClick(button, Qt.MouseButton.LeftButton, pos=arrow_rect.center())
                self.assertEqual(opened.count(), 1)
                self.assertEqual(triggered.count(), 0)
                if button is window.new_button:
                    with patch("ui.main_window.ProjectTemplateDialog") as dialog_type:
                        dialog = dialog_type.return_value
                        dialog.exec.return_value = QDialog.DialogCode.Rejected
                        QTest.mouseClick(button, Qt.MouseButton.LeftButton, pos=icon_center)
                    self.assertEqual(triggered.count(), 1)
                    self.assertEqual(opened.count(), 1)

    def test_combobox_opens_below_control_without_moving_text(self):
        window = self.window
        window._apply_build_configuration(replace(window.document.get_build_configuration(), auto_toolchain=False))
        before = window.document.snapshot().to_dict()
        for combo in (window.configuration_combo, window.platform_combo):
            original_index = combo.currentIndex()
            with QSignalBlocker(combo):
                for index in range(combo.count()):
                    combo.setCurrentIndex(index)
                    for target in ("text", "arrow"):
                        with self.subTest(combo=combo.objectName(), index=index, target=target):
                            combo.setFocus()
                            self.application.processEvents()
                            option = QStyleOptionComboBox()
                            combo.initStyleOption(option)
                            self.assertEqual(combo.style().styleHint(QStyle.StyleHint.SH_ComboBox_Popup, option, combo), 0)
                            text_rect = combo.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                QStyle.SubControl.SC_ComboBoxEditField, combo)
                            arrow_rect = combo.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                QStyle.SubControl.SC_ComboBoxArrow, combo)
                            closed_image = combo.grab().toImage().copy(text_rect)
                            position = text_rect.center() if target == "text" else arrow_rect.center()
                            QTest.mouseClick(combo, Qt.MouseButton.LeftButton, pos=position)
                            self.application.processEvents()
                            popup = combo.view().window()
                            self.assertTrue(popup.isVisible())
                            self.assertEqual(popup.geometry().topLeft(), combo.mapToGlobal(QPoint(0, combo.height())))
                            self.assertEqual(combo.view().currentIndex().row(), index)
                            self.assertEqual(combo.grab().toImage().copy(text_rect), closed_image)
                            QTest.keyClick(combo.view(), Qt.Key.Key_Escape)
                            self.application.processEvents()
                            self.assertFalse(popup.isVisible())
                            self.assertEqual(combo.currentIndex(), index)
                            self.assertEqual(combo.grab().toImage().copy(text_rect), closed_image)
                combo.setCurrentIndex(original_index)
        self.assertEqual(window.document.snapshot().to_dict(), before)

    def test_configuration_controls_refresh_tree_undo_save_and_new_project(self):
        window = self.window
        self.assertFalse(window.document.dirty)
        window.configuration_combo.setCurrentText("Release")
        window.platform_combo.setCurrentText("ARM64")
        node = next(item for item in walk_tree(window.project_tree) if item.data(0, NODE_ROLE)[0] == "build_config")
        self.assertEqual(node.text(0), "Release · ARM64")
        window.property_panel.show_node(window.document.program, "build_config", window.document.program.id)
        self.assertEqual(window.property_panel.table.item(0, 1).text(), "Release")
        window.undo_current()
        self.assertEqual(window.platform_combo.currentText(), "x64")
        window.redo_current()
        self.assertEqual(window.platform_combo.currentText(), "ARM64")
        with tempfile.TemporaryDirectory() as directory:
            window._save_to(Path(directory) / "环境项目.eproj")
            loaded = ProjectDocument.load(window.current_file)
            self.assertEqual(loaded.get_build_configuration().platform, "ARM64")
            with patch("ui.main_window.ProjectTemplateDialog") as dialog_type:
                dialog = dialog_type.return_value
                dialog.exec.return_value = QDialog.DialogCode.Accepted
                dialog.values.return_value = ("console", "未命名项目")
                window.new_project()
            self.assertEqual(window.configuration_combo.currentText(), "Debug")
            self.assertEqual(window.platform_combo.currentText(), "x64")
            self.assertFalse(window.document.dirty)

    def test_refresh_resolves_effective_tools_without_changing_document(self):
        window = self.window
        configuration = window.document.get_build_configuration()
        before = window.document.snapshot().to_dict()
        history = list(window.document.history.past)
        effective = replace(configuration, cmake_path="C:/tools/cmake.exe", cmake_generator="Ninja",
                            platform="native", compiler="C:/tools/g++.exe", debugger="C:/tools/gdb.exe")
        with patch("ui.main_window.resolve_toolchain_configuration", return_value=effective):
            window.refresh_project_tree()
        self.assertEqual(window.build_configuration, effective)
        self.assertEqual(window.document.get_build_configuration(), configuration)
        self.assertEqual(window.document.snapshot().to_dict(), before)
        self.assertEqual(window.document.history.past, history)
        self.assertFalse(window.document.dirty)

    def test_invalid_platform_selection_rolls_back_with_feedback(self):
        before = self.window.document.snapshot().to_dict()
        with patch("ui.main_window.QMessageBox.warning") as warning:
            self.window.platform_combo.setCurrentText("native")
            warning.assert_called_once()
        self.assertEqual(self.window.platform_combo.currentText(), "x64")
        self.assertEqual(self.window.document.snapshot().to_dict(), before)

    def test_debug_entries_do_not_fake_a_running_session(self):
        with patch.object(self.window, "configure_build_environment") as configure, \
             patch("ui.main_window.resolve_executable", return_value=""), \
             patch("ui.main_window.QMessageBox.warning") as warning:
            self.window.run_action.trigger()
            configure.assert_not_called()
            warning.assert_not_called()
        self.assertFalse(self.window.process_runner.active)
        self.assertFalse(self.window.stop_action.isEnabled())
        for action in (self.window.step_over_action, self.window.step_into_action,
                       self.window.break_debug_action):
            self.assertFalse(action.isEnabled())
            self.assertIn("适配器", action.toolTip())
        self.assertIn("未检测到 GDB/LLDB", self.window.output.toPlainText())
        self.window.bottom_dock.hide()
        self.window.show_watch_action.trigger()
        self.assertTrue(self.window.bottom_dock.isVisible())
        self.assertIs(self.window.bottom_tabs.currentWidget(), self.window.output_panel.watch)
        self.assertEqual(self.window.output_panel.watch.rowCount(), 0)

    def test_f5_starts_debugging_without_opening_profile_dialog(self):
        with patch.object(self.window, "configure_build_environment") as configure, \
             patch("ui.main_window.BuildConfigurationDialog") as dialog_type, \
             patch.object(self.window, "_start_debug_session") as start:
            self.window.run_action.trigger()
        configure.assert_not_called()
        dialog_type.assert_not_called()
        start.assert_called_once_with()

    def test_toolchain_detection_failure_preserves_project(self):
        before = self.window.document.snapshot().to_dict()
        with patch("ui.main_window.resolve_toolchain_configuration", side_effect=ValueError("invalid environment")):
            self.window.refresh_project_tree()
        self.assertEqual(self.window.document.snapshot().to_dict(), before)

    def test_explicit_debug_profile_cancel_does_not_launch_or_change_configuration(self):
        before = self.window.document.snapshot().to_dict()
        with patch("ui.main_window.BuildConfigurationDialog.exec", return_value=QDialog.DialogCode.Rejected), \
             patch.object(self.window, "_start_debug_session") as start:
            self.window.configure_build_environment(tab="run")
        start.assert_not_called()
        self.assertEqual(self.window.document.snapshot().to_dict(), before)
        self.assertFalse(self.window._launch_debug_after_config)

    def test_explicit_debug_profile_accept_only_saves_configuration(self):
        configuration = replace(self.window.document.get_build_configuration(), arguments=["launch-argument"])
        with patch("ui.main_window.BuildConfigurationDialog.exec", return_value=QDialog.DialogCode.Accepted), \
             patch("ui.main_window.BuildConfigurationDialog.values", return_value=configuration), \
             patch.object(self.window, "_start_debug_session") as start:
            self.window.configure_build_environment(tab="run")
        start.assert_not_called()
        self.assertEqual(self.window.document.get_build_configuration(), configuration)
        self.assertFalse(self.window._launch_debug_after_config)

    def test_explicit_debug_profile_apply_failure_does_not_launch(self):
        before = self.window.document.snapshot().to_dict()
        with patch("ui.main_window.BuildConfigurationDialog.exec", return_value=QDialog.DialogCode.Accepted), \
             patch.object(self.window, "_apply_build_configuration", return_value=False) as apply_configuration, \
             patch.object(self.window, "_start_debug_session") as start:
            self.window.configure_build_environment(tab="run")
        apply_configuration.assert_called_once()
        start.assert_not_called()
        self.assertEqual(self.window.document.snapshot().to_dict(), before)
        self.assertFalse(self.window._launch_debug_after_config)

    def test_environment_dialog_rejects_bad_input_and_preserves_values(self):
        configuration = BuildConfiguration(arguments=["arg with spaces", ""], environment={"NAME": " value=tail "})
        dialog = BuildConfigurationDialog(configuration, self.window)
        self.assertEqual(dialog.values(), configuration)
        dialog.environment_edit.setPlainText("PATH=one\nPath=two")
        dialog._accept_values()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        self.assertFalse(dialog.error_label.isHidden())
        self.assertIn("重复", dialog.error_label.text())
        dialog.environment_edit.setPlainText("NAME=value")
        dialog.output_dir_edit.setText("../outside")
        dialog._accept_values()
        self.assertIn("相对目录", dialog.error_label.text())
        self.assertEqual(configuration.environment, {"NAME": " value=tail "})
        dialog.deleteLater()

    def test_dialog_cancel_does_not_modify_project_and_accept_records_history(self):
        window = self.window
        before = window.document.snapshot().to_dict()
        with patch("ui.main_window.BuildConfigurationDialog.exec", return_value=QDialog.DialogCode.Rejected):
            window.environment_action.trigger()
        self.assertEqual(window.document.snapshot().to_dict(), before)
        changed = BuildConfiguration(name="Release", environment={"PROJECT_MODE": "dev"})
        with patch("ui.main_window.BuildConfigurationDialog.exec", return_value=QDialog.DialogCode.Accepted), \
             patch("ui.main_window.BuildConfigurationDialog.values", return_value=changed):
            window.environment_action.trigger()
        self.assertEqual(window.document.get_build_configuration(), changed)
        self.assertEqual(window.configuration_combo.currentText(), "Release")

    def test_build_and_generate_use_current_configuration(self):
        window = self.window
        with tempfile.TemporaryDirectory() as directory:
            window.current_file = Path(directory) / "build.eproj"
            configuration = BuildConfiguration(name="Release", platform="ARM64", output_dir="out/native", dry_run=True)
            window._apply_build_configuration(configuration)
            with patch("compiler.build_manager.subprocess.run") as run:
                window.build_action.trigger()
                run.assert_not_called()
            log = window.output_panel.build_log.toPlainText()
            self.assertIn("Release", log)
            self.assertIn("-A ARM64", log)
            self.assertTrue((Path(directory) / "out/native/CMakeLists.txt").exists())
            self.assertFalse(window.process_runner.active)

    def test_program_runs_with_private_environment_and_restores_controls(self):
        window = self.window
        with tempfile.TemporaryDirectory() as directory:
            configuration = BuildConfiguration(executable=sys.executable,
                arguments=["-u", "-c", "import os,sys,time; print(os.environ['EIDE_UI_TEST']); print(sys.argv[1]); time.sleep(0.05)", "hello world"],
                environment={"EIDE_UI_TEST": "private"}, working_directory=directory)
            window._apply_build_configuration(configuration)
            with patch("ui.main_window.QMessageBox.question") as confirm:
                window.start_without_debug_action.trigger()
                confirm.assert_not_called()
            self.assertTrue(window.process_runner.active)
            self.assertTrue(window.stop_action.isEnabled())
            self.assertFalse(window.configuration_combo.isEnabled())
            self.wait_until(lambda: not window.process_runner.active)
            self.assertIn("private\nhello world", window.output.toPlainText())
            self.assertTrue(window.configuration_combo.isEnabled())
            self.assertFalse(window.stop_action.isEnabled())
            self.assertNotIn("EIDE_UI_TEST", os.environ)

    def test_stop_and_restart_existing_program(self):
        window = self.window
        configuration = BuildConfiguration(executable=sys.executable,
            arguments=["-u", "-c", "import time; print('READY'); time.sleep(30)"])
        window._apply_build_configuration(configuration)
        with patch("ui.main_window.QMessageBox.question") as confirm:
            window.start_without_debug_action.trigger()
            confirm.assert_not_called()
        self.wait_until(lambda: "\nREADY\n" in window.output.toPlainText())
        self.assertTrue(window.restart_debug_action.isEnabled())
        window.restart_debug_action.trigger()
        self.wait_until(lambda: window.output.toPlainText().count("\nREADY\n") >= 2)
        window.stop_action.trigger()
        self.wait_until(lambda: not window.process_runner.active)
        self.assertIn("已取消", window.output.toPlainText())

    def test_process_output_preserves_streamed_chunks_and_command_boundaries(self):
        window = self.window
        for kind, target in (("run", window.output), ("build", window.output_panel.build_log)):
            with self.subTest(kind=kind):
                target.clear()
                window._process_kind = kind
                window._on_process_command("first")
                window._on_process_output("REA")
                window._on_process_output("DY\nnext")
                window._on_process_command("second")
                window._on_process_output("done\n")
                self.assertEqual(target.toPlainText(), "[命令] first\nREADY\nnext\n[命令] second\ndone\n")

    def test_toolbar_visibility_and_narrow_layout(self):
        window = self.window
        window.toolbar.toggleViewAction().trigger()
        window.debug_toolbar.toggleViewAction().trigger()
        self.assertFalse(window.toolbar.isVisible())
        self.assertFalse(window.debug_toolbar.isVisible())
        window.reset_layout_action.trigger()
        for width, height in ((1400, 900), (1000, 650), (920, 580)):
            with self.subTest(width=width):
                window.resize(width, height)
                self.application.processEvents()
                self.assertTrue(window.toolbar.isVisible())
                self.assertTrue(window.debug_toolbar.isVisible())
                self.assertEqual(window.width(), width)
                self.assertGreaterEqual(window.editor_stack.width(), 400)
                self.assertGreaterEqual(window.editor_stack.height(), 240)
                self.assertLessEqual(window.toolbar.height(), 40)
                self.assertLessEqual(window.debug_toolbar.height(), 40)
                self.assertFalse(window.toolBarBreak(window.toolbar))
                self.assertTrue(window.toolBarBreak(window.debug_toolbar))
                self.assertEqual(window.toolBarArea(window.toolbar), Qt.ToolBarArea.TopToolBarArea)
                self.assertEqual(window.toolBarArea(window.debug_toolbar), Qt.ToolBarArea.TopToolBarArea)
                self.assertGreater(window.debug_toolbar.geometry().top(), window.toolbar.geometry().bottom())
                self.assertEqual(window.editor_stack.y(), window.debug_toolbar.geometry().bottom() + 1)
                for toolbar in (window.toolbar, window.debug_toolbar):
                    previous_right = -1
                    for action in toolbar.actions():
                        widget = toolbar.widgetForAction(action)
                        if widget is None:
                            continue
                        self.assertTrue(widget.isVisible(), action.text())
                        self.assertTrue(toolbar.rect().contains(widget.geometry()), action.text())
                        self.assertGreater(widget.x(), previous_right, action.text())
                        previous_right = widget.geometry().right()


if __name__ == "__main__":
    unittest.main()

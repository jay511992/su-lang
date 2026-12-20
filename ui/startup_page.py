from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QBoxLayout,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from storage.recent_projects import RecentProjects
from ui import themes
from ui.icons import SolutionIcons


class _ActionCard(QFrame):
    clicked = Signal()

    def __init__(self, title: str, description: str, primary: bool = False, parent=None):
        super().__init__(parent)
        self.setProperty("startupAction", True)
        self.setAccessibleName(title)
        self.setAccessibleDescription(description)
        self.setProperty("primary", primary)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(72)
        button = QPushButton(title)
        button.setObjectName("StartupActionButton")
        button.setProperty("primary", primary)
        button.setToolTip(description)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setIcon(SolutionIcons().icon("new_session" if primary else "source_folder"))
        button.setAccessibleName(title)
        button.clicked.connect(self.clicked)
        hint = self.hint = QLabel(description)
        hint.setObjectName("StartupActionHint")
        hint.setWordWrap(True)
        # The card itself is the action target.  Let clicks on the descriptive
        # text reach QFrame.mousePressEvent instead of being consumed by QLabel.
        hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(3)
        layout.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(hint)

    def set_compact(self, compact: bool) -> None:
        self.hint.setVisible(not compact)
        self.setMinimumHeight(44 if compact else 72)
        self.layout().setContentsMargins(14, 8 if compact else 10, 14, 8 if compact else 10)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class StartupPage(QWidget):
    open_project_requested = Signal(str)
    new_project_requested = Signal()
    check_environment_requested = Signal()

    def __init__(self, history: RecentProjects | None = None, parent=None):
        super().__init__(parent)
        self.history = history or RecentProjects()
        self.setObjectName("StartupPage")
        brand = self.brand = QWidget()
        brand.setObjectName("StartupBrandPanel")
        brand_layout = QVBoxLayout(brand)
        brand_layout.setContentsMargins(30, 34, 28, 30)
        brand_layout.setSpacing(8)
        logo = QLabel("速")
        logo.setObjectName("StartupLogo")
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setFixedSize(58, 58)
        brand_layout.addWidget(logo, 0, Qt.AlignmentFlag.AlignLeft)
        title = QLabel("SuLang IDE")
        title.setObjectName("StartupTitle")
        brand_layout.addWidget(title)
        subtitle = QLabel("速语言开发环境")
        subtitle.setObjectName("StartupSubtitle")
        brand_layout.addWidget(subtitle)
        brand_layout.addSpacing(12)
        description = QLabel("在表格与源码视图之间切换，\n迁移易语言项目，构建 C++ 程序。")
        description.setObjectName("StartupDescription")
        description.setWordWrap(True)
        brand_layout.addWidget(description)
        brand_layout.addStretch(1)
        version = QLabel(f"SuLang IDE · Python {sys.version_info.major}.{sys.version_info.minor}")
        version.setObjectName("StartupVersion")
        brand_layout.addWidget(version)

        content = QWidget()
        content.setObjectName("StartupContentPanel")
        content_layout = self.content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(36, 32, 42, 30)
        content_layout.setSpacing(10)
        heading = QLabel("开始工作")
        heading.setObjectName("StartupHeading")
        heading.setWordWrap(True)
        content_layout.addWidget(heading)
        welcome = self.welcome = QLabel("新建项目，或打开已有项目和源码。")
        welcome.setObjectName("MutedLabel")
        welcome.setWordWrap(True)
        content_layout.addWidget(welcome)

        actions = self.actions_layout = QHBoxLayout()
        actions.setSpacing(10)
        new_card = _ActionCard("新建项目", "选择控制台、窗口或库等模板", True, self)
        new_card.setObjectName("StartupNewProjectCard")
        open_card = _ActionCard("打开项目", "打开 .suproj 项目或 .su 源码", False, self)
        open_card.setObjectName("StartupOpenProjectCard")
        new_card.clicked.connect(self.new_project_requested)
        open_card.clicked.connect(self._open_from_dialog)
        actions.addWidget(new_card)
        actions.addWidget(open_card)
        self.action_cards = (new_card, open_card)
        content_layout.addLayout(actions)

        self.projects = QListWidget()
        self.projects.setObjectName("RecentProjects")
        self.projects.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.projects.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.projects.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._icons = SolutionIcons()
        self.projects.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.projects.itemActivated.connect(self._open_item)
        self.projects.customContextMenuRequested.connect(self._show_context_menu)
        self.projects.currentItemChanged.connect(lambda *_: self._sync_history_actions())
        recent_header = QHBoxLayout()
        recent_title = QLabel("最近项目")
        recent_title.setObjectName("StartupSectionTitle")
        recent_header.addWidget(recent_title)
        recent_header.addStretch(1)
        self.pin_button = QPushButton("固定")
        self.remove_button = QPushButton("移除")
        self.clear_button = QPushButton("清空")
        for button in (self.pin_button, self.remove_button, self.clear_button):
            button.setObjectName("StartupSmallButton")
            button.setAutoDefault(False)
            recent_header.addWidget(button)
        self.pin_button.clicked.connect(self._toggle_pin_selected)
        self.remove_button.clicked.connect(self._remove_selected)
        self.clear_button.clicked.connect(self._clear_history)
        content_layout.addLayout(recent_header)

        footer = QHBoxLayout()
        environment_button = QPushButton("检查开发环境")
        environment_button.setObjectName("StartupFooterButton")
        environment_button.clicked.connect(self.check_environment_requested)
        footer.addWidget(environment_button)
        footer.addStretch(1)
        self.shortcut_hint = QLabel("双击或按 Enter 打开 · Ctrl+N 新建")
        footer.addWidget(self.shortcut_hint)
        content_layout.addWidget(self.projects, 1)
        content_layout.addLayout(footer)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(brand)
        layout.addWidget(content, 1)
        self._update_compact_layout()
        self.refresh()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_compact_layout()

    def _update_compact_layout(self) -> None:
        compact = self.width() < 760
        stacked = self.width() < 600
        self.brand.setVisible(not compact)
        self.shortcut_hint.setVisible(not compact)
        self.welcome.setVisible(not stacked)
        self.content_layout.setContentsMargins(*(16, 16, 16, 12) if compact else (36, 32, 42, 30))
        self.content_layout.setSpacing(8 if compact else 10)
        self.actions_layout.setDirection(QBoxLayout.Direction.TopToBottom if stacked else QBoxLayout.Direction.LeftToRight)
        for card in self.action_cards:
            card.set_compact(stacked)

    def refresh(self) -> None:
        selected_path = self.selected_path()
        self.history.remove_missing()
        self.projects.clear()
        entries = self.history.load()
        if not entries:
            empty = QListWidgetItem("暂无最近项目\n打开或新建项目后，会显示在这里")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            empty.setData(Qt.ItemDataRole.UserRole, "")
            self.projects.addItem(empty)
        for entry in entries:
            path = Path(str(entry["path"]))
            label = f"{'★ ' if entry.get('pinned') else ''}{path.stem or path.name}"
            if not path.exists():
                label += "  · 文件不存在"
            item = QListWidgetItem(f"{label}\n{path.parent}")
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(f"{path}\n双击或按 Enter 打开")
            item.setIcon(self._icons.icon("source_folder"))
            self.projects.addItem(item)
            if selected_path and str(path).casefold() == selected_path.casefold():
                self.projects.setCurrentItem(item)
        self._sync_history_actions()

    def selected_path(self) -> str:
        item = self.projects.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole) or "") if item else ""

    def _sync_history_actions(self) -> None:
        path = self.selected_path()
        self.pin_button.setEnabled(bool(path))
        self.remove_button.setEnabled(bool(path))
        self.clear_button.setEnabled(bool(self.history.load()))
        entry = next((item for item in self.history.load()
                      if str(item["path"]).casefold() == path.casefold()), None)
        self.pin_button.setText("取消固定" if entry and entry.get("pinned") else "固定")

    def _open_from_dialog(self) -> None:
        file_name, _ = QFileDialog.getOpenFileName(
            self, "打开项目或源码", "",
            "SuLang 项目/源码 (*.suproj *.su);;所有文件 (*.*)",
        )
        if file_name:
            self.open_project_requested.emit(file_name)

    def _open_item(self, item: QListWidgetItem) -> None:
        path = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if path:
            if not Path(path).is_file():
                self.history.remove(path)
                self.refresh()
                QMessageBox.warning(self, "项目不存在", f"项目文件已不存在：\n{path}")
                return
            self.open_project_requested.emit(path)

    def _toggle_pin_selected(self) -> None:
        if self.selected_path():
            self.history.toggle_pin(self.selected_path())
            self.refresh()

    def _remove_selected(self) -> None:
        if self.selected_path():
            self.history.remove(self.selected_path())
            self.refresh()

    def _clear_history(self) -> None:
        if not self.history.load():
            return
        answer = QMessageBox.question(self, "清空最近项目", "确定清空所有最近项目记录吗？")
        if answer == QMessageBox.StandardButton.Yes:
            self.history.clear()
            self.refresh()

    def _show_context_menu(self, position: QPoint) -> None:
        item = self.projects.itemAt(position)
        if item is None or not item.data(Qt.ItemDataRole.UserRole):
            return
        self.projects.setCurrentItem(item)
        menu = QMenu(self)
        open_action = menu.addAction("打开项目")
        menu.addSeparator()
        pin_action = menu.addAction("取消固定" if self.pin_button.text() == "取消固定" else "固定项目")
        remove_action = menu.addAction("移除记录")
        chosen = menu.exec(self.projects.viewport().mapToGlobal(position))
        if chosen == open_action:
            self._open_item(item)
        elif chosen == pin_action:
            self._toggle_pin_selected()
        elif chosen == remove_action:
            self._remove_selected()

    def keyPressEvent(self, event) -> None:
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier and event.key() == Qt.Key.Key_N:
            self.new_project_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class StartupWindow(QMainWindow):
    """Standalone VS-style launcher; the full IDE is created on demand."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("StartupWindow")
        self.setWindowTitle("SuLang IDE · 速语言")
        self.resize(980, 620)
        self.setMinimumSize(760, 500)
        self.setFont(QFont("Microsoft YaHei UI", 9))
        self.workspace = None
        self._handoff_to_workspace = False
        themes.set_current_semantic(themes.load_theme_id())
        self.page = StartupPage(RecentProjects(), self)
        self.page.new_project_requested.connect(self._new_project)
        self.page.open_project_requested.connect(self._open_project)
        self.page.check_environment_requested.connect(self._check_environment)
        self.setCentralWidget(self.page)
        self._apply_style()

    def _apply_style(self) -> None:
        themes.apply_theme(self, themes.load_theme_id())

    def _create_workspace(self):
        if self.workspace is None:
            from ui.main_window import MainWindow
            self.workspace = MainWindow()
            self.workspace.installEventFilter(self)
        return self.workspace

    def eventFilter(self, obj, event):
        """当工作区窗口关闭时，恢复启动器显示。"""
        if (obj is self.workspace and event.type() == QEvent.Type.Close
                and not self._handoff_to_workspace and not self.isHidden()):
            QTimer.singleShot(0, self._show_launcher)
        return super().eventFilter(obj, event)

    def _show_launcher(self) -> None:
        """在工作区关闭后重新显示启动器并刷新最近项目。"""
        if (self.workspace is not None and not self.workspace.isVisible()
                and not self._handoff_to_workspace and not self.isVisible()):
            self.page.refresh()
            self.show()
            self.raise_()
            self.activateWindow()

    def _new_project(self) -> None:
        workspace = self._create_workspace()
        if workspace.new_project_from_template(self):
            self._handoff_to_workspace = True
            workspace.show()
            workspace.raise_()
            workspace.activateWindow()
            # The launcher is a temporary window. Close it after the workspace
            # is visible so it cannot remain in the taskbar or receive focus.
            self.close()
        else:
            workspace.hide()
            self.show()
            self.raise_()
            self.activateWindow()

    def _open_project(self, path: str) -> None:
        workspace = self._create_workspace()
        if workspace.open_project_path(path):
            self._handoff_to_workspace = True
            workspace.show()
            workspace.raise_()
            workspace.activateWindow()
            self.close()
        else:
            workspace.hide()
            self.show()
            self.raise_()
            self.activateWindow()

    def _check_environment(self) -> None:
        from compiler.environment import environment_report
        from model.build_configuration import BuildConfiguration
        lines = environment_report(BuildConfiguration(), Path.home())
        QMessageBox.information(self, "开发环境", "\n".join(lines))

    def closeEvent(self, event) -> None:
        if self.workspace is not None and not self._handoff_to_workspace:
            self.workspace.close()
        event.accept()

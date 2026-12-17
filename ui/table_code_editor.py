"""可独立复用的表格模式代码编辑框。

本模块只负责代码编辑交互、流程结构显示和嵌入布局，不读取或提交项目
文档。调用方可直接传入文本；需要持久化时，通过标准文本接口和信号接入
自己的数据模型。
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from math import ceil
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent, QTextBlock, QTextCursor, QTextFormat
from PySide6.QtWidgets import QApplication, QFrame, QPlainTextEdit

from modules.code_formatter import normalize_line_indent
from modules.core_syntax import (
    canonical_flow_command,
    flow_command_table_name,
    normalize_flow_command_line,
    normalize_table_flow_command_line,
)
from modules.flow_commands import (
    FLOW_COMMAND_REGISTRY,
    flow_command_key,
    flow_pair_tail,
    is_flow_start,
)
from ui.code_editor import CodeEditor
from ui.editor_geometry import CURRENT_LINE_BORDER_WIDTH
from ui.flow_guides import build_flow_guides
from ui.source_line_map import FlowEditPolicy, is_flow_only_text

if TYPE_CHECKING:
    from model.editor_settings import EditorSettings
    from modules.syntax_registry import SyntaxRegistry


_FLOW_HEAD_TOKEN = re.compile(
    r"^\s*\.?\s*[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*(?=\s|[（(]|$)"
)
_LOGICAL_INDENT_PROPERTY = int(QTextFormat.Property.UserProperty) + 1
_TERMINAL_EXIT_LINE_PROPERTY = int(QTextFormat.Property.UserProperty) + 2
_SYNTHETIC_EXIT_LINE_PROPERTY = int(QTextFormat.Property.UserProperty) + 3
_JUDGE_START_PROPERTY = int(QTextFormat.Property.UserProperty) + 4


@dataclass(slots=True)
class _FlowHeadEdit:
    """保存表格流程头编辑前的结构锚点，供离行后延迟校验。"""

    start_anchor: QTextCursor
    end_anchor: QTextCursor
    structure_anchors: tuple[QTextCursor, ...]
    tail_command: str


def _complete_flow_head_command(text: str) -> str:
    """返回格式完整的流程头命令；格式不完整时返回空字符串。"""
    layout = build_flow_guides([text])
    if not layout.rows or layout.rows[0].role != "start":
        return ""
    command = layout.rows[0].command
    if not is_flow_start(command):
        return ""
    match = _FLOW_HEAD_TOKEN.match(text)
    if match is None:
        return ""
    arguments = text[match.end():].strip()
    if not arguments or arguments[0] not in {"(", "（"}:
        return ""

    pairs = {")": "(", "）": "（", "]": "[", "】": "【", "}": "{"}
    stack: list[str] = []
    quote = ""
    escaped = False
    end_index = -1
    for index, character in enumerate(arguments):
        if quote:
            if escaped:
                escaped = False
            elif character == "\\" and quote in {'"', "'"}:
                escaped = True
            elif character == quote:
                quote = ""
            continue
        if character in {'"', "'", "“", "‘"}:
            quote = {"“": "”", "‘": "’"}.get(character, character)
        elif character in "(（[【{":
            stack.append(character)
        elif character in pairs:
            if not stack or stack[-1] != pairs[character]:
                return ""
            stack.pop()
            if not stack:
                end_index = index
                break
    if quote or stack or end_index < 0:
        return ""
    remainder = arguments[end_index + 1:].strip()
    if remainder and not remainder.startswith(("//", "'")):
        return ""
    return command


class TableCodeEditor(CodeEditor):
    """面向表格或组合页面的轻量代码编辑框。"""

    activated = Signal()
    draft_changed = Signal()

    def __init__(
        self,
        syntax_registry: SyntaxRegistry | None = None,
        *,
        embedded: bool = True,
        language: str = "sulang",
        parent=None,
    ) -> None:
        # 基类初始化会计算行号栏宽度，并通过虚方法读取表格显示策略；
        # 因此嵌入状态必须先于 ``CodeEditor.__init__`` 建立。
        self._embedded = bool(embedded)
        super().__init__(syntax_registry, show_flow_guides=language == "sulang", language=language, parent=parent)
        self._flow_head_edit: _FlowHeadEdit | None = None
        self._flow_body_transaction_depth = 0
        self._validating_flow_head = False
        self._flow_head_validation_timer = QTimer(self)
        self._flow_head_validation_timer.setSingleShot(True)
        self._flow_head_validation_timer.setInterval(0)
        self._flow_head_validation_timer.timeout.connect(
            self._validate_pending_flow_head
        )
        self.delegate_history = True
        self.setObjectName("TableCodeEditor")
        self.setAccessibleName("表格代码编辑框")
        # 右键菜单由组合代码页统一提供，避免显示 QPlainTextEdit 默认菜单。
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self._fitting_embedded_content = False
        self._maintaining_terminal_exit_line = False
        # 末尾占位行通常不会因普通字符输入改变；缓存上次检查结果，
        # 避免每个按键都从首块扫描整篇文档。
        self._terminal_exit_check_key: tuple[object, ...] | None = None
        self._terminal_exit_marked_blocks: tuple[QTextBlock, ...] | None = None
        self._selection_controller = None
        # 同一版本的重复尺寸通知共用高度；文字、字体和换行宽度变化均失效。
        self._visible_height_cache_key: tuple[object, ...] | None = None
        self._visible_height_cache = 0.0
        # 流程布局源码按编辑器行缓存；普通单字符输入只更新当前块。
        self._source_lines_cache: list[str] | None = None
        self._source_lines_cache_dirty: set[int] = set()

        if self.embedded:
            # 结构化代码页的行号栏由父级统一绘制，正文必须从共享栏边缘
            # 直接开始；QPlainTextEdit 默认的一像素 frame 会留下明显缝隙。
            self.setFrameShape(QFrame.Shape.NoFrame)
            # 主题中的通用 QPlainTextEdit padding 只适用于普通编辑器，
            # 嵌入正文不能继承它，否则行号栏与代码块之间会留下空白带。
            self.setStyleSheet(self.styleSheet() + "QPlainTextEdit { padding: 0; }")
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            # 首尾边框画在文字外侧，安全间距必须在可绘制的文档区域内。
            self._apply_embedded_edge_spacing()
            self.document().documentLayout().documentSizeChanged.connect(
                self.fit_embedded_content
            )

        # 表格正文的候选和实际文本均不显示源码点前缀。
        self.set_completion_entries(
            self.syntax_registry.completion_entries(flow_source_prefix=False)
        )

        self.blockCountChanged.connect(self.fit_embedded_content)
        self.flow_layout_changed.connect(self.fit_embedded_content)
        self.textChanged.connect(self.draft_changed)
        self.cursorPositionChanged.connect(self._schedule_flow_head_validation)

    def set_selection_controller(self, controller) -> None:
        """接入组合代码页的跨控件选择协调器。"""
        self._selection_controller = controller
        register = getattr(controller, "register_context_menu_widget", None)
        if callable(register):
            register(self)
            register(self.viewport())

    def _selection_key_handled(self, event) -> bool:
        controller = self._selection_controller
        return bool(
            controller is not None
            and controller.handle_selection_key(self, event)
        )

    @property
    def embedded(self) -> bool:
        """返回编辑框是否嵌入表格组合页面。"""
        return self._embedded

    @property
    def table_mode_enabled(self) -> bool:
        """保留现有调用接口，表格结构策略仅在嵌入模式启用。"""
        return self.embedded

    def display_line_number(self, block_number: int) -> int:
        """表格模式的永久隐藏结构行不占用左侧可见编号。"""
        if not self.embedded:
            return super().display_line_number(block_number)
        display_row = self.source_line_map.display_row(block_number)
        if display_row is None:
            display_row = block_number
        return self._first_display_line_number + display_row

    def line_number_span(self) -> int:
        """返回表格正文实际占用的连续显示编号数量。"""
        if not self.embedded:
            return super().line_number_span()
        # 末尾受保护输入行虽然不写入源码，但在界面中可见且可输入，
        # 必须占用连续行号，避免代码框底部再次出现无行号空行。
        return max(1, self.source_line_map.display_count())

    def source_line_span(self) -> int:
        """界面专用的末尾占位行不占用持久化源码行号。"""
        count = super().source_line_span()
        last = self.document().lastBlock()
        if (
            self.embedded
            and self._is_terminal_exit_block(last)
            and bool(last.blockFormat().property(_SYNTHETIC_EXIT_LINE_PROPERTY))
            and not last.text()
        ):
            count -= 1
        return max(1, count)

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        super().apply_editor_settings(settings)
        if self.embedded:
            self._apply_embedded_edge_spacing()
        self.fit_embedded_content()

    def _embedded_edge_spacing(self) -> int:
        """返回正文首尾边框与相邻内容之间的固定间隔。"""
        return 2 if self.embedded else 0

    def _apply_embedded_edge_spacing(self) -> None:
        """边框外保留 2px 间隔，边框自身也纳入文档可绘制区域。"""
        if not self.embedded:
            return
        edge = self._embedded_edge_spacing()
        self.document().setDocumentMargin(edge + CURRENT_LINE_BORDER_WIDTH)
        margins = self.viewportMargins()
        if not margins.top() and not margins.bottom():
            return
        self.setViewportMargins(
            margins.left(), 0, margins.right(), 0,
        )

    def _visible_document_height(self) -> float:
        """返回 Qt 实际排版后的可见文本块总高度。"""
        layout = self.document().documentLayout()
        spacing = float(getattr(layout, "line_spacing", self.editor_settings.line_spacing))
        key = (
            self.viewport().width(), self.font().toString(),
            self.lineWrapMode(), self.document().documentMargin(),
            layout.documentSize().height(),
            self.document().blockCount(),
            frozenset(self._hidden_flow_rows),
            round(spacing, 3),
            self.fontMetrics().lineSpacing(),
        )
        if key == self._visible_height_cache_key:
            return self._visible_height_cache
        height = 0.0
        block = self.document().firstBlock()
        while block.isValid():
            if block.isVisible():
                height += self.blockBoundingRect(block).height()
            block = block.next()
        value = max(float(self.fontMetrics().lineSpacing()), height)
        self._visible_height_cache_key = key
        self._visible_height_cache = value
        return value

    def fit_embedded_content(self, *_args) -> None:
        """让嵌入编辑框完整容纳可见代码行，不保留内部滚动范围。"""
        if not self.embedded or self._fitting_embedded_content:
            return
        self._fitting_embedded_content = True
        try:
            margins = self.contentsMargins()
            viewport_margins = self.viewportMargins()
            # 首尾使用固定文档边距；保留 Qt 原生布局需要的一个安全像素，
            # 避免多行中文在 Windows 上出现一行内部滚动范围。
            target_height = ceil(
                self._visible_document_height()
                # 末行块高度已包含文档下边距，顶部偏移需单独计入。
                + self.document().documentMargin()
                + margins.top()
                + margins.bottom()
                + viewport_margins.top()
                + viewport_margins.bottom()
                + 1
            )
            if self.height() != target_height:
                self.setFixedHeight(target_height)
            if self.verticalScrollBar().value():
                self.verticalScrollBar().setValue(0)
        finally:
            self._fitting_embedded_content = False

    def setPlainText(self, text: str) -> None:
        self._flow_head_validation_timer.stop()
        self._flow_head_edit = None
        self._terminal_exit_check_key = None
        self._terminal_exit_marked_blocks = None
        self._visible_height_cache_key = None
        self._source_lines_cache = None
        self._source_lines_cache_dirty.clear()
        if self.embedded:
            visible_text, logical_indents = self._split_logical_indents(text)
            self._load_plain_text(visible_text)
            self._set_logical_indents(logical_indents)
            self._force_rebuild_flow_guides()
            self._ensure_terminal_exit_line(merge_previous=False)
        else:
            self._load_plain_text(text)
        self._ensure_flow_body_lines(merge_previous=False)
        if self.embedded:
            self._project_judge_head_labels()
        # 逻辑缩进和判断标签投影会修改 QTextBlock，最终文本准备好后再着色。
        self._rehighlight_loaded_text()
        # 逻辑缩进和正文占位都属于载入基线，不产生独立撤销记录。
        self.document().clearUndoRedoStacks()
        self.document().setModified(False)
        self.fit_embedded_content()

    def to_source_text(self) -> str:
        """返回按行状态还原缩进后的源码文本。"""
        if not self.embedded:
            return self.toPlainText()
        return self._document_source_text(omit_synthetic_exit=True)

    def source_after_deleting_rows(self, first_row: int, last_row: int) -> str:
        """预览整行删除结果，供组合选区在文档事务内提交，不修改控件。"""
        self._flush_pending_flow_layout()
        lines = self.to_source_text().split("\n")
        if first_row >= len(lines):
            return "\n".join(lines)
        first_row = max(0, first_row)
        last_row = max(first_row, min(last_row, len(lines) - 1))
        if self.embedded:
            # 选中命令头的整行等同选中该流程块，包含隐藏分支及配对尾部。
            last_row = max([
                last_row,
                *(tail for head, tail in self._flow_layout.fold_ranges.items()
                  if first_row <= head <= last_row),
            ])
            document = self.document()
            first = document.findBlockByNumber(first_row)
            last = document.findBlockByNumber(last_row)
            protected = self._protected_flow_structure_rows(
                first.position(), last.position() + last.length() - 1,
            )
        else:
            protected = set()
        remaining = [
            line for number, line in enumerate(lines)
            if number < first_row or number > last_row or number in protected
        ]
        if self.embedded:
            # 空分支及以嵌套流程收尾的分支仍需输入行；与控件载入规则一致。
            layout = build_flow_guides(remaining)
            for head, after in sorted(layout.body_blank_insertions,
                                      key=lambda item: (item[1], -item[0]), reverse=True):
                remaining.insert(after + 1, " " * layout.rows[head].next_indent)
        return "\n".join(remaining)

    def copy(self) -> None:
        """嵌入表格正文复制时输出带缩进和流程点前缀的易源码。"""
        controller = self._selection_controller
        if controller is not None and controller.has_composite_selection():
            controller.copy_composite_selection()
            return
        if not self.embedded or not self.textCursor().hasSelection():
            super().copy()
            return
        source = self._selected_source_text()
        if source:
            QApplication.clipboard().setText(source)

    def cut(self) -> None:
        """剪切正文时复制易源码，并沿用结构删除保护。"""
        controller = self._selection_controller
        if controller is not None and controller.has_composite_selection():
            controller.cut_composite_selection()
            return
        if not self.textCursor().hasSelection():
            super().cut()
            return
        if self.isReadOnly():
            self.copy()
            return
        self.copy()
        self.delete_selected_text()

    def delete_selected_text(self) -> None:
        """通过正常按键路径删除正文选区，保留流程和撤销规则。"""
        if self.isReadOnly() or not self.textCursor().hasSelection():
            return
        self.keyPressEvent(QKeyEvent(
            QKeyEvent.Type.KeyPress,
            Qt.Key.Key_Delete,
            Qt.KeyboardModifier.NoModifier,
        ))

    def paste(self) -> None:
        """组合选区粘贴交给页面协调器，其余情况沿用文本编辑器。"""
        controller = self._selection_controller
        if (
            controller is not None
            and controller.should_handle_composite_paste(
                self,
                QApplication.clipboard().text(),
            )
        ):
            controller.paste_composite_selection(self)
            return
        super().paste()

    def undo(self) -> None:
        """撤销正文后同步重建流程结构显示。"""
        super().undo()
        self._flow_head_validation_timer.stop()
        self._flow_head_edit = None
        self._force_rebuild_flow_guides()

    def redo(self) -> None:
        """重做正文后同步重建流程结构显示。"""
        super().redo()
        self._flow_head_validation_timer.stop()
        self._flow_head_edit = None
        self._force_rebuild_flow_guides()

    def _selected_source_text(self) -> str:
        """把当前文本选区投影为可独立粘贴的易源码片段。"""
        cursor = self.textCursor()
        if not cursor.hasSelection():
            return ""
        start = cursor.selectionStart()
        end = cursor.selectionEnd()
        document = self.document()
        first = document.findBlock(start)
        last = document.findBlock(end)
        if end > start and last.isValid() and end == last.position():
            last = last.previous()
        if not first.isValid() or not last.isValid():
            return ""

        lines: list[str] = []
        block = first
        while block.isValid() and block.blockNumber() <= last.blockNumber():
            if not (
                self._is_terminal_exit_block(block)
                and bool(block.blockFormat().property(_SYNTHETIC_EXIT_LINE_PROPERTY))
                and not block.text()
            ):
                local_start = max(0, start - block.position()) if block == first else 0
                local_end = min(len(block.text()), end - block.position()) if block == last else len(block.text())
                text = block.text()[local_start:max(local_start, local_end)]
                if local_start == 0:
                    text = normalize_flow_command_line(
                        self._logical_indent_text(block) + self._judge_source_label(block, text)
                    )
                lines.append(text)
            block = block.next()
        return "\n".join(lines)

    def _document_source_text(self, *, omit_synthetic_exit: bool) -> str:
        """生成源码投影，可选择排除只用于界面输入的末尾占位行。"""
        lines: list[str] = []
        block = self.document().firstBlock()
        while block.isValid():
            if (
                omit_synthetic_exit
                and self._is_terminal_exit_block(block)
                and bool(
                    block.blockFormat().property(_SYNTHETIC_EXIT_LINE_PROPERTY)
                )
                and not block.text()
            ):
                block = block.next()
                continue
            lines.append(normalize_flow_command_line(
                self._logical_indent_text(block) + self._judge_source_label(block, block.text())
            ))
            block = block.next()
        return "\n".join(lines)

    @staticmethod
    def _split_logical_indents(text: str) -> tuple[str, list[str]]:
        """移除表格正文的物理缩进，并返回逐行逻辑缩进列。"""
        visible_lines: list[str] = []
        logical_indents: list[str] = []
        for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            leading_length = len(line) - len(line.lstrip())
            indent = line[:leading_length]
            visible = line[leading_length:] if line.strip() else ""
            # 载入阶段只移除表格不显示的流程命令前导点；参数括号及空格
            # 原样保留，用户输入、补全和保存路径再统一使用英文代码符号。
            match = re.match(r"^\.?(?P<name>[^\s（(]+)", visible)
            command = canonical_flow_command(match.group("name")) if match else ""
            if command and visible.startswith("."):
                visible = visible[1:]
            visible_lines.append(visible)
            logical_indents.append(indent)
        return "\n".join(visible_lines), logical_indents

    def _set_logical_indents(self, logical_indents: list[str]) -> None:
        """把源码缩进写入 QTextBlock 状态，不占用可编辑字符。"""
        block = self.document().firstBlock()
        row = 0
        while block.isValid():
            block_format = block.blockFormat()
            block_format.setProperty(
                _LOGICAL_INDENT_PROPERTY,
                logical_indents[row] if row < len(logical_indents) else "",
            )
            cursor = QTextCursor(block)
            cursor.setBlockFormat(block_format)
            block = block.next()
            row += 1

    @staticmethod
    def _logical_indent_text(block) -> str:
        if not block.isValid():
            return ""
        value = block.blockFormat().property(_LOGICAL_INDENT_PROPERTY)
        return value if isinstance(value, str) else ""

    @classmethod
    def _logical_indent(cls, block) -> int:
        return len(cls._logical_indent_text(block).expandtabs(4))

    @staticmethod
    def _set_block_logical_indent(block, indent: str) -> None:
        if not block.isValid():
            return
        block_format = block.blockFormat()
        block_format.setProperty(_LOGICAL_INDENT_PROPERTY, str(indent))
        cursor = QTextCursor(block)
        cursor.setBlockFormat(block_format)

    def _layout_source_text(self) -> str:
        """按行状态生成流程布局输入，文档显示仍不包含缩进空格。"""
        if not self.embedded:
            return self.toPlainText()
        return "\n".join(self._layout_source_lines())

    def _document_contents_changed(self, position: int, removed: int, added: int) -> None:
        """记录源码投影受影响的块；跨行修改时放弃旧缓存。"""
        self._visible_height_cache_key = None
        source_lines_cache = getattr(self, "_source_lines_cache", None)
        if source_lines_cache is None:
            return
        document = self.document()
        if len(source_lines_cache) != document.blockCount():
            self._source_lines_cache = None
            return
        first = document.findBlock(position)
        last = document.findBlock(min(position + added, document.characterCount() - 1))
        if first.isValid() and last.isValid():
            self._source_lines_cache_dirty.update(range(first.blockNumber(), last.blockNumber() + 1))

    def _layout_source_lines(self) -> list[str]:
        """返回流程布局源码行，并复用未变化行的投影结果。"""
        document = self.document()
        # 编辑事务内 Qt 会推迟 contentsChange；此时按真实块状态读取，
        # 不以当前光标猜测修改范围，确保跨行替换和块格式修改正确。
        if self._flow_body_transaction_depth:
            self._source_lines_cache = None
        if self._source_lines_cache is None or len(self._source_lines_cache) != document.blockCount():
            self._source_lines_cache = self._document_source_text(
                omit_synthetic_exit=False,
            ).split("\n")
            self._source_lines_cache_dirty.clear()
            return self._source_lines_cache
        for number in tuple(self._source_lines_cache_dirty):
            block = document.findBlockByNumber(number)
            if not block.isValid():
                self._source_lines_cache = None
                return self._layout_source_lines()
            self._source_lines_cache[number] = normalize_flow_command_line(
                self._logical_indent_text(block)
                + self._judge_source_label(block, block.text())
            )
        self._source_lines_cache_dirty.clear()
        return self._source_lines_cache

    def resizeEvent(self, event) -> None:
        width_changed = event.oldSize().width() != event.size().width()
        super().resizeEvent(event)
        if width_changed:
            self.fit_embedded_content()

    def wheelEvent(self, event) -> None:
        if self.embedded:
            # 编辑框已完整展开，滚轮继续交给外层组合页面。
            self.verticalScrollBar().setValue(0)
            event.ignore()
            return
        super().wheelEvent(event)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self.activated.emit()

    def mousePressEvent(self, event) -> None:
        controller = self._selection_controller
        if controller is not None:
            controller.selection_mouse_press(
                self,
                event.globalPosition().toPoint(),
                event.modifiers(),
            )
        super().mousePressEvent(event)
        if controller is not None:
            controller.selection_mouse_pressed(
                self,
                event.globalPosition().toPoint(),
                event.modifiers(),
            )

    def mouseMoveEvent(self, event) -> None:
        super().mouseMoveEvent(event)
        controller = self._selection_controller
        if controller is not None and event.buttons() & Qt.MouseButton.LeftButton:
            controller.selection_mouse_move(
                self,
                event.globalPosition().toPoint(),
            )

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        controller = self._selection_controller
        if controller is not None:
            controller.selection_mouse_release(
                self,
                event.globalPosition().toPoint(),
            )

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self._validate_pending_flow_head()

    def keyPressEvent(self, event) -> None:
        """把行首缩进按键写入行状态，避免重新产生可编辑空格。"""
        if self._is_variable_shortcut(event):
            handler = getattr(self._selection_controller, "handle_variable_shortcut", None)
            if callable(handler) and handler(self, event):
                return
        if self._selection_key_handled(event):
            return
        if self._is_selection_delete_shortcut(event):
            self.delete_selected_text()
            event.accept()
            return
        if not self.isReadOnly() and event.key() in {Qt.Key.Key_Backspace, Qt.Key.Key_Delete}:
            self._flush_pending_flow_layout()
        if self._protect_terminal_exit_line_from_delete(event):
            return
        self._expand_selected_flow_group_for_delete(event)
        if self._delete_selection_preserving_flow_structure(event):
            return
        if self._enter_flow_head_body(event):
            return
        if self._edit_logical_indent(event):
            return
        if (
            not self.isReadOnly() and event.text()
            and event.key() not in {Qt.Key.Key_Backspace, Qt.Key.Key_Delete}
            and self._needs_flow_body_edit_transaction()
            and not event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
        ):
            # 填入流程占位行时，把用户输入和占位维护放进同一事务；
            # Qt 原生逐字插入无法仅靠 joinPreviousEditBlock 可靠合并。
            with self._flow_body_edit_transaction():
                super().keyPressEvent(event)
            return
        super().keyPressEvent(event)

    def _is_variable_shortcut(self, event) -> bool:
        """只在 Ctrl+L 时查询组合页，普通输入不遍历函数编辑块。"""
        if (
            event.key() != Qt.Key.Key_L
            or event.modifiers() != Qt.KeyboardModifier.ControlModifier
        ):
            return False
        can_handle = getattr(self._selection_controller, "can_handle_variable_shortcut", None)
        return bool(callable(can_handle) and can_handle(self))

    def event(self, event):
        """让表格正文优先接收局部变量插入和选区删除快捷键。"""
        if event.type() == QEvent.Type.ShortcutOverride and (
            self._is_variable_shortcut(event) or self._is_selection_delete_shortcut(event)
        ):
            event.accept()
            return True
        return super().event(event)

    def _is_selection_delete_shortcut(self, event) -> bool:
        return (
            event.key() == Qt.Key.Key_F10
            and event.modifiers() == Qt.KeyboardModifier.NoModifier
            and self.embedded
            and not self.isReadOnly()
            and self.textCursor().hasSelection()
        )

    def _input_body_indent(self, block) -> str | None:
        """输入前补齐表格正文缺失的逻辑缩进，避免后续行被解析到分支外。"""
        if not self.embedded or not block.isValid() or self._is_embedded_or_comment(block):
            return None
        row = self._flow_row_for_block(block.blockNumber())
        if row.role != "body" or row.minimum_indent <= 0:
            return None
        leading = block.text()[:len(block.text()) - len(block.text().lstrip())]
        indent = self._logical_indent_text(block)
        if len((indent + leading).expandtabs(4)) >= row.minimum_indent:
            return None
        # 实际前导空格随后仍由规范化吸收，不能在这里重复计入逻辑缩进。
        return " " * max(0, row.minimum_indent - len(leading.expandtabs(4)))

    def _needs_flow_body_edit_transaction(self) -> bool:
        """缩进修复及流程占位维护与触发它们的用户输入共用撤销事务。"""
        block = self.document().findBlock(self.textCursor().selectionStart())
        return (
            self._is_required_flow_blank_line(block) or self._is_terminal_exit_block(block)
            or self._input_body_indent(block) is not None
        )

    @contextmanager
    def _flow_body_edit_transaction(self) -> Iterator[None]:
        """把输入和流程占位维护合并为一次撤销，并标记布局需立即同步。"""
        transaction = QTextCursor(self.document())
        transaction.beginEditBlock()
        self._flow_body_transaction_depth += 1
        try:
            # 使用输入前仍有效的分支边界；先写回缩进，让粘贴、输入法和
            # 补全生成的新行继承正确层级，选区替换也按选区起点归属。
            if not self.isReadOnly():
                block = self.document().findBlock(self.textCursor().selectionStart())
                indent = self._input_body_indent(block)
                if indent is not None:
                    self._set_block_logical_indent(block, indent)
            yield
        finally:
            self._flow_body_transaction_depth -= 1
            transaction.endEditBlock()

    def inputMethodEvent(self, event) -> None:
        if event.commitString() and self._needs_flow_body_edit_transaction():
            with self._flow_body_edit_transaction():
                super().inputMethodEvent(event)
            return
        super().inputMethodEvent(event)

    def _insert_completion(self, text: str, cursor_offset: int = 0, category: str = "") -> None:
        with self._flow_body_edit_transaction():
            super()._insert_completion(text, cursor_offset, category)
            if self.embedded:
                self._project_judge_head_labels()
                # 表格模式会在候选插入后把“判断开始”投影为“判断”，
                # 该次块文本替换可能发生在基类局部高亮之后；投影完成后
                # 再局部重绘一次，确保候选最终文本立即使用正确颜色。
                self._rehighlight_completion_range()

    @staticmethod
    def _judge_source_label(block, text: str) -> str:
        """表格的判断头显示为判断，源码仍保留独立判断开始语义。"""
        if block.blockFormat().property(_JUDGE_START_PROPERTY):
            return re.sub(r"^判断(?=\s|[（(]|$)", "判断开始", text, count=1)
        return text

    def _project_judge_head_labels(self) -> None:
        """将源码判断头投影为表格标签，语义标记随块格式参与撤销。"""
        block = self.document().firstBlock()
        changed = False
        while block.isValid():
            match = re.match(r"^判断开始(?=\s|[（(]|$)", block.text())
            if (block.blockFormat().property(_JUDGE_START_PROPERTY)
                    and not re.match(r"^判断(?:开始)?(?=\s|[（(]|$)", block.text())):
                # 新段落会继承块格式，普通正文不能继承判断头的源码身份。
                edit = QTextCursor(block)
                fmt = edit.blockFormat()
                fmt.clearProperty(_JUDGE_START_PROPERTY)
                edit.setBlockFormat(fmt)
            if match:
                edit = QTextCursor(block)
                fmt = edit.blockFormat()
                fmt.setProperty(_JUDGE_START_PROPERTY, True)
                edit.setBlockFormat(fmt)
                edit.setPosition(block.position() + 2)
                edit.setPosition(block.position() + 4, QTextCursor.MoveMode.KeepAnchor)
                edit.removeSelectedText()
                changed = True
            block = block.next()
        if changed:
            self._force_rebuild_flow_guides()

    def insertPlainText(self, text: str) -> None:
        if text and self._needs_flow_body_edit_transaction():
            with self._flow_body_edit_transaction():
                super().insertPlainText(text)
            return
        super().insertPlainText(text)

    def insertFromMimeData(self, source) -> None:
        """把粘贴文本和逻辑缩进吸收合并为一次撤销操作。"""
        if not source.hasText():
            super().insertFromMimeData(source)
            return
        with self._flow_body_edit_transaction():
            super().insertFromMimeData(source)

    def stop_deferred_updates(self) -> None:
        self._flow_head_validation_timer.stop()
        self._flow_head_edit = None
        super().stop_deferred_updates()

    def _source_mapping_embedded(self) -> bool:
        return self.embedded

    def _source_mapping_lines(self) -> list[str]:
        return self._layout_source_text().split("\n")

    def _post_edit_cursor_sync(
        self,
        event=None,
        *,
        first_row: int | None = None,
        last_row: int | None = None,
        preserve_whitespace: bool = False,
        normalize_range: bool = False,
    ) -> None:
        """同步编辑结果，并保证末尾流程始终保留可输入的外层行。"""
        # 粘贴或补行事务尚未结束时 textChanged 可能被 Qt 延迟，先读取
        # 当前文档，避免使用旧分支边界规范化正文或漏补外层输入行。
        if self._flow_body_transaction_depth:
            self._refresh_flow_guides(immediate=True)
        super()._post_edit_cursor_sync(
            event,
            first_row=first_row,
            last_row=last_row,
            preserve_whitespace=preserve_whitespace,
            normalize_range=normalize_range,
        )
        if self._flow_body_transaction_depth:
            self._refresh_flow_guides(immediate=True)
        self._ensure_flow_body_lines(merge_previous=True)
        self._ensure_terminal_exit_line(merge_previous=True)

    def _ensure_flow_body_lines(self, *, merge_previous: bool) -> None:
        """仅为空分支或末行是嵌套流程尾的分支补充输入行。"""
        if self.isReadOnly() or self._flow_head_edit is not None:
            return
        document = self.document()
        # 未输入完整的孤立流程头仍是草稿，不提前补行或重复重建布局。
        missing = tuple(
            (number, after) for number, after in self._flow_layout.body_blank_insertions
            if (
                self._flow_row_for_block(number).role != "start"
                or number in self._flow_layout.fold_ranges
                or _complete_flow_head_command(document.findBlockByNumber(number).text())
            )
        )
        if not missing:
            return
        current = self.textCursor()
        if not current.hasSelection():
            current.setKeepPositionOnInsert(True)
        replacement = None
        edit = QTextCursor(document)
        if merge_previous and document.isUndoAvailable():
            edit.joinPreviousEditBlock()
        else:
            edit.beginEditBlock()
        try:
            # 从下往上插入；同一位置先插外层，再插内层，保持正确缩进顺序。
            for number, after in sorted(missing, key=lambda item: (item[1], -item[0]), reverse=True):
                preceding = document.findBlockByNumber(after)
                row = self._flow_row_for_block(number)
                next_block = preceding.next()
                move_into_body = (
                    merge_previous and next_block.isValid() and current.block() == next_block
                    and not current.hasSelection()
                    and current.position() <= self._line_indent_boundary(next_block)
                )
                edit.setPosition(preceding.position())
                edit.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                edit.insertBlock()
                if self.embedded:
                    block_format = edit.blockFormat()
                    block_format.setProperty(_LOGICAL_INDENT_PROPERTY, " " * row.next_indent)
                    block_format.clearProperty(_TERMINAL_EXIT_LINE_PROPERTY)
                    block_format.clearProperty(_SYNTHETIC_EXIT_LINE_PROPERTY)
                    edit.setBlockFormat(block_format)
                else:
                    edit.insertText(" " * row.next_indent)
                if move_into_body:
                    replacement = QTextCursor(edit)
        finally:
            edit.endEditBlock()
        current.setKeepPositionOnInsert(False)
        self.setTextCursor(replacement if replacement is not None else current)
        self._force_rebuild_flow_guides()

    def _refresh_flow_guides(self, immediate: bool = False) -> None:
        if not self.embedded:
            super()._refresh_flow_guides(immediate)
            return
        text = self._layout_source_text()
        if text != self._flow_text and self._collapsed_flow_starts:
            self._collapsed_flow_starts.clear()
            self._force_full_flow_refresh = True
        if text == self._flow_text and self._pending_flow_text is None:
            return
        self._pending_flow_text = text
        if not immediate:
            if self._completion_input or getattr(self, "_syncing_edit", False):
                return
            self._flow_timer.start()
            return
        self._flow_timer.stop()
        self._apply_flow_guides()

    def _structural_hidden_commands(self) -> frozenset[str]:
        return (
            FLOW_COMMAND_REGISTRY.flow_only_table_commands()
            if self.embedded
            else frozenset()
        )

    def _flow_only_text_fallback(
        self,
        text: str,
        block_number: int | None = None,
    ) -> bool:
        """布局延迟时只继续隐藏原本已配对的结构行。"""
        if not self.embedded or not is_flow_only_text(text):
            return False
        if block_number is None or not 0 <= block_number < len(self._flow_layout.rows):
            return False
        row = self._flow_layout.rows[block_number]
        return bool(
            row.role in {"branch", "tail"}
            and row.lane >= 0
            and row.command in FLOW_COMMAND_REGISTRY.flow_only_table_commands()
        )

    def _delete_blank_flow_line_enabled(self) -> bool:
        # 独立正文和嵌入正文都属于表格代码框，统一采用块内空行语义。
        return True

    def _aligned_body_shift(self, block, row) -> float:
        """表格文档已无缩进字符，只保留流程层级对应的视觉槽位。"""
        if not self.embedded:
            return super()._aligned_body_shift(block, row)
        if row.role not in {"body", "start", "branch", "tail"} or not row.lane_indents:
            return 0.0
        return -self._flow_visual_indent(block.blockNumber(), row)

    def _line_indent_boundary(self, block) -> int:
        """表格正文没有物理缩进占位，光标可从首字符开始。"""
        if self.embedded and block.isValid():
            return block.position()
        return super()._line_indent_boundary(block)

    def _enter_flow_head_body(self, event) -> bool:
        """处理完整流程命令头回车，并区分行首分行与命令确认。"""
        if (
            not self.embedded
            or self.isReadOnly()
            or event.key() not in {Qt.Key.Key_Return, Qt.Key.Key_Enter}
            or self._completer.popup().isVisible()
        ):
            return False
        modifiers = event.modifiers()
        if modifiers & ~Qt.KeyboardModifier.KeypadModifier:
            return False

        cursor = self.textCursor()
        block = cursor.block()
        if cursor.hasSelection() or not block.isValid():
            return False
        row_number = block.blockNumber()
        row = self._flow_row_for_block(row_number)
        if row.role != "start" or not _complete_flow_head_command(block.text()):
            return False
        if cursor.positionInBlock() == 0:
            self._insert_line_before_flow_head(event, block)
            return True
        # 回车确认命令头时顺便清理尚未形成代码内容的行尾空白；后续
        # 无论复用正文还是新建正文，都从规范化后的命令头继续。
        self._normalize_line_at_cursor()
        block = self.textCursor().block()

        end_number = self._flow_layout.fold_ranges.get(row_number)
        next_block = block.next()
        next_row = (
            self._flow_row_for_block(next_block.blockNumber())
            if next_block.isValid()
            else None
        )
        has_existing_body = bool(
            end_number is not None
            and next_block.isValid()
            and next_block.blockNumber() <= end_number
            and not (
                next_row is not None
                and next_row.lane == row.lane
                and next_row.role in {"branch", "tail"}
            )
        )
        if has_existing_body:
            # 折叠状态下按回车应直接展开并进入正文，不能把光标留在
            # 命令头或送入仍隐藏的文本块。
            if row_number in self._collapsed_flow_starts:
                self._collapsed_flow_starts.remove(row_number)
                self._apply_flow_fold_visibility()
            self.setTextCursor(QTextCursor(next_block))
            self.ensureCursorVisible()
            event.accept()
            return True

        # 头部后紧接分支/尾部或尚未生成正文时，只创建一条逻辑缩进
        # 正文。该路径不启动“流程头正在编辑”状态，回车不会被误判为
        # 修改命令文本。
        before_row = row_number
        self._completion_input = True
        try:
            self._insert_indented_newline(event)
            after_row = self.textCursor().blockNumber()
            self._post_edit_cursor_sync(
                event,
                first_row=min(before_row, after_row),
                last_row=max(before_row, after_row),
            )
        finally:
            self._completion_input = False
        return True

    def _insert_line_before_flow_head(self, event, block) -> None:
        """使用编辑器原生行首回车，把完整命令头整体下移一行。"""
        row_number = block.blockNumber()
        self._completion_input = True
        try:
            # 绕过 CodeEditor 的自动缩进分支，交给 Qt 执行标准分行。
            # Qt 会复制原块格式，因此嵌套命令的逻辑缩进仍能保留。
            QPlainTextEdit.keyPressEvent(self, event)
            after_row = self.textCursor().blockNumber()
            self._post_edit_cursor_sync(
                event,
                first_row=row_number,
                last_row=max(row_number, after_row),
            )
        finally:
            self._completion_input = False
        self.ensureCursorVisible()
        event.accept()

    @staticmethod
    def _is_terminal_exit_block(block) -> bool:
        """判断文本块是否为末尾流程后的受保护输入行。"""
        return bool(
            block.isValid()
            and block.blockFormat().property(_TERMINAL_EXIT_LINE_PROPERTY)
        )

    @staticmethod
    def _set_terminal_exit_block(block, *, synthetic: bool) -> None:
        """标记末尾输入行；synthetic 表示该空行不参与源码保存。"""
        if not block.isValid():
            return
        block_format = block.blockFormat()
        block_format.setProperty(_TERMINAL_EXIT_LINE_PROPERTY, True)
        block_format.setProperty(_SYNTHETIC_EXIT_LINE_PROPERTY, bool(synthetic))
        cursor = QTextCursor(block)
        cursor.setBlockFormat(block_format)

    @staticmethod
    def _clear_terminal_exit_block(block) -> None:
        """用户开始输入后把占位行转换为普通源码行。"""
        if not block.isValid():
            return
        block_format = block.blockFormat()
        block_format.clearProperty(_TERMINAL_EXIT_LINE_PROPERTY)
        block_format.clearProperty(_SYNTHETIC_EXIT_LINE_PROPERTY)
        cursor = QTextCursor(block)
        cursor.setBlockFormat(block_format)

    def _ensure_terminal_exit_line(self, *, merge_previous: bool) -> bool:
        """仅隐藏流程尾后保留输入行，普通代码不继承占位保护。"""
        if (
            not self.embedded
            or self.isReadOnly()
            or self._maintaining_terminal_exit_line
        ):
            return False
        document = self.document()
        last_block = document.lastBlock()
        preceding = last_block if last_block.text().strip() else last_block.previous()
        tail_row = self._flow_row_for_block(preceding.blockNumber())
        needs_exit = (
            preceding.isValid()
            and tail_row.role == "tail"
            and tail_row.lane >= 0
            and preceding.blockNumber() in self._structural_hidden_flow_rows
        )
        cache_key = (
            last_block,
            last_block.text(),
            preceding,
            preceding.text() if preceding.isValid() else "",
            needs_exit,
            self._is_terminal_exit_block(last_block),
        )
        if cache_key == self._terminal_exit_check_key:
            return needs_exit
        if self._terminal_exit_marked_blocks is None:
            marked_blocks = []
            probe = document.firstBlock()
            while probe.isValid():
                if self._is_terminal_exit_block(probe):
                    marked_blocks.append(probe)
                probe = probe.next()
        else:
            # QTextBlock 是轻量句柄；编辑后只需过滤已失效或已清除的标记，
            # 无需再次遍历整个文档。
            marked_blocks = [
                block for block in self._terminal_exit_marked_blocks
                if block.isValid() and self._is_terminal_exit_block(block)
            ]

        # 只检查空行的直接上一行，多余空行不因更早的流程尾继承保护。
        existing_exit = needs_exit and last_block != preceding
        stale_blocks = [block for block in marked_blocks if not existing_exit or block != last_block]
        if not stale_blocks and (
            not needs_exit or (existing_exit and self._is_terminal_exit_block(last_block))
        ):
            self._terminal_exit_check_key = cache_key
            self._terminal_exit_marked_blocks = tuple(marked_blocks)
            return needs_exit

        self._maintaining_terminal_exit_line = True
        current = self.textCursor()
        current.setKeepPositionOnInsert(True)
        edit = QTextCursor(document)
        if merge_previous and document.isUndoAvailable():
            edit.joinPreviousEditBlock()
        else:
            edit.beginEditBlock()
        try:
            # 占位行输入普通语句、回车复制格式或流程被整体删除后，
            # 旧标记都必须清除，不能据此继续生成受保护空行。
            for stale in stale_blocks:
                self._clear_terminal_exit_block(stale)
            if existing_exit:
                if not self._is_terminal_exit_block(last_block):
                    self._set_terminal_exit_block(last_block, synthetic=False)
            elif needs_exit:
                edit.movePosition(QTextCursor.MoveOperation.End)
                edit.insertBlock()
                block_format = edit.blockFormat()
                block_format.setProperty(_LOGICAL_INDENT_PROPERTY, " " * tail_row.next_indent)
                block_format.setProperty(_TERMINAL_EXIT_LINE_PROPERTY, True)
                block_format.setProperty(_SYNTHETIC_EXIT_LINE_PROPERTY, True)
                edit.setBlockFormat(block_format)
        finally:
            edit.endEditBlock()
            self._maintaining_terminal_exit_line = False
        current.setKeepPositionOnInsert(False)
        self.setTextCursor(current)
        self._terminal_exit_check_key = None
        self._terminal_exit_marked_blocks = tuple(
            block for block in (last_block,) if block.isValid() and self._is_terminal_exit_block(block)
        )
        self._force_rebuild_flow_guides()
        self.fit_embedded_content()
        return needs_exit

    def _terminal_exit_block(self):
        """返回当前受保护的末尾输入行；不存在时返回无效文本块。"""
        block = self.document().lastBlock()
        return block if self._is_terminal_exit_block(block) else self.document().findBlock(-1)

    def _protect_terminal_exit_line_from_delete(self, event) -> bool:
        """阻止删除末尾输入占位行或其前方的段落分隔符。"""
        if event.key() not in {Qt.Key.Key_Backspace, Qt.Key.Key_Delete}:
            return False
        protected = self._terminal_exit_block()
        if not protected.isValid() or protected.text():
            return False
        cursor = self.textCursor()
        if not cursor.hasSelection():
            if cursor.block() == protected:
                if event.key() == Qt.Key.Key_Backspace and event.modifiers() == Qt.KeyboardModifier.NoModifier:
                    self._move_to_previous_visible_line_end()
                event.accept()
                return True
            return False

        selection_start = cursor.selectionStart()
        selection_end = cursor.selectionEnd()
        boundary = protected.position()
        if selection_end < boundary:
            return False
        if selection_start >= boundary:
            event.accept()
            return True

        safe_end = max(selection_start, boundary - 1)
        forward = cursor.anchor() <= cursor.position()
        cursor.setPosition(selection_start if forward else safe_end)
        cursor.setPosition(
            safe_end if forward else selection_start,
            QTextCursor.MoveMode.KeepAnchor,
        )
        self.setTextCursor(cursor)
        return False

    def _expand_selected_flow_group_for_delete(self, event) -> bool:
        """整块选中删除时把零高度的配对结构行纳入选区。"""
        if (
            not self.embedded
            or self.isReadOnly()
            or event.key() not in {Qt.Key.Key_Backspace, Qt.Key.Key_Delete}
        ):
            return False
        cursor = self.textCursor()
        if not cursor.hasSelection():
            return False
        selection_start = cursor.selectionStart()
        selection_end = cursor.selectionEnd()
        expanded_end = selection_end
        document = self.document()
        for start_row, end_row in self._flow_layout.fold_ranges.items():
            start_block = document.findBlockByNumber(start_row)
            end_block = document.findBlockByNumber(end_row)
            if not start_block.isValid() or not end_block.isValid():
                continue
            # 只有选区完整包含流程头及其换行时，才按“当前代码块”
            # 删除。单独选中流程头仍沿用原有语义：移除外壳并保留正文。
            head_end = (
                start_block.next().position()
                if start_block.next().isValid()
                else start_block.position() + start_block.length() - 1
            )
            if selection_start > start_block.position() or selection_end < head_end:
                continue
            group_end = (
                end_block.next().position()
                if end_block.next().isValid()
                else end_block.position() + end_block.length() - 1
            )
            expanded_end = max(expanded_end, group_end)
        if expanded_end == selection_end:
            return False

        forward = cursor.anchor() <= cursor.position()
        cursor.setPosition(selection_start if forward else expanded_end)
        cursor.setPosition(
            expanded_end if forward else selection_start,
            QTextCursor.MoveMode.KeepAnchor,
        )
        self.setTextCursor(cursor)
        return True

    def _protected_flow_structure_rows(self, start: int, end: int) -> set[int]:
        """找出选区内仍需保留的流程外壳，字符删除和整行删除共用。"""
        document = self.document()
        rows = self._flow_layout.rows
        protected: set[int] = set()
        first_row = document.findBlock(start).blockNumber()
        last_row = document.findBlock(end).blockNumber()
        for head_number, tail_number in self._flow_layout.fold_ranges.items():
            if tail_number < first_row or head_number > last_row:
                continue
            head = document.findBlockByNumber(head_number)
            tail = document.findBlockByNumber(tail_number)
            if start <= head.position() and end >= tail.position() + tail.length() - 1:
                continue
            lane = rows[head_number].lane
            # 两侧紧邻结构行的换行同样受保护，防止正文拼到结构命令上。
            for number in range(max(head_number, first_row - 1),
                                min(tail_number, last_row + 1) + 1):
                row = rows[number]
                if row.lane == lane and row.role in {"start", "branch", "tail"}:
                    protected.add(number)
        return protected

    def _delete_selection_preserving_flow_structure(self, event) -> bool:
        """跨行删除保留未整体选中流程的结构命令及两侧段落边界。"""
        if (not self.embedded or self.isReadOnly()
                or event.key() not in {Qt.Key.Key_Backspace, Qt.Key.Key_Delete}):
            return False
        selection = self.textCursor()
        start, end = selection.selectionStart(), selection.selectionEnd()
        document = self.document()
        if not selection.hasSelection() or document.findBlock(start) == document.findBlock(end):
            return False

        # 整组选中已经在上一步扩展到配对尾部；其余流程保留外壳。
        # 结构行前后的换行也必须保留，防止命令与正文合并后失去语义。
        protected = []
        for number in self._protected_flow_structure_rows(start, end):
            block = document.findBlockByNumber(number)
            left = max(start, block.position() - 1)
            right = min(end, block.position() + block.length())
            if left < right:
                protected.append((left, right))
        if not protected:
            return False

        # 求选区减去受保护区间，倒序删除以保持原始坐标有效。
        deletions = []
        position = start
        for left, right in sorted(protected):
            if left > position:
                deletions.append((position, left))
            position = max(position, right)
        if position < end:
            deletions.append((position, end))
        anchor = QTextCursor(document)
        anchor.setPosition(start)
        anchor.setKeepPositionOnInsert(True)
        edit = QTextCursor(document)
        edit.beginEditBlock()
        self._completion_input = True
        try:
            for left, right in reversed(deletions):
                edit.setPosition(left)
                edit.setPosition(right, QTextCursor.MoveMode.KeepAnchor)
                edit.removeSelectedText()
            self.setTextCursor(anchor)
            self._force_rebuild_flow_guides()
            self._post_edit_cursor_sync(event)
        finally:
            self._completion_input = False
            edit.endEditBlock()
        event.accept()
        return True

    def _edit_logical_indent(self, event) -> bool:
        """处理行首空格、Tab 和反向 Tab，不向正文插入缩进字符。"""
        if not self.embedded or self.isReadOnly():
            return False
        cursor = self.textCursor()
        block = cursor.block()
        if (
            cursor.hasSelection()
            or not block.isValid()
            or cursor.positionInBlock() != 0
        ):
            return False

        modifiers = event.modifiers()
        if event.key() == Qt.Key.Key_Tab and modifiers == Qt.KeyboardModifier.NoModifier:
            delta = 4
        elif event.key() == Qt.Key.Key_Backtab:
            delta = -4
        elif (
            event.key() == Qt.Key.Key_Space
            and modifiers == Qt.KeyboardModifier.NoModifier
        ):
            delta = 1
        else:
            return False

        row = self._flow_row_for_block(block.blockNumber())
        if row.role in {"branch", "tail"}:
            # 隐藏结构节点没有独立编辑入口，保持与普通字符输入一致。
            event.accept()
            return True

        current_columns = self._logical_indent(block)
        # 正文可增加额外缩进，但反向 Tab 不能越过所属分支边界。
        minimum_columns = (
            row.minimum_indent if row.role == "body" and not self._is_embedded_or_comment(block) else 0
        )
        target_columns = max(minimum_columns, current_columns + delta)
        if target_columns != current_columns:
            cursor.beginEditBlock()
            block_format = cursor.blockFormat()
            block_format.setProperty(
                _LOGICAL_INDENT_PROPERTY, " " * target_columns
            )
            cursor.setBlockFormat(block_format)
            cursor.endEditBlock()
            self.setTextCursor(cursor)
            self._force_rebuild_flow_guides()
            self.ensureCursorVisible()
        event.accept()
        return True

    def _normalize_line_at_cursor(
        self,
        *,
        keep_trailing_whitespace: bool = False,
        complete_flow_dot: bool = False,
    ) -> None:
        if not self.embedded:
            super()._normalize_line_at_cursor(
                keep_trailing_whitespace=keep_trailing_whitespace,
                complete_flow_dot=complete_flow_dot,
            )
            return
        cursor = self.textCursor()
        block = cursor.block()
        if not block.isValid():
            return
        text = block.text()
        leading_length = len(text) - len(text.lstrip())
        leading = text[:leading_length]
        body = text[leading_length:]
        trimmed = body if keep_trailing_whitespace or not body.strip() else body.rstrip()
        # 表格正文始终保留无点显示；无论来自键入、粘贴还是源码载入，
        # 流程命令的点前缀都只存在于源码投影中。
        # 未输入分隔符的标识符可能只是流程别名前缀（if_value、while2）。
        # 逐键把裸 if/while 改成中文会直接改坏变量名，等命令带参数再规范化。
        pending_identifier = re.fullmatch(r"\w+", body) is not None
        if not pending_identifier:
            trimmed = normalize_table_flow_command_line(trimmed)
        if trimmed == text and not leading:
            return
        old_column = cursor.positionInBlock()
        body_column = max(0, old_column - leading_length)
        normalized_prefix = (
            body[:body_column] if pending_identifier
            else normalize_table_flow_command_line(body[:body_column])
        )
        edit = QTextCursor(block)
        edit.beginEditBlock()
        if leading:
            block_format = edit.blockFormat()
            block_format.setProperty(
                _LOGICAL_INDENT_PROPERTY,
                self._logical_indent_text(block) + leading,
            )
            edit.setBlockFormat(block_format)
        edit.setPosition(block.position())
        edit.setPosition(block.position() + len(text), QTextCursor.MoveMode.KeepAnchor)
        edit.insertText(trimmed)
        edit.endEditBlock()
        # 流程命令规范化可能把中文括号换成英文括号并在括号前插入空格。
        # 按光标左侧文本单独规范化后映射位置，避免退格或 Delete 删除错字符。
        edit.setPosition(block.position() + min(len(normalized_prefix), len(trimmed)))
        self.setTextCursor(edit)

    def _normalize_line_range(self, first_row: int, last_row: int) -> None:
        """表格正文仅清理行尾，逻辑缩进由行状态维护。"""
        if not self.embedded:
            super()._normalize_line_range(first_row, last_row)
            return
        if first_row < 0 or last_row < first_row:
            return
        current = self.textCursor()

        def endpoint(value: int) -> tuple[int, int]:
            block = self.document().findBlock(value)
            return block.blockNumber(), value - block.position()

        anchor_location = endpoint(current.anchor())
        position_location = endpoint(current.position())
        replacements: dict[int, tuple[int, int]] = {}
        edit = QTextCursor(self.document())
        edit.beginEditBlock()
        for row_number in range(last_row, first_row - 1, -1):
            block = self.document().findBlockByNumber(row_number)
            if not block.isValid():
                continue
            text = block.text()
            leading_length = len(text) - len(text.lstrip())
            leading = text[:leading_length]
            normalized = normalize_table_flow_command_line(
                text[leading_length:].rstrip()
            )
            if leading:
                edit.setPosition(block.position())
                block_format = edit.blockFormat()
                block_format.setProperty(
                    _LOGICAL_INDENT_PROPERTY,
                    self._logical_indent_text(block) + leading,
                )
                edit.setBlockFormat(block_format)
            if normalized != text:
                edit.setPosition(block.position())
                edit.setPosition(
                    block.position() + len(text), QTextCursor.MoveMode.KeepAnchor
                )
                edit.insertText(normalized)
                replacements[row_number] = (leading_length, len(normalized))
        edit.endEditBlock()

        def restore(location: tuple[int, int]) -> int:
            row_number, column = location
            block = self.document().findBlockByNumber(row_number)
            if not block.isValid():
                return max(0, self.document().characterCount() - 1)
            leading_length, normalized_length = replacements.get(row_number, (0, len(block.text())))
            new_column = max(0, column - leading_length)
            return block.position() + min(new_column, normalized_length)

        restored = QTextCursor(self.document())
        restored.setPosition(restore(anchor_location))
        restored.setPosition(
            restore(position_location), QTextCursor.MoveMode.KeepAnchor
        )
        self.setTextCursor(restored)

    def _insert_indented_newline(self, event) -> None:
        """插入无空格新行，并把下一行逻辑缩进写入块状态。"""
        if not self.embedded:
            super()._insert_indented_newline(event)
            return
        cursor = self.textCursor()
        start_position = cursor.selectionStart() if cursor.hasSelection() else cursor.position()
        source_block = self.document().findBlock(start_position)
        row = self._flow_row_for_block(source_block.blockNumber())
        next_indent = max(0, row.next_indent)
        cursor.beginEditBlock()
        cursor.insertText("\n")
        block_format = cursor.blockFormat()
        block_format.setProperty(_LOGICAL_INDENT_PROPERTY, " " * next_indent)
        cursor.setBlockFormat(block_format)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.ensureCursorVisible()
        event.accept()

    def _flow_pair_source_indent(self, block) -> int:
        """表格补全配对同时计入逻辑缩进和尚未吸收的前导空白。"""
        if not self.embedded:
            return super()._flow_pair_source_indent(block)
        text = block.text()
        leading = text[:len(text) - len(text.lstrip())]
        return len((self._logical_indent_text(block) + leading).expandtabs(4))

    def _align_judge_branch_completion(self, indent: int) -> None:
        if not self.embedded:
            super()._align_judge_branch_completion(indent)
            return
        # 嵌入正文的缩进存于块格式；物理前导空格由父实现清除。
        self._set_block_logical_indent(self.textCursor().block(), " " * indent)
        super()._align_judge_branch_completion(0)

    def _insert_flow_pair(self, text: str, *, cursor_offset: int = 0) -> None:
        """表格模式生成无空格骨架，并用行状态记录各层逻辑缩进。"""
        if not self.embedded:
            super()._insert_flow_pair(text, cursor_offset=cursor_offset)
            return
        completion_text = str(text)
        command_match = re.match(r"^\.?(?P<name>[^\s（(]+)", completion_text)
        text = canonical_flow_command(
            command_match.group("name") if command_match else completion_text
        ) or completion_text
        if flow_command_key(text) == "switch":
            # 与源码模式一致，判断候选不再生成旧判断尾骨架。
            return
        tail = flow_pair_tail(text)
        if tail is None:
            return
        cursor = self.textCursor()
        block = cursor.block()
        line = block.text()
        position = cursor.positionInBlock()
        check_position = position - cursor_offset if cursor_offset < 0 else position
        if line[check_position:].strip():
            return
        match = re.match(r"^\.?([^\s（(]+)", line)
        if match is None or match.group(1) != text:
            return
        if self._has_following_flow_pair_tail(block, tail):
            return

        parent_indent = self._logical_indent(block)
        head_suffix = "" if "(" in line or "（" in line else " ()"
        tail_name = flow_command_table_name(tail)
        tail_suffix = tail_name if flow_command_key(tail) in {"if_end", "if_true_end", "judge_finish"} else tail_name + " ()"
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        cursor.beginEditBlock()
        body_rows: tuple[int, ...]
        structure_rows: tuple[int, ...]
        if flow_command_key(text) in {"if_start", "judge_start"}:
            cursor.insertText(
                head_suffix
                + "\n\n"
                + flow_command_table_name("judge_default" if flow_command_key(text) == "judge_start" else "else")
                + "\n\n"
                + tail_suffix
            )
            body_rows = (block.blockNumber() + 1, block.blockNumber() + 3)
            structure_rows = (block.blockNumber() + 2, block.blockNumber() + 4)
        else:
            cursor.insertText(head_suffix + "\n\n" + tail_suffix)
            body_rows = (block.blockNumber() + 1,)
            structure_rows = (block.blockNumber() + 2,)
        for row_number in body_rows:
            target = self.document().findBlockByNumber(row_number)
            cursor.setPosition(target.position())
            block_format = cursor.blockFormat()
            block_format.setProperty(
                _LOGICAL_INDENT_PROPERTY, " " * (parent_indent + 4)
            )
            cursor.setBlockFormat(block_format)
        for row_number in structure_rows:
            target = self.document().findBlockByNumber(row_number)
            cursor.setPosition(target.position())
            block_format = cursor.blockFormat()
            block_format.setProperty(_LOGICAL_INDENT_PROPERTY, " " * parent_indent)
            cursor.setBlockFormat(block_format)
        cursor.endEditBlock()
        body = self.document().findBlockByNumber(body_rows[0])
        self.setTextCursor(QTextCursor(body))

    def _flow_completion_text(self, command: str) -> str:
        """表格候选插入无点命令，源码投影阶段再统一补点。"""
        if not self.embedded:
            return super()._flow_completion_text(command)
        return flow_command_table_name(command)

    def _hold_flow_layout_during_edit(
        self,
        lines: list[str],
        changed_rows: tuple[int, int] | None,
    ) -> bool:
        edit = self._flow_head_edit
        block = edit.start_anchor.block() if edit is not None else None
        row = block.blockNumber() if block is not None and block.isValid() else -1
        return (
            edit is not None
            and len(lines) == len(self._flow_layout.rows)
            and changed_rows == (row, row)
        )

    def _cursor_on_protected_flow_command(self) -> bool:
        """判断光标或选区是否落在表格模式的结构流程命令行。"""
        if not self.embedded:
            return False
        cursor = self.textCursor()
        first = self.document().findBlock(cursor.selectionStart())
        last = self.document().findBlock(cursor.selectionEnd())
        block = first
        while block.isValid():
            ref = self._source_line_map.editor_to_source(block.blockNumber())
            if ref and ref.edit_policy == FlowEditPolicy.STRUCTURAL:
                return True
            if block == last:
                break
            block = block.next()
        return False

    def _pending_flow_head_block(self):
        edit = self._flow_head_edit
        return edit.start_anchor.block() if edit is not None else self.document().findBlock(-1)

    def _begin_structural_flow_head_edit(self) -> bool:
        """在表格流程头首次编辑前记录整组结构行，并允许当前行修改。"""
        if self.isReadOnly() or not self.embedded:
            return False
        cursor = self.textCursor()
        first = self.document().findBlock(cursor.selectionStart())
        last = self.document().findBlock(cursor.selectionEnd())
        if not first.isValid() or first != last:
            return False

        pending = self._flow_head_edit
        if pending is not None:
            return first == pending.start_anchor.block()

        number = first.blockNumber()
        ref = self._source_line_map.editor_to_source(number)
        if (
            ref is None
            or ref.edit_policy != FlowEditPolicy.STRUCTURAL
            or ref.role != "start"
            or number >= len(self._flow_layout.rows)
        ):
            return False
        row = self._flow_layout.rows[number]
        end_number = self._flow_layout.fold_ranges.get(number, number)
        if end_number == number or not _complete_flow_head_command(first.text()):
            # 尚无正文或配对结构的命令前缀只是输入草稿。允许编辑，但
            # 不冻结布局；否则“如果”追加数字成为“如果1”后仍被当作流程头，
            # 离行校验还会把用户的变量名当作失效命令删除。
            return True
        command_rows = [
            index
            for index in range(number, min(end_number + 1, len(self._flow_layout.rows)))
            if self._flow_layout.rows[index].lane == row.lane
            and self._flow_layout.rows[index].role in {"start", "branch", "tail"}
        ]
        anchors: list[QTextCursor] = []
        for command_number in command_rows:
            block = self.document().findBlockByNumber(command_number)
            if not block.isValid():
                continue
            anchor = QTextCursor(block)
            anchor.setKeepPositionOnInsert(True)
            anchors.append(anchor)
        end_block = self.document().findBlockByNumber(end_number)
        if not anchors or not end_block.isValid():
            return False
        end_anchor = QTextCursor(end_block)
        end_anchor.setKeepPositionOnInsert(True)
        self._flow_head_edit = _FlowHeadEdit(
            start_anchor=anchors[0],
            end_anchor=end_anchor,
            structure_anchors=tuple(anchors),
            tail_command=flow_pair_tail(row.command),
        )
        return True

    def _structural_flow_head_delete_crosses_line(self, event) -> bool:
        """阻止流程头通过退格或 Delete 与相邻正文合并。"""
        cursor = self.textCursor()
        if cursor.hasSelection():
            first = self.document().findBlock(cursor.selectionStart())
            last = self.document().findBlock(cursor.selectionEnd())
            return first != last
        block = cursor.block()
        if event.key() == Qt.Key.Key_Backspace:
            return cursor.positionInBlock() == 0
        if event.key() == Qt.Key.Key_Delete:
            return cursor.positionInBlock() >= len(block.text())
        return False

    def _delete_structural_flow_group_now(self) -> bool:
        """删除整条流程头选区后，立即移除配对结构行和外壳缩进。"""
        if self._flow_head_edit is None:
            return False
        edit = self._flow_head_edit
        start_block = edit.start_anchor.block()
        if not start_block.isValid() or start_block.text().strip():
            return False
        self._flow_head_validation_timer.stop()
        self._flow_head_edit = None
        self._validating_flow_head = True
        try:
            command_row_set = {
                anchor.block().blockNumber()
                for anchor in edit.structure_anchors
                if anchor.block().isValid()
            }
            document = self.document()
            delete_cursor = QTextCursor(document)
            delete_cursor.beginEditBlock()
            end_block = edit.end_anchor.block()
            start_row = start_block.blockNumber()
            end_row = end_block.blockNumber() if end_block.isValid() else start_row
            if end_row >= start_row:
                self._dedent_removed_flow_body(
                    delete_cursor, start_row, end_row, command_row_set
                )
            for command_row in sorted(command_row_set, reverse=True):
                block = document.findBlockByNumber(command_row)
                if not block.isValid():
                    continue
                start = block.position()
                finish = (
                    block.next().position()
                    if block.next().isValid()
                    else block.position() + len(block.text())
                )
                delete_cursor.setPosition(start)
                delete_cursor.setPosition(finish, QTextCursor.MoveMode.KeepAnchor)
                delete_cursor.removeSelectedText()
            delete_cursor.endEditBlock()
            self._force_rebuild_flow_guides()
            return True
        finally:
            self._validating_flow_head = False

    def _schedule_flow_head_validation(self) -> None:
        """光标离开正在编辑的流程头后，在本次输入完成时执行校验。"""
        if self._validating_flow_head or self._flow_head_edit is None:
            return
        current_block = self.textCursor().block()
        pending_block = self._pending_flow_head_block()
        # 删除流程头的最后一个字符后，光标仍停留在原行，原有的“离开
        # 流程头再校验”条件不会触发。此时流程外壳已经明确被删除，
        # 应立即同步移除配对的“否则/如果结束”，避免尾部单独残留。
        if current_block == pending_block and not current_block.text().strip():
            self._flow_head_validation_timer.start()
            return
        if current_block != pending_block:
            self._flow_head_validation_timer.start()

    def _force_rebuild_flow_guides(self) -> None:
        self._terminal_exit_check_key = None
        self._terminal_exit_marked_blocks = None
        self._source_lines_cache = None
        self._source_lines_cache_dirty.clear()
        self._pending_flow_text = self._layout_source_text()
        self._pending_flow_rows = None
        self._force_full_flow_refresh = True
        self._apply_flow_guides()

    def _dedent_removed_flow_body(
        self,
        cursor: QTextCursor,
        first_row: int,
        last_row: int,
        command_rows: set[int],
    ) -> None:
        """流程外壳删除后将保留内容整体提升一个标准缩进层级。"""
        document = self.document()
        for row_number in range(first_row + 1, last_row + 1):
            if row_number in command_rows:
                continue
            block = document.findBlockByNumber(row_number)
            if not block.isValid():
                continue
            if self.embedded:
                indent = self._logical_indent(block)
                self._set_block_logical_indent(block, " " * max(0, indent - 4))
                continue
            text = block.text()
            leading_length = len(text) - len(text.lstrip())
            indent = len(text[:leading_length].expandtabs(4))
            normalized = normalize_line_indent(text, max(0, indent - 4))
            if normalized == text:
                continue
            cursor.setPosition(block.position())
            cursor.setPosition(
                block.position() + len(text), QTextCursor.MoveMode.KeepAnchor
            )
            cursor.insertText(normalized)

    def _validate_pending_flow_head(self) -> None:
        """离开流程头时校验格式；无效时只删除结构行并保留块内代码。"""
        edit = self._flow_head_edit
        if edit is None or self._validating_flow_head:
            return
        start_block = edit.start_anchor.block()
        if (
            self.hasFocus()
            and self.textCursor().block() == start_block
            and start_block.text().strip()
        ):
            return

        self._flow_head_validation_timer.stop()
        self._flow_head_edit = None
        self._validating_flow_head = True
        try:
            command = (
                _complete_flow_head_command(self._judge_source_label(start_block, start_block.text()))
                if start_block.isValid() else ""
            )
            if command and flow_pair_tail(command) == edit.tail_command:
                self._force_rebuild_flow_guides()
                return

            command_row_set = {
                anchor.block().blockNumber()
                for anchor in edit.structure_anchors
                if anchor.block().isValid()
            }
            command_rows = sorted(command_row_set, reverse=True)
            document = self.document()
            delete_cursor = QTextCursor(document)
            delete_cursor.beginEditBlock()
            start_row = start_block.blockNumber() if start_block.isValid() else -1
            end_block = edit.end_anchor.block()
            end_row = end_block.blockNumber() if end_block.isValid() else start_row
            if start_row >= 0 and end_row >= start_row:
                self._dedent_removed_flow_body(
                    delete_cursor, start_row, end_row, command_row_set
                )
            for command_row in command_rows:
                block = document.findBlockByNumber(command_row)
                if not block.isValid():
                    continue
                if block.next().isValid():
                    start = block.position()
                    finish = block.next().position()
                else:
                    start = max(0, block.position() - 1)
                    finish = block.position() + len(block.text())
                delete_cursor.setPosition(start)
                delete_cursor.setPosition(finish, QTextCursor.MoveMode.KeepAnchor)
                delete_cursor.removeSelectedText()
            delete_cursor.endEditBlock()
            self._force_rebuild_flow_guides()
        finally:
            self._validating_flow_head = False


__all__ = ["TableCodeEditor"]

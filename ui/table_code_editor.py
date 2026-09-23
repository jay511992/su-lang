"""可独立复用的表格模式代码编辑框。

本模块只负责代码编辑交互、流程结构显示和嵌入布局，不读取或提交项目
文档。调用方可直接传入文本；需要持久化时，通过标准文本接口和信号接入
自己的数据模型。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from math import ceil
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent, QTextCursor, QTextFormat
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
        parent=None,
    ) -> None:
        # 基类初始化会计算行号栏宽度，并通过虚方法读取表格显示策略；
        # 因此嵌入状态必须先于 ``CodeEditor.__init__`` 建立。
        self._embedded = bool(embedded)
        super().__init__(syntax_registry, show_flow_guides=True, parent=parent)
        self._flow_head_edit: _FlowHeadEdit | None = None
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
        self._selection_controller = None

        if self.embedded:
            # 结构化代码页的行号栏由父级统一绘制，正文必须从共享栏边缘
            # 直接开始；QPlainTextEdit 默认的一像素 frame 会留下明显缝隙。
            self.setFrameShape(QFrame.Shape.NoFrame)
            # 主题中的通用 QPlainTextEdit padding 只适用于普通编辑器，
            # 嵌入正文不能继承它，否则行号栏与代码块之间会留下空白带。
            self.setStyleSheet(self.styleSheet() + "QPlainTextEdit { padding: 0; }")
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            # 嵌入组合页面时由 viewport 留出流程线位置，文档本身不再
            # 额外增加四边边距，避免正文首尾出现空白。
            self.document().setDocumentMargin(0)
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
            self.document().setDocumentMargin(0)
            self._apply_embedded_edge_spacing()
        self.fit_embedded_content()

    def _embedded_edge_spacing(self) -> int:
        """返回嵌入正文因行间距增加的上下边距。"""
        if not self.embedded:
            return 0
        layout = self.document().documentLayout()
        spacing = float(
            getattr(layout, "line_spacing", self.editor_settings.line_spacing)
        )
        extra = max(0.0, spacing - 1.0)
        return max(0, ceil(self.fontMetrics().lineSpacing() * extra))

    def _apply_embedded_edge_spacing(self) -> None:
        """让正文首尾与相邻表格保持和行距一致的视觉距离。"""
        if not self.embedded:
            return
        edge = self._embedded_edge_spacing()
        margins = self.viewportMargins()
        if margins.top() == edge and margins.bottom() == edge:
            return
        self.setViewportMargins(
            margins.left(), edge, margins.right(), edge,
        )

    def _visible_document_height(self) -> float:
        """返回 Qt 实际排版后的可见文本块总高度。"""
        height = 0.0
        block = self.document().firstBlock()
        while block.isValid():
            if block.isVisible():
                height += self.blockBoundingRect(block).height()
            block = block.next()
        return max(float(self.fontMetrics().lineSpacing()), height)

    def fit_embedded_content(self, *_args) -> None:
        """让嵌入编辑框完整容纳可见代码行，不保留内部滚动范围。"""
        if not self.embedded or self._fitting_embedded_content:
            return
        self._fitting_embedded_content = True
        try:
            margins = self.contentsMargins()
            viewport_margins = self.viewportMargins()
            # 整数高度取整时给 Qt 保留一个最小安全像素，避免视口少一像素
            # 而重新出现内部滚动条；额外空白不能再扩大到两个像素。
            target_height = ceil(
                self._visible_document_height()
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
        if self.embedded:
            visible_text, logical_indents = self._split_logical_indents(text)
            super().setPlainText(visible_text)
            self._set_logical_indents(logical_indents)
            self._force_rebuild_flow_guides()
            self._ensure_terminal_exit_line(merge_previous=False)
            # 逻辑缩进写入 QTextBlockFormat 时 Qt 会生成格式撤销记录。
            # 批量载入属于基线初始化，不能让第一次撤销只清空行状态。
            self.document().clearUndoRedoStacks()
            self.document().setModified(False)
        else:
            super().setPlainText(text)
        self.fit_embedded_content()

    def to_source_text(self) -> str:
        """返回按行状态还原缩进后的源码文本。"""
        if not self.embedded:
            return self.toPlainText()
        return self._document_source_text(omit_synthetic_exit=True)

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
        if not self.embedded or not self.textCursor().hasSelection():
            super().cut()
            return
        if self.isReadOnly():
            self.copy()
            return
        self.copy()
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
                        self._logical_indent_text(block) + text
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
                self._logical_indent_text(block) + block.text()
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
        return (
            self._document_source_text(omit_synthetic_exit=False)
            if self.embedded
            else self.toPlainText()
        )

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
        if self._selection_key_handled(event):
            return
        if self._protect_terminal_exit_line_from_delete(event):
            return
        self._expand_selected_flow_group_for_delete(event)
        if self._enter_flow_head_body(event):
            return
        if self._edit_logical_indent(event):
            return
        super().keyPressEvent(event)

    def insertFromMimeData(self, source) -> None:
        """把粘贴文本和逻辑缩进吸收合并为一次撤销操作。"""
        if not self.embedded or not source.hasText():
            super().insertFromMimeData(source)
            return
        transaction = QTextCursor(self.document())
        transaction.beginEditBlock()
        try:
            super().insertFromMimeData(source)
        finally:
            transaction.endEditBlock()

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
        super()._post_edit_cursor_sync(
            event,
            first_row=first_row,
            last_row=last_row,
            preserve_whitespace=preserve_whitespace,
            normalize_range=normalize_range,
        )
        self._ensure_terminal_exit_line(merge_previous=True)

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
        """末尾为已配对流程尾时增加一条外层输入占位行。"""
        if (
            not self.embedded
            or self._maintaining_terminal_exit_line
            or not self._flow_layout.rows
        ):
            return False
        document = self.document()
        last_block = document.lastBlock()
        marked_blocks = []
        probe = document.firstBlock()
        while probe.isValid():
            if self._is_terminal_exit_block(probe):
                marked_blocks.append(probe)
            probe = probe.next()

        if marked_blocks:
            # 占位行输入内容后会成为普通源码行，并立即在其后续建一个
            # 空占位行；按回车时 Qt 会复制块格式，此处只保留最末一条
            # 标记，前一条空行因此转为真实源码空行。
            if self._is_terminal_exit_block(last_block) and not last_block.text():
                stale_blocks = [block for block in marked_blocks if block != last_block]
                if not stale_blocks:
                    return True
                self._maintaining_terminal_exit_line = True
                try:
                    edit = QTextCursor(document)
                    if merge_previous and document.isUndoAvailable():
                        edit.joinPreviousEditBlock()
                    else:
                        edit.beginEditBlock()
                    for stale in stale_blocks:
                        edit.setPosition(stale.position())
                        block_format = edit.blockFormat()
                        block_format.clearProperty(_TERMINAL_EXIT_LINE_PROPERTY)
                        block_format.clearProperty(_SYNTHETIC_EXIT_LINE_PROPERTY)
                        edit.setBlockFormat(block_format)
                    edit.endEditBlock()
                    self._force_rebuild_flow_guides()
                    return True
                finally:
                    self._maintaining_terminal_exit_line = False

            terminal = marked_blocks[-1]
            next_indent = self._logical_indent(terminal)
            self._maintaining_terminal_exit_line = True
            current = self.textCursor()
            current_position = current.position()
            current_anchor = current.anchor()
            try:
                edit = QTextCursor(document)
                if merge_previous and document.isUndoAvailable():
                    edit.joinPreviousEditBlock()
                else:
                    edit.beginEditBlock()
                for marked in marked_blocks:
                    edit.setPosition(marked.position())
                    block_format = edit.blockFormat()
                    block_format.clearProperty(_TERMINAL_EXIT_LINE_PROPERTY)
                    block_format.clearProperty(_SYNTHETIC_EXIT_LINE_PROPERTY)
                    edit.setBlockFormat(block_format)
                edit.movePosition(QTextCursor.MoveOperation.End)
                edit.insertText("\n")
                block_format = edit.blockFormat()
                block_format.setProperty(_LOGICAL_INDENT_PROPERTY, " " * next_indent)
                block_format.setProperty(_TERMINAL_EXIT_LINE_PROPERTY, True)
                block_format.setProperty(_SYNTHETIC_EXIT_LINE_PROPERTY, True)
                edit.setBlockFormat(block_format)
                edit.endEditBlock()

                restored = QTextCursor(document)
                maximum = max(0, document.characterCount() - 1)
                restored.setPosition(min(current_anchor, maximum))
                restored.setPosition(
                    min(current_position, maximum), QTextCursor.MoveMode.KeepAnchor
                )
                self.setTextCursor(restored)
                self._force_rebuild_flow_guides()
                self.fit_embedded_content()
                return True
            finally:
                self._maintaining_terminal_exit_line = False

        last_meaningful = last_block
        while last_meaningful.isValid() and not last_meaningful.text().strip():
            last_meaningful = last_meaningful.previous()
        if (
            not last_meaningful.isValid()
            or last_meaningful.blockNumber() >= len(self._flow_layout.rows)
        ):
            return False
        tail_row = self._flow_layout.rows[last_meaningful.blockNumber()]
        if (
            tail_row.role != "tail"
            or tail_row.lane < 0
            or last_meaningful.blockNumber() not in self._structural_hidden_flow_rows
        ):
            return False

        self._maintaining_terminal_exit_line = True
        current = self.textCursor()
        current_position = current.position()
        current_anchor = current.anchor()
        try:
            if last_block != last_meaningful:
                if not self._is_terminal_exit_block(last_block):
                    self._set_terminal_exit_block(last_block, synthetic=False)
                return True

            edit = QTextCursor(document)
            edit.movePosition(QTextCursor.MoveOperation.End)
            if merge_previous and document.isUndoAvailable():
                edit.joinPreviousEditBlock()
            else:
                edit.beginEditBlock()
            edit.insertText("\n")
            exit_block = edit.block()
            block_format = edit.blockFormat()
            block_format.setProperty(_LOGICAL_INDENT_PROPERTY, " " * tail_row.next_indent)
            block_format.setProperty(_TERMINAL_EXIT_LINE_PROPERTY, True)
            block_format.setProperty(_SYNTHETIC_EXIT_LINE_PROPERTY, True)
            edit.setBlockFormat(block_format)
            edit.endEditBlock()

            restored = QTextCursor(document)
            maximum = max(0, document.characterCount() - 1)
            restored.setPosition(min(current_anchor, maximum))
            restored.setPosition(
                min(current_position, maximum), QTextCursor.MoveMode.KeepAnchor
            )
            self.setTextCursor(restored)
            self._force_rebuild_flow_guides()
            self.fit_embedded_content()
            return exit_block.isValid()
        finally:
            self._maintaining_terminal_exit_line = False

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
            # 只有选区完整包含流程头并跨入正文时，才按“当前代码块”
            # 删除。单独选中流程头仍沿用原有语义：移除外壳并保留正文。
            head_end = (
                start_block.next().position()
                if start_block.next().isValid()
                else start_block.position() + len(start_block.text())
            )
            if selection_start > start_block.position() or selection_end <= head_end:
                continue
            group_end = (
                end_block.next().position()
                if end_block.next().isValid()
                else end_block.position() + len(end_block.text())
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
        target_columns = max(0, current_columns + delta)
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
        trimmed = normalize_table_flow_command_line(trimmed)
        if trimmed == text and not leading:
            return
        old_column = cursor.positionInBlock()
        body_column = max(0, old_column - leading_length)
        normalized_prefix = normalize_table_flow_command_line(body[:body_column])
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
        next_block = block.next()
        if next_block.isValid() and next_block.text().strip().lstrip(".").startswith(tail):
            return

        parent_indent = self._logical_indent(block)
        head_suffix = "" if "(" in line or "（" in line else " ()"
        tail_name = flow_command_table_name(tail)
        tail_suffix = tail_name if flow_command_key(tail) == "if_end" else tail_name + " ()"
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        cursor.beginEditBlock()
        body_rows: tuple[int, ...]
        structure_rows: tuple[int, ...]
        if flow_command_key(text) in {"if_start", "if_true"}:
            cursor.insertText(
                head_suffix
                + "\n\n"
                + flow_command_table_name("否则")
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
            command = _complete_flow_head_command(start_block.text()) if start_block.isValid() else ""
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

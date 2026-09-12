"""表格正文的原生文本编辑层，列表负责行装饰，此层负责完整文本操作。"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFrame, QPlainTextEdit

from ui.code_editor import CodeEditor


class StructuredTextEditor(CodeEditor):
    """每段正文共用一个文档，保留 Qt 的跨行选区、输入法和撤销栈。"""

    def __init__(self, owner, parent):
        self.owner = owner
        super().__init__(owner.syntax_registry, show_flow_guides=False, parent=parent)
        # 保留旧对象名，外部样式和插件可以继续识别表格正文编辑层。
        self.setObjectName("StructuredInlineRowEditor")
        self.setFrameStyle(QFrame.Shape.NoFrame)
        self.setStyleSheet(
            "QPlainTextEdit#StructuredInlineRowEditor {"
            " background: transparent; color: #d4d4d4; border: 0; padding: 0;"
            " selection-background-color: #094771; selection-color: #ffffff; }"
            "QPlainTextEdit#StructuredInlineRowEditor::viewport {"
            " background: transparent; }"
        )
        # 样式表设置透明背景后重新应用调色板，确保 Qt 样式仍保留
        # 统一的文本和选区颜色。
        palette = self.palette()
        palette.setColor(palette.ColorRole.Base, QColor("#1e1e1e"))
        palette.setColor(palette.ColorRole.Text, QColor("#d4d4d4"))
        self.setPalette(palette)
        self.setContentsMargins(0, 0, 0, 0)
        self.document().setDocumentMargin(0)
        # 编辑层覆盖在列表委托之上；必须透明，否则点击进入编辑后会用
        # 不透明背景遮住进入缩进区的流程线。
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        # 保留统一的深色调色板；透明样式和属性负责让底层委托流程线可见。
        palette = self.palette()
        palette.setColor(palette.ColorRole.Base, QColor("#1e1e1e"))
        palette.setColor(palette.ColorRole.Text, QColor("#d4d4d4"))
        self.setPalette(palette)
        self.setPlaceholderText("")
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # 文本层只负责绘制和原生键盘编辑；鼠标由外层列表统一映射，
        # 这样拖动时不会因覆盖层抢走鼠标抓取而丢失跨行选区。
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def update_line_number_area(self, _rect, _dy):
        # 行号、断点和流程线由列表绘制，无需更新原生编辑器的侧栏。
        pass

    def update_line_number_width(self, _count):
        self.setViewportMargins(0, 0, 0, 0)
        self._position_gutters()

    def _position_gutters(self):
        for name in ("line_number_area", "flow_guide_area", "parameter_marker_area"):
            area = getattr(self, name, None)
            if area is not None:
                area.hide()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.owner.activated.emit()

    def showEvent(self, event):
        # Qt 在透明窗口部件首次显示时可能重建样式调色板，重新应用
        # 编辑器颜色，避免点击进入编辑后文字颜色变黑。
        palette = self.palette()
        palette.setColor(palette.ColorRole.Base, QColor("#1e1e1e"))
        palette.setColor(palette.ColorRole.Text, QColor("#d4d4d4"))
        palette.setColor(palette.ColorRole.Highlight, QColor("#094771"))
        palette.setColor(palette.ColorRole.HighlightedText, QColor("#ffffff"))
        self.setPalette(palette)
        super().showEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Insert and not event.modifiers():
            self.owner.insert_row_after_current()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu()
        menu.addSeparator()
        menu.addAction("在下方插入行", self.owner.insert_row_after_current)
        menu.exec(event.globalPos())
        menu.deleteLater()

    def wheelEvent(self, event):
        # 正文高度随文本增长，纵向滚动交给外层子程序页面。
        event.ignore()

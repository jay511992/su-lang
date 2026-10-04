"""Agent 展示控件；只处理排版和用户意图，不调用模型或修改工作区。"""

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ui.icons import SolutionIcons


class ElidedLabel(QLabel):
    """保留完整文本和提示，绘制时省略超出侧栏宽度的部分。"""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setTextFormat(Qt.TextFormat.PlainText)

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setToolTip(text)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.contentsRect().width())
        self.style().drawItemText(painter, self.contentsRect(), self.alignment(), self.palette(), self.isEnabled(), text)


class AgentWelcome(QWidget):
    prompt_selected = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("AgentWelcome")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        layout.addStretch(1)
        icons = SolutionIcons()
        logo = QLabel()
        logo.setPixmap(icons.icon("agent").pixmap(QSize(32, 32)))
        layout.addWidget(logo)
        title = QLabel("从一个想法开始")
        title.setObjectName("AgentWelcomeTitle")
        layout.addWidget(title)
        description = QLabel("阅读项目、修复问题，或生成新的易代码。")
        description.setObjectName("AgentWelcomeHint")
        description.setWordWrap(True)
        layout.addWidget(description)
        suggestions = (
            ("search", "了解当前项目", "请阅读当前项目，说明项目结构、主要功能和代码入口。"),
            ("check", "检查代码问题", "请检查当前项目的易代码，说明发现的问题并给出修复建议。"),
            ("new_session", "帮我实现功能", "请帮我在当前项目中实现以下功能：\n"),
        )
        for icon, label, prompt in suggestions:
            button = QPushButton(label)
            button.setObjectName("AgentSuggestion")
            button.setIcon(icons.icon(icon))
            button.clicked.connect(lambda checked=False, value=prompt: self.prompt_selected.emit(value))
            layout.addWidget(button)
        note = QLabel("源码修改会先生成差异，审阅后再应用。")
        note.setObjectName("AgentWelcomeHint")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(2)

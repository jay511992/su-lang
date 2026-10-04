"""AI Agent 面板的独立视觉主题；只存放 Qt 样式，避免业务逻辑与布局颜色混在一起。"""

PANEL_QSS = """
QWidget#AgentPanel { background: #181a1f; color: #c9d1d9; }
QWidget#AgentPanel QFrame#AgentHeader { background: #20242b; border: 1px solid #2d333b; border-radius: 6px; }
QWidget#AgentPanel QFrame#AgentComposer { background: #20242b; border: 1px solid #343c47; border-radius: 6px; }
QWidget#AgentPanel QFrame#AgentStatusBar { background: #1d2127; border: 1px solid #2b323b; border-radius: 5px; }
QLabel#AgentTitle { color: #e6edf3; font-size: 15px; font-weight: 700; }
QLabel#AgentSubtitle { color: #8793a2; font-size: 11px; }
QLabel#AgentBrand { color: #79c0ff; font-size: 20px; font-weight: 700; }
QLabel#AgentStatusDot { color: #7ee787; font-size: 13px; }
QLabel#AgentStatusText { color: #c9d1d9; font-size: 11px; }
QLabel#AgentStatusMeta { color: #7d8794; font-size: 11px; }
QWidget#AgentPanel QPushButton, QWidget#AgentPanel QToolButton { color: #b9c4d0; background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 4px 6px; }
QWidget#AgentPanel QPushButton:hover, QWidget#AgentPanel QToolButton:hover { background: #2d333b; border-color: #3d4652; color: #f0f6fc; }
QWidget#AgentPanel QPushButton:pressed, QWidget#AgentPanel QToolButton:pressed { background: #303b49; }
QWidget#AgentPanel QPushButton:disabled, QWidget#AgentPanel QToolButton:disabled { color: #59636f; }
QWidget#AgentPanel QPushButton#AgentApply { background: #238636; color: #ffffff; border-color: #2ea043; font-weight: 600; }
QWidget#AgentPanel QPushButton#AgentApply:hover { background: #2ea043; }
QWidget#AgentPanel QPushButton#AgentApply:disabled { background: #26352c; color: #617366; border-color: #334b38; }
QWidget#AgentPanel QPushButton#AgentSend { background: #1f6feb; color: #ffffff; border-color: #388bfd; font-weight: 600; padding-left: 9px; padding-right: 9px; }
QWidget#AgentPanel QPushButton#AgentSend:hover { background: #388bfd; }
QWidget#AgentPanel QPushButton#AgentSend:disabled { background: #263b5b; color: #7188aa; border-color: #304d76; }
QWidget#AgentPanel QPushButton#AgentStop { color: #f2a6a6; }
QWidget#AgentPanel QComboBox { color: #c9d1d9; background: #1b1f24; border: 1px solid #343c47; border-radius: 4px; padding: 4px 7px; }
QWidget#AgentPanel QComboBox:hover, QWidget#AgentPanel QComboBox:focus { border-color: #4b8ac7; }
QWidget#AgentPanel QComboBox QAbstractItemView { background: #20242b; color: #d8dee7; selection-background-color: #264f78; }
QWidget#AgentPanel QTabWidget::pane { border: 1px solid #2d333b; border-radius: 6px; background: #1b1f24; top: -1px; }
QWidget#AgentPanel QTabBar::tab { color: #7d8794; background: transparent; padding: 5px 11px; border-bottom: 2px solid transparent; }
QWidget#AgentPanel QTabBar::tab:selected { color: #e6edf3; border-bottom-color: #58a6ff; }
QWidget#AgentPanel QTabBar::tab:hover { color: #c9d1d9; }
QWidget#AgentPanel QLabel#AgentActivityHint { color: #929aa5; font-size: 11px; }
QWidget#AgentPanel QPlainTextEdit#AgentInput { color: #d8dee7; background: #171a1f; border: 1px solid #414b58; border-radius: 5px; padding: 7px 8px; selection-background-color: #264f78; }
QWidget#AgentPanel QPlainTextEdit#AgentInput:focus { border-color: #58a6ff; background: #1b2027; }
QWidget#AgentPanel QLabel#AgentInputHint { color: #7d8794; font-size: 11px; }
QWidget#AgentPanel QLabel#AgentComposerTitle { color: #c9d1d9; font-size: 11px; font-weight: 600; }
QWidget#AgentPanel QLabel#AgentReviewSummary { color: #aeb8c6; background: #20242b; border: 1px solid #3d454f; border-radius: 5px; padding: 8px 9px; }
QWidget#AgentPanel QListWidget, QWidget#AgentPanel QPlainTextEdit#AgentDiff { background: #171a1f; border: 1px solid #303741; border-radius: 5px; }
QWidget#AgentPanel QWidget#AgentWelcome { background: #1b1f24; }
QWidget#AgentPanel QLabel#AgentWelcomeTitle { color: #e6edf3; font-size: 15px; font-weight: 600; }
QWidget#AgentPanel QLabel#AgentWelcomeHint { color: #8b949e; font-size: 11px; }
QWidget#AgentPanel QPushButton#AgentSuggestion { color: #c9d1d9; background: #20242b; border: 1px solid #343c47; text-align: left; padding: 6px 8px; }
QWidget#AgentPanel QPushButton#AgentSuggestion:hover { background: #26384b; border-color: #4b8ac7; }
"""


SETTINGS_QSS = """
QDialog { background: #181a1f; color: #c9d1d9; }
QLabel#AgentSettingsTitle { color: #e6edf3; font-size: 16px; font-weight: 700; }
QLabel#AgentSettingsSubtitle { color: #8b949e; font-size: 11px; }
QFrame#AgentSettingsCard { background: #20242b; border: 1px solid #303741; border-radius: 7px; }
QLineEdit, QComboBox, QSpinBox { color: #d8dee7; background: #171a1f; border: 1px solid #414b58; border-radius: 5px; padding: 6px 8px; min-height: 16px; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border-color: #58a6ff; }
QCheckBox { color: #c9d1d9; spacing: 7px; }
QPushButton { color: #c9d1d9; background: #2d333b; border: 1px solid #444c56; border-radius: 5px; padding: 6px 10px; }
QPushButton:hover { background: #3a4552; }
QDialogButtonBox QPushButton[text=保存] { background: #1f6feb; color: white; border-color: #388bfd; font-weight: 600; }
QLabel#AgentSettingsNote { color: #8b949e; background: #1d2127; border: 1px solid #303741; border-radius: 5px; padding: 8px; }
QLabel#AgentSettingsError { color: #f2a6a6; }
"""

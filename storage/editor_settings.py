from __future__ import annotations

from PySide6.QtCore import QSettings

from model.editor_settings import EditorSettings
from storage.user_settings import create_user_settings


class EditorSettingsStore:
    """使用系统用户配置保存跨项目编辑器选项。"""

    # 分组名称是用户配置兼容契约，重置只删除本组，保留其他页面设置。
    GROUP = "editor"

    def __init__(self, settings: QSettings | None = None):
        self.settings = settings if settings is not None else create_user_settings()

    def load(self) -> EditorSettings:
        defaults = EditorSettings.defaults().to_dict()
        self.settings.beginGroup(self.GROUP)
        try:
            values = {name: self.settings.value(name, default) for name, default in defaults.items()}
        finally:
            self.settings.endGroup()
        return EditorSettings.from_mapping(values)

    def save(self, editor_settings: EditorSettings) -> None:
        values = editor_settings.normalized().to_dict()
        self.settings.beginGroup(self.GROUP)
        try:
            for name, value in values.items():
                self.settings.setValue(name, value)
        finally:
            self.settings.endGroup()
        self.settings.sync()

    def reset(self) -> EditorSettings:
        self.settings.beginGroup(self.GROUP)
        try:
            self.settings.remove("")
        finally:
            self.settings.endGroup()
        self.settings.sync()
        return EditorSettings.defaults()

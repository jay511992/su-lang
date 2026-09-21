"""用户设置的统一命名空间；项目内容仍由 ProjectDocument 保存。"""

from PySide6.QtCore import QSettings

# 这两个名称决定 QSettings 的存储位置。修改前必须提供旧配置迁移，
# 否则用户会丢失编辑器选项和新建项目目录；Windows 默认使用当前用户注册表。
SETTINGS_ORGANIZATION = "SuLang"
SETTINGS_APPLICATION = "SuLangIDE"


def create_user_settings() -> QSettings:
    """每个调用方取得独立对象，避免 beginGroup 状态在不同页面间串用。"""
    return QSettings(SETTINGS_ORGANIZATION, SETTINGS_APPLICATION)

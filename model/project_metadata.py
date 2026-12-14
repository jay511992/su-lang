"""``Program.metadata`` 的类型化投影与统一校验。

``Program.metadata`` 历史上是一个 ``dict[str, Any]``，承载了项目类型、UI 框架、
构建配置、模块引用映射、断点与工作区会话等核心语义。本模块把这些散落的
字符串键收敛为常量与读写函数，提供：

* 键常量（避免拼写错误在 UI / state / compiler / storage 四处静默传递）；
* 带默认值与类型校验的 getter（读侧防御性解析，坏数据不扩散）；
* 统一校验函数 :func:`validate_metadata`，供模型校验器与测试复用。

设计取舍：不替换 ``metadata`` 字典本身（兼容旧项目文件、第三方插件与既有
序列化），而是作为渐进式投影层。调用方可按需迁移到这些 helpers，旧代码
在可预见期内仍可正常工作。
"""

from __future__ import annotations

from typing import Any, Final

from model.build_configuration import BuildConfiguration

# ---- 键常量 -----------------------------------------------------------------

KEY_AUTHOR: Final = "author"
KEY_BUILD_CONFIGURATION: Final = "build_configuration"
KEY_CPP_EMBED: Final = "cpp_embed"
KEY_CPP_EMBEDS: Final = "cpp_embeds"
KEY_DEBUG_BREAKPOINTS: Final = "debug_breakpoints"
KEY_DLL_COMMANDS: Final = "dll_commands"
KEY_E_PROJECT: Final = "e_project"
KEY_MODULE_ASSEMBLY_IDS: Final = "module_assembly_ids"
KEY_MODULE_CONSTANT_IDS: Final = "module_constant_ids"
KEY_MODULE_TYPE_IDS: Final = "module_type_ids"
KEY_PROJECT_TEMPLATE: Final = "project_template"
KEY_SOURCE_FILE: Final = "source_file"
KEY_SOURCE_FOLDERS: Final = "source_folders"
KEY_SOURCE_FORMAT: Final = "source_format"
KEY_SPLIT_DECLARATION_FILES: Final = "split_declaration_files"
KEY_SUBSYSTEM: Final = "subsystem"
KEY_TARGET_KIND: Final = "target_kind"
KEY_UI_FRAMEWORK: Final = "ui_framework"
KEY_WORKSPACE_SESSION: Final = "workspace_session"

ALL_KEYS: Final[frozenset[str]] = frozenset({
    KEY_AUTHOR, KEY_BUILD_CONFIGURATION, KEY_CPP_EMBED, KEY_CPP_EMBEDS,
    KEY_DEBUG_BREAKPOINTS, KEY_DLL_COMMANDS, KEY_E_PROJECT, KEY_MODULE_ASSEMBLY_IDS,
    KEY_MODULE_CONSTANT_IDS, KEY_MODULE_TYPE_IDS, KEY_PROJECT_TEMPLATE, KEY_SOURCE_FILE,
    KEY_SOURCE_FOLDERS, KEY_SOURCE_FORMAT, KEY_SPLIT_DECLARATION_FILES, KEY_SUBSYSTEM,
    KEY_TARGET_KIND, KEY_UI_FRAMEWORK, KEY_WORKSPACE_SESSION,
})

# ---- 枚举值域 ---------------------------------------------------------------

TARGET_KIND_EXECUTABLE: Final = "executable"
TARGET_KIND_LIBRARY: Final = "library"
VALID_TARGET_KINDS: Final[frozenset[str]] = frozenset({TARGET_KIND_EXECUTABLE, TARGET_KIND_LIBRARY})

UI_FRAMEWORK_NONE: Final = ""
UI_FRAMEWORK_DUI: Final = "dui"
VALID_UI_FRAMEWORKS: Final[frozenset[str]] = frozenset({UI_FRAMEWORK_NONE, UI_FRAMEWORK_DUI})

SUBSYSTEM_WINDOWS: Final = "windows"
SUBSYSTEM_CONSOLE: Final = "console"
VALID_SUBSYSTEMS: Final[frozenset[str]] = frozenset({SUBSYSTEM_WINDOWS, SUBSYSTEM_CONSOLE})

# ---- 读侧类型化投影 ---------------------------------------------------------


def target_kind(metadata: dict[str, Any]) -> str:
    """返回目标类型；非法值回退为可执行文件。"""
    value = metadata.get(KEY_TARGET_KIND, TARGET_KIND_EXECUTABLE)
    return value if value in VALID_TARGET_KINDS else TARGET_KIND_EXECUTABLE


def ui_framework(metadata: dict[str, Any]) -> str:
    """返回 UI 框架；非法值回退为空（无 UI 框架）。"""
    value = metadata.get(KEY_UI_FRAMEWORK, UI_FRAMEWORK_NONE)
    return value if isinstance(value, str) and value in VALID_UI_FRAMEWORKS else UI_FRAMEWORK_NONE


def subsystem(metadata: dict[str, Any]) -> str:
    """返回子系统；非法值回退为控制台。"""
    value = metadata.get(KEY_SUBSYSTEM, SUBSYSTEM_CONSOLE)
    return value if value in VALID_SUBSYSTEMS else SUBSYSTEM_CONSOLE


def source_folders(metadata: dict[str, Any]) -> list[str]:
    """返回源码目录列表的副本；坏数据返回空列表。"""
    value = metadata.get(KEY_SOURCE_FOLDERS, [])
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item.strip()]


def build_configuration(metadata: dict[str, Any]) -> BuildConfiguration | None:
    """解析构建配置；坏数据返回 ``None``（由调用方决定是否报错）。"""
    value = metadata.get(KEY_BUILD_CONFIGURATION)
    if value is None:
        return None
    try:
        return BuildConfiguration.from_dict(value)
    except (ValueError, TypeError):
        return None


def id_mapping(metadata: dict[str, Any], key: str) -> dict[str, list[str]]:
    """读取模块 ID 映射；坏数据返回空字典。"""
    value = metadata.get(key)
    if not isinstance(value, dict):
        return {}
    return {
        str(name): [item for item in values if isinstance(item, str)]
        for name, values in value.items()
        if isinstance(values, list)
    }


def workspace_session(metadata: dict[str, Any]) -> dict[str, Any]:
    """返回工作区会话的独立副本；坏数据返回空字典。"""
    value = metadata.get(KEY_WORKSPACE_SESSION)
    return dict(value) if isinstance(value, dict) else {}


# ---- 统一校验 ---------------------------------------------------------------


def validate_metadata(metadata: dict[str, Any]) -> list[str]:
    """返回元数据中的问题文本；无问题返回空列表。

    校验规则与 ``model.validator.ModelValidator`` 现有的 UI 框架 / 目标类型 /
    子系统规则保持一致，供需要快速校验的场景复用。未知键不报错，以兼容
    插件写入的扩展字段。
    """
    problems: list[str] = []
    if not isinstance(metadata, dict):
        return ["项目元数据必须是对象"]

    value = metadata.get(KEY_UI_FRAMEWORK, UI_FRAMEWORK_NONE)
    if not isinstance(value, str):
        problems.append("UI 框架必须是文本")
    elif value not in VALID_UI_FRAMEWORKS:
        problems.append(f"不支持的 UI 框架：{value}")
    elif value == UI_FRAMEWORK_DUI:
        if target_kind(metadata) != TARGET_KIND_EXECUTABLE:
            problems.append("DUI 项目必须是可执行目标")
        if subsystem(metadata) != SUBSYSTEM_WINDOWS:
            problems.append("DUI 项目必须是 Windows 子系统")

    value = metadata.get(KEY_TARGET_KIND, TARGET_KIND_EXECUTABLE)
    if value not in VALID_TARGET_KINDS:
        problems.append(f"不支持的目标类型：{value}")

    value = metadata.get(KEY_SUBSYSTEM, SUBSYSTEM_CONSOLE)
    if value not in VALID_SUBSYSTEMS:
        problems.append(f"不支持的子系统：{value}")

    value = metadata.get(KEY_SOURCE_FOLDERS, [])
    if not isinstance(value, list):
        problems.append("源码目录必须是字符串列表")
    elif any(not isinstance(item, str) or not item.strip() for item in value):
        problems.append("源码目录不能为空")

    value = metadata.get(KEY_BUILD_CONFIGURATION)
    if value is not None and build_configuration(metadata) is None:
        problems.append("构建配置无效")

    for key in (KEY_MODULE_ASSEMBLY_IDS, KEY_MODULE_CONSTANT_IDS, KEY_MODULE_TYPE_IDS):
        if key in metadata and not isinstance(metadata[key], dict):
            problems.append(f"{key} 必须是对象")

    if KEY_DEBUG_BREAKPOINTS in metadata and not isinstance(metadata[KEY_DEBUG_BREAKPOINTS], list):
        problems.append("断点列表必须是数组")

    if KEY_WORKSPACE_SESSION in metadata and not isinstance(metadata[KEY_WORKSPACE_SESSION], dict):
        problems.append("工作区会话必须是对象")

    return problems

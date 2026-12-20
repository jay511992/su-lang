"""``Program.metadata`` 的类型化投影与统一校验。

``Program.metadata`` 历史上是一个 ``dict[str, Any]``，承载了项目类型、UI 框架、
构建配置、模块引用映射、断点与工作区会话等核心语义。本模块把这些散落的
字符串键收敛为常量与读写函数，提供：

* 键常量（避免拼写错误在 UI / state / compiler / storage 四处静默传递）；
* 面向界面和构建的类型化访问器，以及保留扩展设置的构建配置写入；
* :func:`target_metadata_issues` 提供目标相关的诊断代码和说明。

继续使用 ``metadata`` 字典存储项目设置和插件扩展字段。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final, Literal, cast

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
KEY_MODULE_DLL_NAMES: Final = "module_dll_names"
KEY_MODULE_TYPE_IDS: Final = "module_type_ids"
KEY_PROJECT_TEMPLATE: Final = "project_template"
KEY_SOURCE_FILE: Final = "source_file"
KEY_SOURCE_FOLDERS: Final = "source_folders"
KEY_SPLIT_DECLARATION_FILES: Final = "split_declaration_files"
KEY_SUBSYSTEM: Final = "subsystem"
KEY_TARGET_KIND: Final = "target_kind"
KEY_UI_FRAMEWORK: Final = "ui_framework"
KEY_WORKSPACE_SESSION: Final = "workspace_session"

ALL_KEYS: Final[frozenset[str]] = frozenset({
    KEY_AUTHOR, KEY_BUILD_CONFIGURATION, KEY_CPP_EMBED, KEY_CPP_EMBEDS,
    KEY_DEBUG_BREAKPOINTS, KEY_DLL_COMMANDS, KEY_E_PROJECT, KEY_MODULE_ASSEMBLY_IDS,
    KEY_MODULE_CONSTANT_IDS, KEY_MODULE_DLL_NAMES, KEY_MODULE_TYPE_IDS, KEY_PROJECT_TEMPLATE, KEY_SOURCE_FILE,
    KEY_SOURCE_FOLDERS, KEY_SPLIT_DECLARATION_FILES, KEY_SUBSYSTEM,
    KEY_TARGET_KIND, KEY_UI_FRAMEWORK, KEY_WORKSPACE_SESSION,
})

# ---- 枚举值域 ---------------------------------------------------------------

TARGET_KIND_EXECUTABLE: Final = "executable"
TargetKind = Literal["executable", "static", "shared", "module"]
VALID_TARGET_KINDS: Final = frozenset({TARGET_KIND_EXECUTABLE, "static", "shared", "module"})

UI_FRAMEWORK_NONE: Final = ""
UI_FRAMEWORK_DUI: Final = "dui"
UI_FRAMEWORK_WIN32: Final = "win32"
VALID_UI_FRAMEWORKS: Final[frozenset[str]] = frozenset({
    UI_FRAMEWORK_NONE, UI_FRAMEWORK_DUI, UI_FRAMEWORK_WIN32,
})
UiFramework = Literal["", "dui", "win32"]

# ---- 后端能力映射 -----------------------------------------------------------

# 每个 UI 后端声明自己的支持库能力，manifest 用此字段区分组件来源。
UI_BACKEND_CAPABILITY: Final[dict[str, str]] = {
    UI_FRAMEWORK_DUI: "dui_components",
    UI_FRAMEWORK_WIN32: "win32_components",
}


def ui_backend_capability(framework: str) -> str:
    """返回后端对应的 manifest 能力标识；未知值返回空串。"""
    return UI_BACKEND_CAPABILITY.get(framework, "")

SUBSYSTEM_WINDOWS: Final = "windows"
SUBSYSTEM_CONSOLE: Final = "console"
VALID_SUBSYSTEMS: Final = frozenset({SUBSYSTEM_WINDOWS, SUBSYSTEM_CONSOLE, "library"})
Subsystem = Literal["windows", "console", "library"]

# ---- 读侧类型化投影 ---------------------------------------------------------


def target_kind(metadata: Mapping[str, object]) -> TargetKind:
    """返回目标类型；非法值回退为可执行文件。"""
    value = metadata.get(KEY_TARGET_KIND, TARGET_KIND_EXECUTABLE)
    if isinstance(value, str) and value in VALID_TARGET_KINDS:
        return cast(TargetKind, value)
    return TARGET_KIND_EXECUTABLE


def ui_framework(metadata: Mapping[str, object]) -> UiFramework:
    """返回 UI 后端标识；非法值回退为空（无 UI 框架）。"""
    value = metadata.get(KEY_UI_FRAMEWORK, UI_FRAMEWORK_NONE)
    if not isinstance(value, str) or value not in VALID_UI_FRAMEWORKS:
        return UI_FRAMEWORK_NONE
    return cast(UiFramework, value)


def subsystem(metadata: Mapping[str, object]) -> Subsystem:
    """返回子系统；非法值回退为控制台。"""
    value = metadata.get(KEY_SUBSYSTEM, SUBSYSTEM_CONSOLE)
    if isinstance(value, str) and value in VALID_SUBSYSTEMS:
        return cast(Subsystem, value)
    return SUBSYSTEM_CONSOLE


def source_folders(metadata: dict[str, Any]) -> list[str]:
    """返回源码目录列表的副本；坏数据返回空列表。"""
    value = metadata.get(KEY_SOURCE_FOLDERS, [])
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item.strip()]


def build_configuration(metadata: Mapping[str, object]) -> BuildConfiguration:
    """沿用构建配置的默认值、旧版迁移和字段诊断。"""
    return BuildConfiguration.from_dict(metadata.get(KEY_BUILD_CONFIGURATION))


def set_build_configuration(metadata: dict[str, Any], configuration: BuildConfiguration) -> None:
    """更新已知构建设置，保留其他版本或插件写入的扩展键。"""
    configuration.validate()
    previous = metadata.get(KEY_BUILD_CONFIGURATION)
    values = dict(previous) if isinstance(previous, dict) else {}
    values.update(configuration.to_dict())
    metadata[KEY_BUILD_CONFIGURATION] = values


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


def target_metadata_issues(metadata: Mapping[str, object]) -> list[tuple[str, str]]:
    """为模型校验与构建入口提供相同的字段诊断。"""
    issues: list[tuple[str, str]] = []
    kind = metadata.get(KEY_TARGET_KIND, TARGET_KIND_EXECUTABLE)
    if not isinstance(kind, str) or kind not in VALID_TARGET_KINDS:
        issues.append(("invalid_target_kind", f"不支持的目标类型：{kind}"))
    system = metadata.get(KEY_SUBSYSTEM, SUBSYSTEM_CONSOLE)
    if not isinstance(system, str) or system not in VALID_SUBSYSTEMS:
        issues.append(("invalid_subsystem", f"不支持的子系统：{system}"))
    framework = metadata.get(KEY_UI_FRAMEWORK, UI_FRAMEWORK_NONE)
    if not isinstance(framework, str):
        issues.append(("invalid_ui_framework", "UI 框架必须是文本"))
    elif framework not in VALID_UI_FRAMEWORKS:
        issues.append(("invalid_ui_framework", f"不支持的 UI 框架：{framework}"))
    elif kind == TARGET_KIND_EXECUTABLE and system == SUBSYSTEM_WINDOWS and not framework:
        issues.append(("missing_window_framework", "窗口项目必须指定 ui_framework（dui 或 win32）"))
    elif framework in (UI_FRAMEWORK_DUI, UI_FRAMEWORK_WIN32) and (kind != TARGET_KIND_EXECUTABLE or system != SUBSYSTEM_WINDOWS):
        issues.append(("invalid_ui_target", f"{framework} 项目必须是 Windows 可执行目标"))
    return issues


def validate_metadata(metadata: dict[str, Any]) -> list[str]:
    """返回元数据中的问题文本；无问题返回空列表。

    校验规则与 ``model.validator.ModelValidator`` 现有的 UI 框架 / 目标类型 /
    子系统规则保持一致，供需要快速校验的场景复用。未知键不报错，以兼容
    插件写入的扩展字段。
    """
    if not isinstance(metadata, dict):
        return ["项目元数据必须是对象"]
    problems = [message for _, message in target_metadata_issues(metadata)]

    value = metadata.get(KEY_SOURCE_FOLDERS, [])
    if not isinstance(value, list):
        problems.append("源码目录必须是字符串列表")
    elif any(not isinstance(item, str) or not item.strip() for item in value):
        problems.append("源码目录不能为空")

    try:
        build_configuration(metadata)
    except ValueError as error:
        problems.append(str(error))

    for key in (KEY_MODULE_ASSEMBLY_IDS, KEY_MODULE_CONSTANT_IDS, KEY_MODULE_TYPE_IDS, KEY_MODULE_DLL_NAMES):
        if key in metadata and not isinstance(metadata[key], dict):
            problems.append(f"{key} 必须是对象")

    if KEY_DEBUG_BREAKPOINTS in metadata and not isinstance(metadata[KEY_DEBUG_BREAKPOINTS], list):
        problems.append("断点列表必须是数组")

    if KEY_WORKSPACE_SESSION in metadata and not isinstance(metadata[KEY_WORKSPACE_SESSION], dict):
        problems.append("工作区会话必须是对象")

    return problems

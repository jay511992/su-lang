"""工程与模块 DLL 命令的读取入口。"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from model.project_metadata import KEY_DLL_COMMANDS, KEY_E_PROJECT, KEY_MODULE_DLL_NAMES

if TYPE_CHECKING:
    from model.ast import Program


# WinINet 的句柄是指针宽度，Win32 工程可用整数型，x64 工程必须能保存 64 位句柄。
WININET_HANDLE_COMMANDS = frozenset({"internetopena", "internetopenw", "internetopenurla", "internetopenurlw"})
WININET_HANDLE_PARAMETERS = frozenset({"internetopenurla", "internetopenurlw", "internetclosehandle"})


def dll_source_slot(value: str) -> str:
    text = value.strip()
    if len(text) >= 2 and (text[0], text[-1]) in {('"', '"'), ("“", "”")}:
        return text[1:-1].strip()
    return text


def dll_commands(program: Program) -> list[dict[str, Any]]:
    raw = program.metadata.get(KEY_DLL_COMMANDS)
    if not isinstance(raw, list):
        imported = program.metadata.get(KEY_E_PROJECT)
        raw = imported.get(KEY_DLL_COMMANDS) if isinstance(imported, dict) else None
    return [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []


@dataclass(frozen=True, slots=True)
class DllParameter:
    name: str
    type_name: str
    by_ref: bool
    is_array: bool
    remark: str


@dataclass(frozen=True, slots=True)
class DllCommand:
    name: str
    return_type: str
    library: str
    function: str
    remark: str
    parameters: tuple[DllParameter, ...]

    @property
    def wininet_export(self) -> str:
        return self.function.casefold() if self.library.replace("\\", "/").rsplit("/", 1)[-1].casefold() in {
            "wininet", "wininet.dll",
        } else ""


def dll_signatures(program: Program) -> tuple[DllCommand, ...]:
    """为候选、调用检查及构建提供同一份声明，忽略空名称占位行。"""
    commands = []
    for row in dll_commands(program):
        if not (name := str(row.get("name", "")).strip()):
            continue
        raw_parameters = row.get("parameters")
        parameters = tuple(
            DllParameter(key, str(item.get("type", "")).strip() or "整数型", bool(item.get("by_ref")),
                         bool(item.get("is_array")), str(item.get("remark", "")))
            for item in (raw_parameters if isinstance(raw_parameters, list) else ())
            if isinstance(item, dict) and (key := str(item.get("name", "")).strip())
        )
        commands.append(DllCommand(name, str(row.get("return_type", "")).strip() or "无返回值",
                                   dll_source_slot(str(row.get("library", ""))),
                                   dll_source_slot(str(row.get("function", ""))),
                                   str(row.get("remark", "")), parameters))
    return tuple(commands)


def dll_platform_issues(program: Program, platform: str) -> list[str]:
    if platform not in {"x64", "ARM64"}:
        return []
    issues: list[str] = []
    for command in dll_signatures(program):
        export = command.wininet_export
        if export in WININET_HANDLE_COMMANDS and command.return_type == "整数型":
            issues.append(f"DLL 命令 {command.name} 在 {platform} 的句柄返回类型需改为长整数型")
        if export in WININET_HANDLE_PARAMETERS and command.parameters and command.parameters[0].type_name == "整数型":
            issues.append(f"DLL 命令 {command.name} 在 {platform} 的参数 {command.parameters[0].name} 需改为长整数型")
    return issues


def dll_command_names(program: Program) -> Iterator[str]:
    return (str(item["name"]).strip() for item in dll_commands(program) if str(item.get("name", "")).strip())


def module_dll_names(program: Program) -> set[str]:
    """返回模块拥有的 DLL 命令名称，用于过滤和检查重名。"""
    mapping = program.metadata.get(KEY_MODULE_DLL_NAMES)
    return {
        name.casefold()
        for names in (mapping.values() if isinstance(mapping, dict) else ())
        if isinstance(names, list)
        for name in names
        if isinstance(name, str)
    }


def project_dll_commands(program: Program, *, include_unnamed: bool = False) -> list[dict[str, Any]]:
    """工程声明表显示项目自身的命令，模块声明在所属模块查看。"""
    module_names = module_dll_names(program)
    return [
        item for item in dll_commands(program)
        if ((name := str(item.get("name", "")).strip()) or include_unnamed) and name.casefold() not in module_names
    ]

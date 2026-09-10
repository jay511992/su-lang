from __future__ import annotations

from dataclasses import dataclass
import re

from model.ast import Assembly, CppEmbed, DataType, Program, Statement, Subroutine
from model.project_skeletons import WINDOW_SOURCE


@dataclass(frozen=True, slots=True)
class ProjectTemplate:
    id: str
    name: str
    description: str
    target_kind: str
    subsystem: str = "console"
    has_startup: bool = True


PROJECT_TEMPLATES: tuple[ProjectTemplate, ...] = (
    ProjectTemplate("window", "窗口程序", "Windows 桌面应用，包含可编辑的 Win32 窗口与消息循环。", "executable", "windows"),
    ProjectTemplate("console", "控制台程序", "生成带 main 入口的命令行程序。", "executable", "console"),
    ProjectTemplate("dynamic_library", "动态库", "生成可被其他程序加载的 C++ 动态库，并提供示例公开函数。", "shared", "library", False),
    ProjectTemplate("static_library", "静态库", "生成可静态链接的 C++ 静态库，并提供示例公开函数。", "static", "library", False),
    ProjectTemplate("module", "模块", "生成可由宿主程序加载的 C++ MODULE 动态库。", "module", "library", False),
)

PROJECT_METADATA_KEYS = ("project_template", "target_kind", "subsystem")


def template_by_id(template_id: str) -> ProjectTemplate:
    try:
        return next(item for item in PROJECT_TEMPLATES if item.id == template_id)
    except StopIteration as error:
        raise ValueError(f"未知项目模板：{template_id}") from error


def validate_project_name(name: str) -> str:
    value = name.strip()
    if not value:
        raise ValueError("项目名称不能为空")
    if len(value) > 128:
        raise ValueError("项目名称不能超过 128 个字符")
    if value in {".", ".."} or re.search(r'[<>:"/\\|?*\x00-\x1f]', value):
        raise ValueError("项目名称包含 Windows 不允许的字符")
    if not re.fullmatch(r"[^\W\d]\w*", value, re.UNICODE):
        raise ValueError("项目名称须以中文、字母或下划线开头，只能包含文字、数字和下划线")
    if value.casefold() in {"con", "prn", "aux", "nul", *(f"com{number}" for number in range(1, 10)),
                           *(f"lpt{number}" for number in range(1, 10))}:
        raise ValueError("项目名称不能使用 Windows 保留名称")
    return value


def create_project(template_id: str = "console", name: str = "未命名项目") -> Program:
    template = template_by_id(template_id)
    name = validate_project_name(name)
    routines = []
    if template.has_startup:
        welcome = '欢迎使用 **SuLang（速语言）**'
        default_statement = f'打印输出（“{welcome}”）' if template.subsystem == "console" else f'信息框（“{welcome}”）'
        routines.append(Subroutine(
            name="启动",
            return_type=DataType("无返回值"),
            statements=[Statement(kind="raw", text=default_statement)],
        ))
    if not template.has_startup:
        routines.append(Subroutine(
            name="示例函数",
            return_type=DataType("整数型"),
            is_public=True,
            statements=[Statement(kind="raw", text="返回（0）")],
        ))
    program = Program(name=name, assemblies=[Assembly(name="程序集1", subroutines=routines)])
    program.metadata.update({
        "project_template": template.id,
        "target_kind": template.target_kind,
        "subsystem": template.subsystem,
        # These are stable, project-level editor entry points.  They intentionally
        # remain virtual: declarations still live in their owning assembly/source
        # file, while the solution tree always exposes one place for each category.
        "fixed_files": {
            "resources": "资源.su",
            "global_variables": "全局变量.su",
            "types": "数据类型.su",
        },
    })
    program.ensure_code_files()
    if template.id == "window":
        program.code_files[0].cpp_embeds.append(CppEmbed(name="NativeWindow", content=WINDOW_SOURCE))
        embed = CppEmbed(name="CreateWindow", content="EideRunWindow();")
        routines[0].statements.append(Statement(kind="cpp_embed", metadata={"cpp_embed": embed.to_dict()}))
    return program

"""模板文件加载与项目创建；配置和数据结构位于 project_template_catalog。"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from model import project_metadata
from model.ast import Assembly, CppEmbed, Program, Statement
from model.project_entry import STARTUP_NAME, startup_routine
from model.project_template_catalog import (
    DEFAULT_TEMPLATES,
    PROJECT_METADATA_KEYS,
    TEMPLATE_ORDER,
    ProjectTemplate,
)
from model.window_form import WindowForm

# 对外入口保持稳定，调用方不需要了解模板配置的内部拆分。
__all__ = [
    "PROJECT_METADATA_KEYS",
    "PROJECT_TEMPLATES",
    "TEMPLATE_DIRECTORY",
    "ProjectTemplate",
    "create_project",
    "ensure_template_directory",
    "load_templates",
    "template_by_id",
    "validate_project_name",
]

_SOURCE_TEMPLATE_DIRECTORY = Path(__file__).resolve().parents[1] / "templates"
_INSTALLED_TEMPLATE_DIRECTORY = Path(sys.prefix) / "share" / "sulang-ide" / "templates"
TEMPLATE_DIRECTORY = (
    _SOURCE_TEMPLATE_DIRECTORY if _SOURCE_TEMPLATE_DIRECTORY.is_dir() else _INSTALLED_TEMPLATE_DIRECTORY
)


def _to_dict(template: ProjectTemplate) -> dict[str, object]:
    data: dict[str, object] = {
        "id": template.id,
        "name": template.name,
        "description": template.description,
        "target_kind": template.target_kind,
        "subsystem": template.subsystem,
        "startup_statements": list(template.startup_statements),
        "sample_statements": list(template.sample_statements),
        "file_embeds": list(template.file_embeds),
        "startup_embeds": list(template.startup_embeds),
        "ui_framework": template.ui_framework,
        "initial_content": template.initial_content,
        "assembly_name": template.assembly_name,
        "code_file_name": template.code_file_name,
        "routine_name": template.routine_name,
    }
    if template.ui_framework in {"dui", "win32"}:
        data.update(window_width=template.window_width, window_height=template.window_height)
    return data


def _window_size(width: object, height: object) -> tuple[int, int]:
    """按设计器的尺寸范围校验模板中的启动窗口宽高。"""
    if type(width) is not int or not WindowForm.MIN_WIDTH <= width <= WindowForm.MAX_DIMENSION:
        raise ValueError(f"窗口宽度必须是 {WindowForm.MIN_WIDTH} 至 {WindowForm.MAX_DIMENSION} 的整数")
    if type(height) is not int or not WindowForm.MIN_HEIGHT <= height <= WindowForm.MAX_DIMENSION:
        raise ValueError(f"窗口高度必须是 {WindowForm.MIN_HEIGHT} 至 {WindowForm.MAX_DIMENSION} 的整数")
    return width, height


def _from_dict(data: object, path: Path) -> ProjectTemplate:
    if not isinstance(data, dict):
        raise ValueError(f"模板内容必须是配置对象：{path.name}")  # noqa: TRY004
    template_id = str(data.get("id", "")).strip()
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", template_id):
        raise ValueError(f"模板 ID 无效：{path.name}")

    def strings(key: str, default: tuple[str, ...] = ()) -> tuple[str, ...]:
        value = data.get(key, list(default))
        if isinstance(value, str):
            return (value,)
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise ValueError(f"模板字段无效：{path.name}")
        return tuple(value)

    def embeds(key: str) -> tuple[dict[str, str], ...]:
        value = data.get(key, [])
        if not isinstance(value, list):
            raise ValueError(f"模板嵌入代码无效：{path.name}")  # noqa: TRY004
        return tuple(
            {"name": str(item.get("name", "NativeCode")), "content": str(item["content"])}
            for item in value
            if isinstance(item, dict) and item.get("content")
        )

    initial_content = str(data.get("initial_content", "")).strip()
    if initial_content not in {"blank", "startup", "library"}:
        raise ValueError(f"模板初始内容无效：{path.name}")
    issues = project_metadata.target_metadata_issues(data)
    if issues:
        raise ValueError(f"模板字段无效：{path.name}（{issues[0][1]}）")
    target_kind = project_metadata.target_kind(data)
    if initial_content == "blank":
        default_assembly, default_code_file, default_routine = "", "", ""
    elif target_kind == "module":
        default_assembly, default_code_file, default_routine = "ModuleAssembly", "程序启动", STARTUP_NAME
    elif initial_content == "library":
        default_assembly, default_code_file, default_routine = "LibraryAssembly", "库接口", STARTUP_NAME
    else:
        default_assembly, default_code_file, default_routine = "MainAssembly", "程序启动", STARTUP_NAME
    window = target_kind == "executable" and project_metadata.subsystem(data) == "windows"
    routine_name = str(data.get("routine_name", default_routine))
    if window and (initial_content != "blank" or routine_name):
        raise ValueError(f"窗口模板必须使用启动窗体：{path.name}")
    if not window and routine_name != STARTUP_NAME:
        raise ValueError(f"模板入口必须为{STARTUP_NAME}：{path.name}")
    width, height = _window_size(
        data.get("window_width", WindowForm.DEFAULT_WIDTH),
        data.get("window_height", WindowForm.DEFAULT_HEIGHT),
    )
    return ProjectTemplate(
        window_width=width,
        window_height=height,
        id=template_id,
        name=str(data.get("name", template_id)),
        description=str(data.get("description", "")),
        target_kind=target_kind,
        subsystem=project_metadata.subsystem(data),
        startup_statements=strings("startup_statements"),
        sample_statements=strings("sample_statements", ("返回（0）",)),
        file_embeds=embeds("file_embeds"),
        startup_embeds=embeds("startup_embeds"),
        ui_framework=project_metadata.ui_framework(data),
        initial_content=initial_content,
        assembly_name=str(data.get("assembly_name", default_assembly)),
        code_file_name=str(data.get("code_file_name", default_code_file)),
        routine_name=routine_name,
    )


def ensure_template_directory() -> Path:
    TEMPLATE_DIRECTORY.mkdir(parents=True, exist_ok=True)
    for template in DEFAULT_TEMPLATES:
        path = TEMPLATE_DIRECTORY / f"{template.id}.json"
        if not path.exists():
            path.write_text(json.dumps(_to_dict(template), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return TEMPLATE_DIRECTORY


def load_templates() -> tuple[ProjectTemplate, ...]:
    ensure_template_directory()
    templates_by_id: dict[str, ProjectTemplate] = {}
    for path in sorted(TEMPLATE_DIRECTORY.glob("*.json")):
        try:
            template = _from_dict(json.loads(path.read_text(encoding="utf-8")), path)
        except (OSError, UnicodeError, ValueError, json.JSONDecodeError):
            continue
        templates_by_id[template.id] = template
    # 单个内置模板损坏时只回退该类型，避免新建项目列表缺项。
    for template in DEFAULT_TEMPLATES:
        templates_by_id.setdefault(template.id, template)
    result = list(templates_by_id.values())
    order = {template_id: index for index, template_id in enumerate(TEMPLATE_ORDER)}
    result.sort(key=lambda item: (order.get(item.id, len(order)), item.name.casefold(), item.id.casefold()))
    return tuple(result)


# 兼容旧调用的启动时快照；需要读到模板文件修改时应调用 load_templates()。
PROJECT_TEMPLATES = load_templates()


def template_by_id(template_id: str) -> ProjectTemplate:
    for item in load_templates():
        if item.id == template_id:
            return item
    raise ValueError(f"未知项目模板：{template_id}")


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
    if value.casefold() in {"con", "prn", "aux", "nul", *(f"com{n}" for n in range(1, 10)),
                           *(f"lpt{n}" for n in range(1, 10))}:
        raise ValueError("项目名称不能使用 Windows 保留名称")
    return value


def create_project(template_id: str = "console", name: str = "未命名项目") -> Program:
    template = template_by_id(template_id)
    name = validate_project_name(name)
    content_kind = template.initial_content
    assemblies: list[Assembly] = []
    # 窗口项目（DUI 或 Win32）由设计器承载启动窗体，不生成启动子程序。
    is_window_project = template.target_kind == "executable" and template.subsystem == "windows"
    if not is_window_project:
        library = template.target_kind != "executable"
        routine = startup_routine(public=library)
        lines = template.sample_statements if content_kind == "library" else template.startup_statements
        statements = [Statement(text=line) for line in lines]
        statements.extend(Statement(kind="cpp_embed", metadata={"cpp_embed": x}) for x in template.startup_embeds)
        if statements:
            routine.statements = statements
        assemblies.append(Assembly(name=template.assembly_name or "MainAssembly", subroutines=[routine]))
    program = Program(name=name, assemblies=assemblies)
    program.metadata.update({
        project_metadata.KEY_PROJECT_TEMPLATE: template.id,
        project_metadata.KEY_TARGET_KIND: template.target_kind,
        project_metadata.KEY_SUBSYSTEM: template.subsystem,
        project_metadata.KEY_SPLIT_DECLARATION_FILES: True,
    })
    if template.ui_framework:
        program.metadata[project_metadata.KEY_UI_FRAMEWORK] = template.ui_framework
    if is_window_project:
        program.forms.append(WindowForm(title=name, width=template.window_width, height=template.window_height))
    program.ensure_code_files()
    # 新建项目使用模板约定的初始源码文件名；已有项目打开时保留原文件名。
    if program.code_files and template.code_file_name:
        program.code_files[0].name = template.code_file_name
        program.code_files[0].relative_path = f"{template.code_file_name}.su"
    if program.code_files:
        for embed in template.file_embeds:
            program.code_files[0].cpp_embeds.append(CppEmbed.from_dict(embed))
    return program

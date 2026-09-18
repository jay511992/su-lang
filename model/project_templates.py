from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from model.ast import Assembly, CppEmbed, DataType, Program, Statement, Subroutine
from model.window_form import WindowForm

_SOURCE_TEMPLATE_DIRECTORY = Path(__file__).resolve().parents[1] / "templates"
_INSTALLED_TEMPLATE_DIRECTORY = Path(sys.prefix) / "share" / "sulang-ide" / "templates"
TEMPLATE_DIRECTORY = (_SOURCE_TEMPLATE_DIRECTORY if _SOURCE_TEMPLATE_DIRECTORY.is_dir()
                      else _INSTALLED_TEMPLATE_DIRECTORY)

@dataclass(frozen=True, slots=True)
class ProjectTemplate:
    id: str
    name: str
    description: str
    target_kind: str
    subsystem: str = "console"
    has_startup: bool = True
    startup_statements: tuple[str, ...] = ()
    sample_statements: tuple[str, ...] = ("返回（0）",)
    file_embeds: tuple[dict[str, str], ...] = ()
    startup_embeds: tuple[dict[str, str], ...] = ()
    ui_framework: str = ""
    initial_content: str = ""
    assembly_name: str = "程序集1"
    code_file_name: str = "程序启动"
    routine_name: str = ""

_DEFAULT_TEMPLATES = (
    ProjectTemplate(
        "blank", "空白项目", "不预建程序集、源码文件或入口，适合从零组织工程结构。",
        "executable", "console", False, initial_content="blank", code_file_name="",
    ),
    ProjectTemplate(
        "console", "控制台程序", "生成可直接运行的命令行程序，并包含输出与等待输入示例。",
        "executable", "console", True,
        ("打印输出（“欢迎使用 **SuLang（速语言）**”）", "等待输入（）"),
        initial_content="startup", assembly_name="主程序集", code_file_name="程序启动",
        routine_name="_启动子程序",
    ),
    ProjectTemplate(
        "window", "窗口程序", "使用 MFC 的 Windows 桌面应用，包含可拖拽的窗体设计器。",
        "executable", "windows", True, (), ui_framework="mfc", initial_content="startup",
        assembly_name="主程序集", code_file_name="程序启动", routine_name="_启动子程序",
    ),
    ProjectTemplate(
        "static_library", "静态库", "生成静态链接库目标和一个示例公开函数。",
        "static", "library", False, initial_content="library", assembly_name="库程序集",
        code_file_name="库接口", routine_name="示例函数",
    ),
    ProjectTemplate(
        "dynamic_library", "动态库", "生成共享库目标和一个可导出的示例公开函数。",
        "shared", "library", False, initial_content="library", assembly_name="库程序集",
        code_file_name="库接口", routine_name="示例函数",
    ),
    ProjectTemplate(
        "module", "模块库", "生成可由宿主加载的 MODULE 动态库和 C ABI 示例入口。",
        "module", "library", False, initial_content="library", assembly_name="模块程序集",
        code_file_name="模块入口", routine_name="模块入口",
    ),
)
PROJECT_METADATA_KEYS = ("project_template", "target_kind", "subsystem", "ui_framework")
_TEMPLATE_ORDER = ("blank", "console", "window", "static_library", "dynamic_library", "module")

def _to_dict(t: ProjectTemplate):
    return {"id": t.id, "name": t.name, "description": t.description, "target_kind": t.target_kind, "subsystem": t.subsystem, "has_startup": t.has_startup, "startup_statements": list(t.startup_statements), "sample_statements": list(t.sample_statements), "file_embeds": list(t.file_embeds), "startup_embeds": list(t.startup_embeds), "ui_framework": t.ui_framework, "initial_content": t.initial_content, "assembly_name": t.assembly_name, "code_file_name": t.code_file_name, "routine_name": t.routine_name}

def _from_dict(data: dict, path: Path) -> ProjectTemplate:
    template_id = str(data.get("id", "")).strip()
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", template_id):
        raise ValueError(f"模板 ID 无效：{path.name}")
    def strings(key, default=()):
        value = data.get(key, list(default))
        if isinstance(value, str): return (value,)
        if not isinstance(value, list) or any(not isinstance(x, str) for x in value): raise ValueError(f"模板字段无效：{path.name}")
        return tuple(value)
    def embeds(key):
        value = data.get(key, [])
        if not isinstance(value, list): raise ValueError(f"模板嵌入代码无效：{path.name}")  # noqa: TRY004
        return tuple({"name": str(x.get("name", "NativeCode")), "content": str(x["content"])} for x in value if isinstance(x, dict) and x.get("content"))
    has_startup = bool(data.get("has_startup", True))
    initial_content = str(data.get("initial_content", "startup" if has_startup else "library")).strip()
    if initial_content not in {"blank", "startup", "library"}:
        raise ValueError(f"模板初始内容无效：{path.name}")
    target_kind = str(data.get("target_kind", "executable"))
    default_assembly = "" if initial_content == "blank" else "模块程序集" if target_kind == "module" else "库程序集" if initial_content == "library" else "主程序集"
    default_code_file = "" if initial_content == "blank" else "模块入口" if target_kind == "module" else "库接口" if initial_content == "library" else "程序启动"
    default_routine = "" if initial_content == "blank" else "模块入口" if target_kind == "module" else "示例函数" if initial_content == "library" else "_启动子程序"
    return ProjectTemplate(
        template_id,
        str(data.get("name", template_id)),
        str(data.get("description", "")),
        target_kind,
        str(data.get("subsystem", "console")),
        has_startup,
        strings("startup_statements"),
        strings("sample_statements", ("返回（0）",)),
        embeds("file_embeds"),
        embeds("startup_embeds"),
        str(data.get("ui_framework", "")),
        initial_content,
        str(data.get("assembly_name", default_assembly)),
        str(data.get("code_file_name", default_code_file)),
        str(data.get("routine_name", default_routine)),
    )

def ensure_template_directory() -> Path:
    TEMPLATE_DIRECTORY.mkdir(parents=True, exist_ok=True)
    for template in _DEFAULT_TEMPLATES:
        path = TEMPLATE_DIRECTORY / f"{template.id}.json"
        if not path.exists(): path.write_text(json.dumps(_to_dict(template), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
    for template in _DEFAULT_TEMPLATES:
        templates_by_id.setdefault(template.id, template)
    result = list(templates_by_id.values())
    order = {template_id: index for index, template_id in enumerate(_TEMPLATE_ORDER)}
    result.sort(key=lambda item: (order.get(item.id, len(order)), item.name.casefold(), item.id.casefold()))
    return tuple(result)

PROJECT_TEMPLATES = load_templates()

def template_by_id(template_id: str) -> ProjectTemplate:
    for item in load_templates():
        if item.id == template_id: return item
    raise ValueError(f"未知项目模板：{template_id}")

def validate_project_name(name: str) -> str:
    value = name.strip()
    if not value: raise ValueError("项目名称不能为空")
    if len(value) > 128: raise ValueError("项目名称不能超过 128 个字符")
    if value in {".", ".."} or re.search(r'[<>:"/\\|?*\x00-\x1f]', value): raise ValueError("项目名称包含 Windows 不允许的字符")
    if not re.fullmatch(r"[^\W\d]\w*", value, re.UNICODE): raise ValueError("项目名称须以中文、字母或下划线开头，只能包含文字、数字和下划线")
    if value.casefold() in {"con", "prn", "aux", "nul", *(f"com{n}" for n in range(1, 10)),
                           *(f"lpt{n}" for n in range(1, 10))}:
        raise ValueError("项目名称不能使用 Windows 保留名称")
    return value

def create_project(template_id="console", name="未命名项目") -> Program:
    template = template_by_id(template_id)
    name = validate_project_name(name)
    content_kind = template.initial_content or ("startup" if template.has_startup else "library")
    routines: list[Subroutine]
    if content_kind == "blank":
        routines = []
        assemblies: list[Assembly] = []
    elif content_kind == "startup":
        statements = [Statement(kind="raw", text=x) for x in template.startup_statements]
        statements.extend(Statement(kind="cpp_embed", metadata={"cpp_embed": x}) for x in template.startup_embeds)
        routines = [Subroutine(
            name=template.routine_name or "_启动子程序",
            return_type=DataType("无返回值"),
            statements=statements,
        )]
        assemblies = [Assembly(name=template.assembly_name or "程序集1", subroutines=routines)]
    else:
        routines = [Subroutine(
            name=template.routine_name or "示例函数",
            return_type=DataType("整数型"),
            is_public=True,
            statements=[Statement(kind="raw", text=x) for x in template.sample_statements],
        )]
        assemblies = [Assembly(name=template.assembly_name or "程序集1", subroutines=routines)]
    program = Program(name=name, assemblies=assemblies)
    program.metadata.update({"project_template": template.id, "target_kind": template.target_kind, "subsystem": template.subsystem, "fixed_files": {"resources": "资源.su", "global_variables": "全局变量.su", "types": "数据类型.su"}})
    if template.ui_framework:
        program.metadata["ui_framework"] = template.ui_framework
    if template.ui_framework == "mfc":
        program.forms.append(WindowForm(title=name))
    program.ensure_code_files()
    # 新建项目使用模板约定的初始源码文件名；已有项目打开时保留原文件名。
    if program.code_files and template.code_file_name:
        program.code_files[0].name = template.code_file_name
        program.code_files[0].relative_path = f"{template.code_file_name}.su"
    if program.code_files:
        for embed in template.file_embeds:
            program.code_files[0].cpp_embeds.append(CppEmbed.from_dict(embed))
    return program

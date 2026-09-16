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

_DEFAULT_TEMPLATES = (
    ProjectTemplate(
        "window", "窗口程序", "使用 MFC 的 Windows 桌面应用，包含可拖拽的窗体设计器。",
        "executable", "windows", True, (), ui_framework="mfc",
    ),
    ProjectTemplate("console", "控制台程序", "生成带 main 入口的命令行程序。", "executable", "console", True, ("打印输出（“欢迎使用 **SuLang（速语言）**”）", "等待输入（）")),
    ProjectTemplate("dynamic_library", "动态库", "生成可被其他程序加载的 C++ 动态库，并提供示例公开函数。", "shared", "library", False),
    ProjectTemplate("static_library", "静态库", "生成可静态链接的 C++ 静态库，并提供示例公开函数。", "static", "library", False),
    ProjectTemplate("module", "模块", "生成可由宿主程序加载的 C++ MODULE 动态库。", "module", "library", False),
)
PROJECT_METADATA_KEYS = ("project_template", "target_kind", "subsystem", "ui_framework")

def _to_dict(t: ProjectTemplate):
    return {"id": t.id, "name": t.name, "description": t.description, "target_kind": t.target_kind, "subsystem": t.subsystem, "has_startup": t.has_startup, "startup_statements": list(t.startup_statements), "sample_statements": list(t.sample_statements), "file_embeds": list(t.file_embeds), "startup_embeds": list(t.startup_embeds), "ui_framework": t.ui_framework}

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
    return ProjectTemplate(template_id, str(data.get("name", template_id)), str(data.get("description", "")), str(data.get("target_kind", "executable")), str(data.get("subsystem", "console")), bool(data.get("has_startup", True)), strings("startup_statements"), strings("sample_statements", ("返回（0）",)), embeds("file_embeds"), embeds("startup_embeds"), str(data.get("ui_framework", "")))

def ensure_template_directory() -> Path:
    TEMPLATE_DIRECTORY.mkdir(parents=True, exist_ok=True)
    for template in _DEFAULT_TEMPLATES:
        path = TEMPLATE_DIRECTORY / f"{template.id}.json"
        if not path.exists(): path.write_text(json.dumps(_to_dict(template), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return TEMPLATE_DIRECTORY

def load_templates() -> tuple[ProjectTemplate, ...]:
    ensure_template_directory()
    result = []
    for path in sorted(TEMPLATE_DIRECTORY.glob("*.json")):
        try: result.append(_from_dict(json.loads(path.read_text(encoding="utf-8")), path))
        except (OSError, UnicodeError, ValueError, json.JSONDecodeError): continue
    return tuple(result) or _DEFAULT_TEMPLATES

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
    if template.has_startup:
        statements = [Statement(kind="raw", text=x) for x in template.startup_statements]
        statements.extend(Statement(kind="cpp_embed", metadata={"cpp_embed": x}) for x in template.startup_embeds)
        routines = [Subroutine(name="_启动子程序", return_type=DataType("无返回值"), statements=statements)]
    else:
        routines = [Subroutine(name="示例函数", return_type=DataType("整数型"), is_public=True, statements=[Statement(kind="raw", text=x) for x in template.sample_statements])]
    program = Program(name=name, assemblies=[Assembly(name="程序集1", subroutines=routines)])
    program.metadata.update({"project_template": template.id, "target_kind": template.target_kind, "subsystem": template.subsystem, "fixed_files": {"resources": "资源.su", "global_variables": "全局变量.su", "types": "数据类型.su"}})
    if template.ui_framework:
        program.metadata["ui_framework"] = template.ui_framework
    if template.ui_framework == "mfc":
        program.forms.append(WindowForm(title=name))
    program.ensure_code_files()
    # Every newly created project has one predictable entry source file.
    # Existing projects retain their original file names when opened.
    if program.code_files:
        program.code_files[0].name = "程序启动"
        program.code_files[0].relative_path = "程序启动.su"
    for embed in template.file_embeds: program.code_files[0].cpp_embeds.append(CppEmbed.from_dict(embed))
    return program

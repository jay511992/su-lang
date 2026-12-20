"""项目模板的数据契约、内置回退配置及显示顺序，不负责文件读写。"""

from __future__ import annotations

from dataclasses import dataclass

from model.project_entry import STARTUP_NAME
from model.window_form import WindowForm


@dataclass(frozen=True, slots=True)
class ProjectTemplate:
    """模板字段同时用于 JSON 配置和内置回退；字段名属于兼容契约。"""

    id: str
    name: str
    description: str
    target_kind: str
    subsystem: str = "console"
    startup_statements: tuple[str, ...] = ()
    sample_statements: tuple[str, ...] = ("返回（0）",)
    file_embeds: tuple[dict[str, str], ...] = ()
    startup_embeds: tuple[dict[str, str], ...] = ()
    ui_framework: str = ""
    initial_content: str = "startup"
    assembly_name: str = "Assembly1"
    code_file_name: str = "程序启动"
    routine_name: str = ""
    window_width: int = WindowForm.DEFAULT_WIDTH
    window_height: int = WindowForm.DEFAULT_HEIGHT


# 内置模板缺失时用于创建 JSON，损坏时只回退对应 ID，不覆盖用户已有文件。
# 修改系统模板时同步 templates/<id>.json 与此处，避免损坏回退产生不同项目。
DEFAULT_TEMPLATES = (
    ProjectTemplate(
        id="blank",
        name="空白项目",
        description="仅创建整数型启动子程序和基础声明文件。",
        target_kind="executable",
        startup_statements=("返回（0）",),
        sample_statements=(),
        initial_content="startup",
        assembly_name="MainAssembly",
        routine_name=STARTUP_NAME,
    ),
    ProjectTemplate(
        id="console",
        name="控制台程序",
        description="生成可直接运行的命令行程序，并包含输出与等待输入示例。",
        target_kind="executable",
        startup_statements=("打印输出（“欢迎使用 SuLang（速语言）”）", "等待输入（）", "返回（0）"),
        initial_content="startup",
        assembly_name="MainAssembly",
        code_file_name="程序启动",
        routine_name=STARTUP_NAME,
    ),
    ProjectTemplate(
        id="window",
        name="窗口程序",
        description="使用 DUI界面支持库的 Windows 桌面应用，以 _启动窗口 为主窗体。",
        target_kind="executable",
        subsystem="windows",
        sample_statements=(),
        ui_framework="dui",
        initial_content="blank",
        assembly_name="",
        code_file_name="",
    ),
    ProjectTemplate(
        id="window_win32",
        name="窗口程序 (Win32)",
        description="使用基础组件支持库（Win32）的 Windows 桌面应用，以 _启动窗口 为主窗体。",
        target_kind="executable",
        subsystem="windows",
        sample_statements=(),
        ui_framework="win32",
        initial_content="blank",
        assembly_name="",
        code_file_name="",
    ),
    ProjectTemplate(
        id="static_library",
        name="静态库",
        description="生成静态链接库目标和公开的整数型启动子程序。",
        target_kind="static",
        subsystem="library",
        initial_content="library",
        assembly_name="LibraryAssembly",
        code_file_name="库接口",
        routine_name=STARTUP_NAME,
    ),
    ProjectTemplate(
        id="dynamic_library",
        name="动态库",
        description="生成共享库目标和可导出的整数型启动子程序。",
        target_kind="shared",
        subsystem="library",
        initial_content="library",
        assembly_name="LibraryAssembly",
        code_file_name="库接口",
        routine_name=STARTUP_NAME,
    ),
    ProjectTemplate(
        id="module",
        name="模块库",
        description="生成可由宿主加载的 MODULE 动态库和整数型启动子程序。",
        target_kind="module",
        subsystem="library",
        initial_content="library",
        assembly_name="ModuleAssembly",
        code_file_name="程序启动",
        routine_name=STARTUP_NAME,
    ),
)
# 写入项目元数据的模板分类；名称与顺序分别由 JSON 和稳定 ID 顺序决定。
PROJECT_METADATA_KEYS = ("project_template", "target_kind", "subsystem", "ui_framework")
TEMPLATE_ORDER = ("blank", "console", "window", "window_win32", "static_library", "dynamic_library", "module")

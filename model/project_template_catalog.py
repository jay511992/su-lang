"""项目模板的数据契约、内置回退配置及显示顺序，不负责文件读写。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ProjectTemplate:
    """模板字段同时用于 JSON 配置和内置回退；字段名属于兼容契约。"""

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
    # 显式指定时优先于旧 has_startup；允许 blank、startup、library。
    initial_content: str = ""
    assembly_name: str = "Assembly1"
    code_file_name: str = "程序启动"
    routine_name: str = ""


# 内置模板缺失时用于创建 JSON，损坏时只回退对应 ID，不覆盖用户已有文件。
# 修改系统模板时同步 templates/<id>.json 与此处，避免损坏回退产生不同项目。
DEFAULT_TEMPLATES = (
    ProjectTemplate(
        id="blank",
        name="空白项目",
        description="不预建程序集、源码文件或入口，适合从零组织工程结构。",
        target_kind="executable",
        has_startup=False,
        sample_statements=(),
        initial_content="blank",
        assembly_name="",
        code_file_name="",
    ),
    ProjectTemplate(
        id="console",
        name="控制台程序",
        description="生成可直接运行的命令行程序，并包含输出与等待输入示例。",
        target_kind="executable",
        startup_statements=("打印输出（“欢迎使用 **SuLang（速语言）**”）", "等待输入（）"),
        initial_content="startup",
        assembly_name="MainAssembly",
        code_file_name="程序启动",
        routine_name="_startup",
    ),
    ProjectTemplate(
        id="window",
        name="窗口程序",
        description="使用 MFC 的 Windows 桌面应用，包含可拖拽的窗体设计器。",
        target_kind="executable",
        subsystem="windows",
        sample_statements=("",),
        ui_framework="mfc",
        initial_content="startup",
        assembly_name="MainAssembly",
        code_file_name="程序集_启动窗口",
        routine_name="_window_created",
    ),
    ProjectTemplate(
        id="static_library",
        name="静态库",
        description="生成静态链接库目标和一个示例公开函数。",
        target_kind="static",
        subsystem="library",
        has_startup=False,
        initial_content="library",
        assembly_name="LibraryAssembly",
        code_file_name="库接口",
        routine_name="ExampleFunction",
    ),
    ProjectTemplate(
        id="dynamic_library",
        name="动态库",
        description="生成共享库目标和一个可导出的示例公开函数。",
        target_kind="shared",
        subsystem="library",
        has_startup=False,
        initial_content="library",
        assembly_name="LibraryAssembly",
        code_file_name="库接口",
        routine_name="ExampleFunction",
    ),
    ProjectTemplate(
        id="module",
        name="模块库",
        description="生成可由宿主加载的 MODULE 动态库和 C ABI 示例入口。",
        target_kind="module",
        subsystem="library",
        has_startup=False,
        initial_content="library",
        assembly_name="ModuleAssembly",
        code_file_name="模块入口",
        routine_name="ModuleEntry",
    ),
)
# 写入项目元数据的模板分类；名称与顺序分别由 JSON 和稳定 ID 顺序决定。
PROJECT_METADATA_KEYS = ("project_template", "target_kind", "subsystem", "ui_framework")
TEMPLATE_ORDER = ("blank", "console", "window", "static_library", "dynamic_library", "module")

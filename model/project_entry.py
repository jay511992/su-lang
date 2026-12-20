"""项目入口的名称、签名及归属规则，供模板、校验和源码生成共用。"""

from model import project_metadata
from model.ast import Assembly, DataType, Program, Statement, Subroutine
from model.window_form import WindowForm

STARTUP_NAME = "_启动子程序"
STARTUP_TYPE = "整数型"
STARTUP_FORM = WindowForm.DEFAULT_NAME


def is_window_project(program: Program) -> bool:
    return (
        project_metadata.ui_framework(program.metadata) in {"dui", "win32"}
        or program.metadata.get(project_metadata.KEY_PROJECT_TEMPLATE) in {"window", "window_win32"}
        or (project_metadata.target_kind(program.metadata) == "executable"
            and project_metadata.subsystem(program.metadata) == "windows")
    )


def has_project_entry_rule(program: Program) -> bool:
    # 单独解析的源码片段没有项目类型，不要求每个文件都声明入口。
    return bool(program.metadata.get(project_metadata.KEY_PROJECT_TEMPLATE)
                or project_metadata.KEY_TARGET_KIND in program.metadata or is_window_project(program))


def startup_routine(*, public: bool = False) -> Subroutine:
    return Subroutine(name=STARTUP_NAME, return_type=DataType(STARTUP_TYPE), is_public=public,
                      statements=[Statement(text="返回（0）")])


def startup_candidates(program: Program) -> list[tuple[Assembly, Subroutine]]:
    imported = project_metadata.id_mapping(program.metadata, project_metadata.KEY_MODULE_ASSEMBLY_IDS)
    excluded = {node for nodes in imported.values() for node in nodes}
    return [
        (assembly, routine)
        for assembly in program.assemblies if not assembly.is_class and assembly.id not in excluded
        for routine in assembly.subroutines if routine.name == STARTUP_NAME
    ]


def has_startup_type(routine: Subroutine) -> bool:
    return routine.return_type.name == STARTUP_TYPE and not routine.return_type.is_custom


def implicit_startup_zero(program: Program, assembly: Assembly, routine: Subroutine) -> bool:
    """校验器与生成器对入口自然结束使用相同规则。"""
    return (
        routine.name == STARTUP_NAME
        and has_startup_type(routine)
        and not is_window_project(program)
        and any(candidate is routine and owner is assembly for owner, candidate in startup_candidates(program))
    )


def entry_issue(program: Program) -> tuple[str, str, str] | None:
    """对完整构建目标检查唯一入口，返回错误代码、提示和节点 ID。"""
    if is_window_project(program):
        if not any(form.name == STARTUP_FORM for form in program.forms):
            return ("missing_startup_form", f"窗口程序必须包含名为“{STARTUP_FORM}”的窗体",
                    program.forms[0].id if program.forms else program.id)
        framework = project_metadata.ui_framework(program.metadata)
        if framework not in {"dui", "win32"}:
            return ("missing_window_framework",
                    f"请启用 DUI 或 Win32 以加载“{STARTUP_FORM}”", program.id)
        return None
    candidates = startup_candidates(program)
    if not candidates:
        return ("missing_startup", f"请在项目普通程序集中声明“{STARTUP_NAME}”，返回类型为{STARTUP_TYPE}", program.id)
    if len(candidates) > 1:
        return ("duplicate_startup", f"项目只能有一个“{STARTUP_NAME}”", candidates[1][1].id)
    routine = candidates[0][1]
    if not has_startup_type(routine):
        return ("invalid_startup_type", f"“{STARTUP_NAME}”的返回类型必须为{STARTUP_TYPE}", routine.id)
    return None

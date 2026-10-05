"""Agent 工具白名单；所有写入参数均为易源码文本。"""

from dataclasses import asdict
from threading import Event
from typing import TYPE_CHECKING

from ide_api import BuildCheckWorkspace, SourceWorkspace
from plugins.ai_agent.provider import CancelledError

if TYPE_CHECKING:
    from plugins.ai_agent.external_tools import ExternalToolRegistry


def _tool(name: str, description: str, fields: dict) -> dict:
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": fields, "required": list(fields),
                           "additionalProperties": False}}}


def _text(description: str) -> dict:
    return {"type": "string", "description": description}


TOOLS = [
    {"type": "function", "function": {
        "name": "update_plan",
        "description": "复杂任务开始时创建计划，并在当前项或完成状态变化时更新同一份计划",
        "parameters": {
            "type": "object",
            "properties": {
                "items": {"type": "array", "minItems": 1, "maxItems": 20, "items": {
                    "type": "object",
                    "properties": {
                        "title": _text("简短计划项"),
                        "status": {"type": "string", "enum": ["pending", "in_progress", "completed"]},
                    },
                    "required": ["title", "status"],
                    "additionalProperties": False,
                }},
                "explanation": _text("本次更新原因，可为空文本"),
            },
            "required": ["items", "explanation"],
            "additionalProperties": False,
        },
    }},
    _tool("list_files", "列出项目易代码文件", {}),
    _tool("read_source", "读取完整易代码（读取过的文件才可替换）", {"path": _text("项目相对路径")}),
    _tool("search_source", "按字面文本检索易代码，最多返回 80 处命中", {"text": _text("检索文本")}),
    _tool("language_help", "检索系统语法与当前启用支持库；空查询返回概览", {"query": _text("关键字或空文本")}),
    _tool("write_source", "暂存已读取文件的完整易代码，等待用户审阅后应用", {
        "path": _text("已读取文件的相对路径"), "source": _text("以 .版本 2 开始的完整易代码，不带 Markdown"),
    }),
    _tool("replace_source", "在已读取源码中精确替换唯一文本片段，失败时先重新读取", {
        "path": _text("项目相对路径"), "old_text": _text("唯一且非空的原片段"), "new_text": _text("替换片段"),
    }),
    _tool("create_source", "暂存新的 .su 程序集或类模块文件", {
        "path": _text("新文件的项目相对路径"), "source": _text("完整易代码"),
    }),
    _tool("diagnostics", "校验暂存后的整个项目，返回易代码结构、类型、调用和返回值错误", {}),
]

BUILD_CHECK_TOOL = _tool(
    "check_build",
    "使用宿主受控构建服务编译检查当前候选源码；不会运行生成程序，输出会截断并隐藏本机路径",
    {},
)


class AgentTools:
    def __init__(self, workspace: SourceWorkspace, cancellation: Event | None = None,
                 external_registry: "ExternalToolRegistry | None" = None):
        self.workspace = workspace
        self.cancellation = cancellation or Event()
        self._read_paths: set[str] = set()
        self.build_check_state = "not_run"
        self.plan: tuple[dict[str, str], ...] = ()
        self.external_registry = external_registry

    def definitions(self) -> list[dict]:
        tools = list(TOOLS)
        if isinstance(self.workspace, BuildCheckWorkspace) and self.workspace.supports_build_check():
            tools.append(BUILD_CHECK_TOOL)
        if self.external_registry is not None:
            tools.extend(self.external_registry.definitions())
        return tools

    def execute(self, name: str, arguments: dict):
        if name.startswith("external__"):
            if self.external_registry is None or not isinstance(arguments, dict):
                raise ValueError(f"外部工具未开放：{name}")
            external_result = self.external_registry.invoke(name, arguments)
            return {"output": external_result.output, "truncated": external_result.truncated}
        definition = next(
            (tool["function"] for tool in self.definitions() if tool["function"]["name"] == name), None,
        )
        if definition is None:
            raise ValueError(f"工具未开放：{name}")
        if name == "update_plan":
            return self._update_plan(arguments)
        fields = definition["parameters"]["properties"]
        if not isinstance(arguments, dict) or set(arguments) != set(fields):
            raise ValueError("工具参数名称或数量不正确")
        if any(not isinstance(value, str) for value in arguments.values()):
            raise ValueError("工具参数必须为文本")
        path = arguments.get("path", "")
        path_key = path.replace("\\", "/").casefold()
        if name == "list_files":
            return [asdict(item) for item in self.workspace.list_files()]
        if name == "read_source":
            source = self.workspace.read_source(path)
            if len(source) > 256_000:
                raise ValueError("文件过大，请先拆分为较小的易代码文件")
            self._read_paths.add(path_key)
            return {"path": path, "source": source}
        if name == "search_source":
            return self.workspace.search(arguments["text"])
        if name == "language_help":
            return self.workspace.describe_language(arguments["query"])
        if name == "diagnostics":
            return [asdict(item) for item in self.workspace.diagnostics()][:100]
        if name == "check_build":
            if self.cancellation.is_set():
                raise CancelledError()
            assert isinstance(self.workspace, BuildCheckWorkspace)
            self.build_check_state = "failed"
            result = self.workspace.check_build(self.cancellation)
            if result.cancelled or self.cancellation.is_set():
                raise CancelledError()
            self.build_check_state = "passed" if result.success else "failed"
            return {
                "success": result.success,
                "output": result.output or ("构建检查通过" if result.success else "构建检查失败"),
                "truncated": result.truncated,
                "program_started": False,
            }
        if name == "create_source":
            self.workspace.create_source(path, arguments["source"])
            self._read_paths.add(path_key)
        else:
            if path_key not in self._read_paths:
                raise ValueError("请先使用 read_source 读取完整源码，再修改文件")
            if name == "write_source":
                source = arguments["source"]
            else:
                source = self.workspace.read_source(path)
                old_text = arguments["old_text"]
                if not old_text or source.count(old_text) != 1:
                    raise ValueError("原片段须非空且唯一匹配，请重新读取源码")
                source = source.replace(old_text, arguments["new_text"], 1)
            self.workspace.stage_source(path, source)
        if self.build_check_state != "not_run":
            self.build_check_state = "stale"
        return {"staged": path, "status": "仅暂存，尚未应用到项目"}

    def _update_plan(self, arguments: dict) -> dict:
        if not isinstance(arguments, dict) or set(arguments) != {"items", "explanation"}:
            raise ValueError("计划参数名称或数量不正确")
        items = arguments["items"]
        explanation = arguments["explanation"]
        if not isinstance(items, list) or not 1 <= len(items) <= 20 or not isinstance(explanation, str):
            raise ValueError("计划须包含 1～20 个项目和文本说明")
        normalized: list[dict[str, str]] = []
        active = 0
        for item in items:
            if not isinstance(item, dict) or set(item) != {"title", "status"}:
                raise ValueError("计划项格式不正确")
            title, status = item["title"], item["status"]
            if not isinstance(title, str) or not title.strip() or len(title) > 120:
                raise ValueError("计划项标题须为 1～120 个字符")
            if status not in {"pending", "in_progress", "completed"}:
                raise ValueError("计划项状态无效")
            active += status == "in_progress"
            normalized.append({"title": " ".join(title.split()), "status": status})
        if active > 1:
            raise ValueError("任务计划同时只能有一个当前项")
        self.plan = tuple(normalized)
        return {"plan": normalized, "explanation": explanation[:500]}

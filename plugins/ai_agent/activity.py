"""后台活动事件与高层阶段摘要；不携带完整源码或工具参数。"""

from dataclasses import dataclass, field
from uuid import uuid4


@dataclass(frozen=True)
class ActivityEvent:
    key: str
    title: str
    state: str = "running"
    detail: str = ""


TOOL_LABELS = {
    "list_files": "浏览项目文件", "read_source": "读取易代码", "search_source": "检索易代码",
    "language_help": "查询语法与支持库", "write_source": "生成源码修改", "replace_source": "替换源码片段",
    "create_source": "新建源码文件", "diagnostics": "校验项目",
    "check_build": "检查项目构建",
    "update_plan": "更新任务计划",
}

PHASE_PLANNING = "planning"
PHASE_EXECUTION = "execution"
PHASE_EDITING = "editing"
PHASE_TITLES = {
    PHASE_PLANNING: "任务规划",
    PHASE_EXECUTION: "执行",
    PHASE_EDITING: "编辑",
}

_PLANNING_TOOLS = {"update_plan", "list_files", "read_source", "search_source", "language_help"}
_EDITING_TOOLS = {"write_source", "replace_source", "create_source"}


def tool_phase(name: str) -> str:
    """把内部工具归入用户可理解的三个执行阶段。"""
    if name in _PLANNING_TOOLS:
        return PHASE_PLANNING
    if name in _EDITING_TOOLS:
        return PHASE_EDITING
    return PHASE_EXECUTION


@dataclass
class PhaseStats:
    """聚合底层工具事件，避免聊天区为每次调用追加一条状态。"""

    rounds: int = 0
    tool_counts: dict[str, int] = field(default_factory=dict)
    targets: dict[str, set[str]] = field(default_factory=dict)
    errors: dict[str, list[str]] = field(default_factory=dict)
    validation_summary: str = ""
    context_compactions: int = 0
    instruction_sources: tuple[str, ...] = ()
    plan_items: tuple[dict[str, str], ...] = ()
    plan_explanation: str = ""

    def record_instruction_sources(self, sources: tuple[str, ...]) -> None:
        self.instruction_sources = tuple(dict.fromkeys(sources))

    def record_round(self, value: str) -> None:
        try:
            self.rounds = max(self.rounds, int(value.split("/", 1)[0]))
        except ValueError:
            self.rounds += 1

    def record_plan(self, items: list[dict[str, str]], explanation: str = "") -> None:
        self.plan_items = tuple(dict(item) for item in items)
        self.plan_explanation = explanation[:500]

    def record_tool(self, name: str, title: str, state: str, detail: str) -> None:
        phase = tool_phase(name)
        self.tool_counts[name] = self.tool_counts.get(name, 0) + 1
        target = title.partition("·")[2].strip()
        if target:
            self.targets.setdefault(name, set()).add(target)
        if state == "error" and detail:
            self._record_error(phase, detail)
        if name == "diagnostics" and detail:
            self.validation_summary = detail.splitlines()[0][:160]

    def record_validation(self, state: str, detail: str) -> None:
        self.tool_counts["diagnostics"] = self.tool_counts.get("diagnostics", 0) + 1
        if detail:
            self.validation_summary = detail.splitlines()[0][:160]
            if state == "error":
                self._record_error(PHASE_EXECUTION, detail)

    def record_status(self, text: str) -> None:
        if "整理较早" in text:
            self.context_compactions += 1

    def detail(self, phase: str, *, elapsed: int | None = None) -> str:
        if phase == PHASE_PLANNING:
            parts = self._planning_parts()
            fallback = "正在分析任务与项目上下文"
        elif phase == PHASE_EDITING:
            parts = self._editing_parts()
            fallback = "正在生成源码修改"
        else:
            parts = self._execution_parts()
            fallback = "正在执行并检查结果"
        summary = "，".join(parts) if parts else fallback
        if elapsed is not None:
            summary += f" · 已用时 {elapsed} 秒"
        errors = self.errors.get(phase, [])
        if errors:
            summary += "\n\n**过程详情**\n\n" + "\n\n".join(errors[-3:])
        return summary

    def _planning_parts(self) -> list[str]:
        parts: list[str] = []
        if self.plan_items:
            symbols = {"pending": "[ ]", "in_progress": "[>]", "completed": "[x]"}
            plan = "\n".join(
                f"{symbols.get(item['status'], '[ ]')} {item['title']}"
                for item in self.plan_items
            )
            parts.append((self.plan_explanation + "\n" if self.plan_explanation else "") + plan)
        if self.instruction_sources:
            parts.append("项目指令：" + "、".join(self.instruction_sources))
        files = len(self.targets.get("read_source", set()))
        if files:
            parts.append(f"已读取 {files} 个文件")
        elif self.tool_counts.get("read_source"):
            parts.append(f"已读取 {self.tool_counts['read_source']} 次")
        searches = self.tool_counts.get("search_source", 0)
        if searches:
            parts.append(f"检索 {searches} 次")
        listings = self.tool_counts.get("list_files", 0)
        if listings:
            parts.append(f"浏览项目 {listings} 次")
        helps = self.tool_counts.get("language_help", 0)
        if helps:
            parts.append(f"查询语法 {helps} 次")
        return parts

    def _execution_parts(self) -> list[str]:
        parts = [f"已完成 {self.rounds} 轮分析"] if self.rounds else []
        checks = self.tool_counts.get("diagnostics", 0)
        if checks:
            parts.append(f"检查结果 {checks} 次")
        builds = self.tool_counts.get("check_build", 0)
        if builds:
            parts.append(f"构建检查 {builds} 次")
        if self.validation_summary:
            parts.append(self.validation_summary)
        if self.context_compactions:
            parts.append("已整理上下文")
        return parts

    def _editing_parts(self) -> list[str]:
        changed = set().union(*(self.targets.get(name, set()) for name in _EDITING_TOOLS))
        edits = sum(self.tool_counts.get(name, 0) for name in ("write_source", "replace_source"))
        created = self.tool_counts.get("create_source", 0)
        parts: list[str] = []
        if changed:
            parts.append(f"已处理 {len(changed)} 个文件")
        elif edits or created:
            parts.append(f"已暂存 {edits + created} 次修改")
        if created:
            parts.append(f"新建 {created} 个文件")
        return parts

    def _record_error(self, phase: str, detail: str) -> None:
        messages = self.errors.setdefault(phase, [])
        message = detail[:1200]
        if message not in messages:
            messages.append(message)


def tool_title(name: str, arguments: object) -> str:
    label = TOOL_LABELS.get(name, "执行工具")
    if isinstance(arguments, dict):
        target = arguments.get("path") or arguments.get("text") or arguments.get("query")
        if isinstance(target, str):
            return f"{label} · {' '.join(target.split())[:120]}"
    return label


def tool_summary(name: str, result: object) -> tuple[str, str]:
    if isinstance(result, dict):
        if "error" in result:
            return "error", str(result["error"])[:2000]
        if name == "read_source":
            source = str(result.get("source", ""))
            return "done", f"已读取 {len(source.splitlines())} 行易代码"
        if "staged" in result:
            return "done", "源码已暂存，审阅并应用后才会修改项目"
        if name == "check_build" and "success" in result:
            state = "done" if result.get("success") is True else "error"
            summary = "构建检查通过" if state == "done" else "构建检查失败"
            output = str(result.get("output", "")).strip()
            suffix = "\n输出已按上限截断" if result.get("truncated") is True else ""
            return state, (summary + ("\n" + output if output else "") + suffix)[:3000]
    if isinstance(result, list):
        if name == "diagnostics":
            errors = sum(item.get("level") == "error" for item in result if isinstance(item, dict))
            warnings = sum(item.get("level") == "warning" for item in result if isinstance(item, dict))
            detail = f"{errors} 个错误，{warnings} 个警告"
            messages = [str(item.get("message", "")) for item in result[:8] if isinstance(item, dict)]
            return ("error" if errors else "done"), "\n".join([detail, *messages])[:3000]
        return "done", f"找到 {len(result)} {'个项目文件' if name == 'list_files' else '处匹配'}"
    return "done", "已取得语法帮助" if name == "language_help" else "操作完成"


MAX_ENTRIES = 500
MAX_TRANSCRIPT_CHARS = 250_000


def normalize_entries(value: object) -> list[dict]:
    """历史记录不接受任意 HTML，只恢复有界的显示数据。"""
    if not isinstance(value, list):
        return []
    entries: list[dict] = []
    remaining = MAX_TRANSCRIPT_CHARS
    for record in reversed(value[-MAX_ENTRIES:]):
        if not isinstance(record, dict) or record.get("kind") not in {"user", "assistant", "activity", "review"}:
            continue
        if not all(isinstance(record.get(key, ""), str) for key in ("key", "text", "detail", "state")):
            continue
        if remaining <= 0:
            break
        text = record.get("text", "")[-remaining:]
        remaining -= len(text)
        detail = record.get("detail", "")[:min(4000, remaining)]
        remaining -= len(detail)
        state = record.get("state", "info")
        entries.append({"key": uuid4().hex, "kind": record["kind"], "text": text, "detail": detail,
                        "state": state if state in {"running", "done", "error", "stopped", "pending", "info"}
                        else "info"})
    return list(reversed(entries))



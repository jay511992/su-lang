"""流程命令注册表。

流程命令同时被源码解析、表格编辑、流程布局和绘制使用。过去这些模块各自
维护中文命令集合，修改命令名称时很容易出现某一条链路遗漏。本模块把稳定
的命令 ``key`` 与可配置的显示名称、源码别名和绘制类型分开，调用方只依赖
注册表返回的语义信息。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from enum import Enum


class FlowRole(str, Enum):
    """流程行在结构布局中的角色。"""

    BODY = "body"
    START = "start"
    BRANCH = "branch"
    TAIL = "tail"
    CONTROL = "control"


class FlowPaintType(str, Enum):
    """流程装饰器使用的绘制类型。"""

    NONE = "none"
    START = "start"
    BRANCH = "branch"
    LOOP_TAIL = "loop_tail"
    CONDITIONAL_TAIL = "conditional_tail"
    CONTROL = "control"


@dataclass(frozen=True, slots=True)
class FlowCommandSpec:
    """一条流程命令的语义和显示配置。"""

    key: str
    canonical_name: str
    aliases: tuple[str, ...] = ()
    role: FlowRole = FlowRole.CONTROL
    paint_type: FlowPaintType = FlowPaintType.CONTROL
    pair_key: str = ""
    hidden_in_table: bool = False
    starts_block: bool = False
    closes_block: bool = False
    is_conditional: bool = False
    is_branch: bool = False

    @property
    def source_name(self) -> str:
        """返回易源码使用的点前缀命令名。"""
        return f".{self.canonical_name}"

    @property
    def table_name(self) -> str:
        """返回表格模式使用的无点命令名。"""
        return self.canonical_name


def _spec(
    key: str,
    name: str,
    *aliases: str,
    role: FlowRole = FlowRole.CONTROL,
    paint: FlowPaintType = FlowPaintType.CONTROL,
    pair_key: str = "",
    hidden: bool = False,
    starts: bool = False,
    closes: bool = False,
    conditional: bool = False,
    branch: bool = False,
) -> FlowCommandSpec:
    return FlowCommandSpec(
        key,
        name,
        tuple(alias for alias in aliases if alias),
        role,
        paint,
        pair_key,
        hidden,
        starts,
        closes,
        conditional,
        branch,
    )


# ``key`` 是跨模块稳定值，中文名称只属于默认显示配置。
DEFAULT_FLOW_COMMANDS: tuple[FlowCommandSpec, ...] = (
    _spec("if_start", "如果", "ife", role=FlowRole.START, paint=FlowPaintType.START,
          pair_key="if_end", starts=True, conditional=True),
    _spec("if_true", "如果真", "if", role=FlowRole.START, paint=FlowPaintType.START,
          pair_key="if_true_end", starts=True, conditional=True),
    _spec("else", "否则", "else", role=FlowRole.BRANCH, paint=FlowPaintType.BRANCH,
          hidden=True, branch=True, conditional=True),
    _spec("else_if", "否则如果", "elseif", "else if", role=FlowRole.BRANCH,
          paint=FlowPaintType.BRANCH, branch=True, conditional=True),
    _spec("if_end", "如果结束", "endif", "如果尾",
          role=FlowRole.TAIL, paint=FlowPaintType.CONDITIONAL_TAIL,
          pair_key="if_start", hidden=True, closes=True, conditional=True),
    _spec("if_true_end", "如果真结束", "如果真尾",
          role=FlowRole.TAIL, paint=FlowPaintType.CONDITIONAL_TAIL,
          pair_key="if_true", hidden=True, closes=True, conditional=True),
    _spec("switch", "判断", "switch", role=FlowRole.START, paint=FlowPaintType.START,
          pair_key="judge_end", starts=True, conditional=True),
    _spec("judge_start", "判断开始", "判断开始断", role=FlowRole.START, paint=FlowPaintType.START,
          pair_key="judge_finish", starts=True, conditional=True),
    _spec("judge_default", "默认", role=FlowRole.BRANCH, paint=FlowPaintType.BRANCH,
          hidden=True, branch=True, conditional=True),
    _spec("judge_finish", "判断结束", role=FlowRole.TAIL, paint=FlowPaintType.CONDITIONAL_TAIL,
          pair_key="judge_start", hidden=True, closes=True, conditional=True),
    _spec("judge_end", "判断尾", role=FlowRole.TAIL, paint=FlowPaintType.LOOP_TAIL,
          pair_key="switch", closes=True),
    _spec("while_start", "判断循环首", "while", role=FlowRole.START,
          paint=FlowPaintType.START, pair_key="while_end", starts=True),
    _spec("while_end", "判断循环尾", "wend", role=FlowRole.TAIL,
          paint=FlowPaintType.LOOP_TAIL, pair_key="while_start", closes=True),
    _spec("do_start", "循环判断首", "dowhile", role=FlowRole.START,
          paint=FlowPaintType.START, pair_key="do_end", starts=True),
    _spec("do_end", "循环判断尾", "loop", role=FlowRole.TAIL,
          paint=FlowPaintType.LOOP_TAIL, pair_key="do_start", closes=True),
    _spec("count_start", "计次循环首", "counter", role=FlowRole.START,
          paint=FlowPaintType.START, pair_key="count_end", starts=True),
    _spec("count_end", "计次循环尾", "counterloop", "CounterLoop", role=FlowRole.TAIL,
          paint=FlowPaintType.LOOP_TAIL, pair_key="count_start", closes=True),
    _spec("for_start", "变量循环首", "for", role=FlowRole.START,
          paint=FlowPaintType.START, pair_key="for_end", starts=True),
    _spec("for_end", "变量循环尾", "next", role=FlowRole.TAIL,
          paint=FlowPaintType.LOOP_TAIL, pair_key="for_start", closes=True),
    _spec("continue", "到循环尾", "continue", role=FlowRole.CONTROL,
          paint=FlowPaintType.CONTROL),
    _spec("break", "跳出循环", "break", role=FlowRole.CONTROL,
          paint=FlowPaintType.CONTROL),
    _spec("return", "返回", "return", role=FlowRole.CONTROL,
          paint=FlowPaintType.CONTROL),
    _spec("end", "结束", "end", role=FlowRole.CONTROL, paint=FlowPaintType.CONTROL),
)


class FlowCommandRegistry:
    """按稳定 key、标准名称和别名查询流程命令。"""

    def __init__(self, specs: Iterable[FlowCommandSpec] = DEFAULT_FLOW_COMMANDS) -> None:
        self._by_key: dict[str, FlowCommandSpec] = {}
        self._by_name: dict[str, str] = {}
        self._lookup_cache: dict[str, FlowCommandSpec | None] = {}
        self._revision = 0
        for spec in specs:
            self.register(spec, replace=True)

    @staticmethod
    def _normalize(value: str) -> str:
        return str(value).strip().lstrip(".").strip().casefold()

    def register(self, spec: FlowCommandSpec, *, replace: bool = False) -> FlowCommandSpec:
        """注册或替换一条命令；替换后旧显示名不再自动保留。"""
        if not spec.key:
            raise ValueError("流程命令 key 不能为空")
        if not spec.canonical_name.strip():
            raise ValueError("流程命令显示名不能为空")
        if spec.key in self._by_key and not replace:
            raise ValueError(f"流程命令 key 已存在：{spec.key}")
        candidate_names = {
            self._normalize(name)
            for name in (spec.canonical_name, *spec.aliases)
            if self._normalize(name)
        }
        for name in candidate_names:
            owner = self._by_name.get(name)
            if owner and owner != spec.key:
                raise ValueError(f"流程命令名称或别名已存在：{name}")
        self._by_key[spec.key] = spec
        self._rebuild_names()
        self._revision += 1
        return spec

    @property
    def revision(self) -> int:
        """返回配置版本，供布局层刷新兼容视图。"""
        return self._revision

    def _rebuild_names(self) -> None:
        self._lookup_cache.clear()
        self._by_name.clear()
        for spec in self._by_key.values():
            for name in (spec.canonical_name, *spec.aliases):
                normalized = self._normalize(name)
                if normalized:
                    self._by_name[normalized] = spec.key

    def spec(self, value: str) -> FlowCommandSpec | None:
        key = str(value)
        if key in self._lookup_cache:
            return self._lookup_cache[key]
        if key in self._by_key:
            return self._by_key[key]
        result = self._by_key.get(self._by_name.get(self._normalize(value), ""))
        # 普通函数名也会查询此入口；限制负缓存，命令注册时统一失效。
        if len(self._lookup_cache) >= 512:
            self._lookup_cache.clear()
        self._lookup_cache[key] = result
        return result

    def by_key(self, key: str) -> FlowCommandSpec | None:
        return self._by_key.get(str(key))

    def all(self) -> tuple[FlowCommandSpec, ...]:
        return tuple(self._by_key.values())

    def canonical(self, value: str) -> str:
        spec = self.spec(value)
        return spec.canonical_name if spec else ""

    def key(self, value: str) -> str:
        spec = self.spec(value)
        return spec.key if spec else ""

    def aliases(self, value: str) -> tuple[str, ...]:
        spec = self.spec(value)
        return (spec.canonical_name, *spec.aliases) if spec else ()

    def pair_tail(self, value: str) -> str:
        spec = self.spec(value)
        tail = self._by_key.get(spec.pair_key) if spec and spec.pair_key else None
        return tail.canonical_name if tail else ""

    def pair_head(self, value: str) -> str:
        spec = self.spec(value)
        head = self._by_key.get(spec.pair_key) if spec and spec.pair_key else None
        return head.canonical_name if head else ""

    def starts(self, value: str) -> bool:
        spec = self.spec(value)
        return bool(spec and spec.starts_block)

    def tails(self, value: str) -> bool:
        spec = self.spec(value)
        return bool(spec and spec.closes_block)

    def branches(self, value: str) -> bool:
        spec = self.spec(value)
        return bool(spec and spec.is_branch)

    def flow_only_table_commands(self) -> frozenset[str]:
        return frozenset(spec.canonical_name for spec in self._by_key.values() if spec.hidden_in_table)

    def starts_by_key(self) -> frozenset[str]:
        return frozenset(spec.key for spec in self._by_key.values() if spec.starts_block)

    def tails_by_key(self) -> frozenset[str]:
        return frozenset(spec.key for spec in self._by_key.values() if spec.closes_block)

    def branches_by_key(self) -> frozenset[str]:
        return frozenset(spec.key for spec in self._by_key.values() if spec.is_branch)

    def conditionals_by_key(self) -> frozenset[str]:
        return frozenset(spec.key for spec in self._by_key.values() if spec.is_conditional)


FLOW_COMMAND_REGISTRY = FlowCommandRegistry()


def flow_command_spec(name: str) -> FlowCommandSpec | None:
    return FLOW_COMMAND_REGISTRY.spec(name)


def register_flow_command(spec: FlowCommandSpec, *, replace: bool = False) -> FlowCommandSpec:
    """向全局注册表添加自定义命令。"""
    return FLOW_COMMAND_REGISTRY.register(spec, replace=replace)


def canonical_flow_command(name: str) -> str:
    return FLOW_COMMAND_REGISTRY.canonical(name)


def flow_command_source_name(name: str) -> str:
    """返回源码模式使用的点前缀流程命令名。"""
    spec = flow_command_spec(name)
    return spec.source_name if spec else str(name)


def flow_command_table_name(name: str) -> str:
    """返回表格模式使用的无点流程命令名。"""
    spec = flow_command_spec(name)
    return spec.table_name if spec else str(name).strip().lstrip(".")


def flow_command_key(name: str) -> str:
    return FLOW_COMMAND_REGISTRY.key(name)


def flow_command_aliases(name: str) -> tuple[str, ...]:
    return FLOW_COMMAND_REGISTRY.aliases(name)


def flow_pair_tail(name: str) -> str:
    return FLOW_COMMAND_REGISTRY.pair_tail(name)


def flow_pair_head(name: str) -> str:
    return FLOW_COMMAND_REGISTRY.pair_head(name)


def flow_pair_tails(name: str) -> frozenset[str]:
    """返回可接受的尾命令，旧如果真源码仍可用如果结束闭合。"""
    tail = flow_pair_tail(name)
    tails = {tail} if tail else set()
    if flow_command_key(name) == "if_true":
        tails.add(flow_pair_tail("if_start"))
    return frozenset(tails)


def flow_role(name: str) -> FlowRole:
    spec = flow_command_spec(name)
    return spec.role if spec else FlowRole.BODY


def flow_paint_type(name: str) -> FlowPaintType:
    spec = flow_command_spec(name)
    return spec.paint_type if spec else FlowPaintType.NONE


def is_flow_start(name: str) -> bool:
    return FLOW_COMMAND_REGISTRY.starts(name)


def is_flow_tail(name: str) -> bool:
    return FLOW_COMMAND_REGISTRY.tails(name)


def is_flow_branch(name: str) -> bool:
    return FLOW_COMMAND_REGISTRY.branches(name)


def is_flow_only_table_command(name: str) -> bool:
    spec = flow_command_spec(name)
    return bool(spec and spec.hidden_in_table)


def default_flow_pair_tails() -> dict[str, str]:
    return {
        spec.canonical_name: FLOW_COMMAND_REGISTRY.pair_tail(spec.key)
        for spec in FLOW_COMMAND_REGISTRY.all()
        if spec.starts_block and spec.pair_key
    }


def customize_flow_command(
    key: str,
    *,
    canonical_name: str | None = None,
    aliases: Iterable[str] | None = None,
    role: FlowRole | None = None,
    paint_type: FlowPaintType | None = None,
    pair_key: str | None = None,
    hidden_in_table: bool | None = None,
    starts_block: bool | None = None,
    closes_block: bool | None = None,
    is_conditional: bool | None = None,
    is_branch: bool | None = None,
) -> FlowCommandSpec:
    """按显式类型修改命令显示名或绘制配置，保持稳定 key 不变。"""
    current = FLOW_COMMAND_REGISTRY.by_key(key)
    if current is None:
        raise KeyError(key)
    updated = replace(
        current,
        canonical_name=canonical_name if canonical_name is not None else current.canonical_name,
        aliases=tuple(aliases) if aliases is not None else current.aliases,
        role=role if role is not None else current.role,
        paint_type=paint_type if paint_type is not None else current.paint_type,
        pair_key=pair_key if pair_key is not None else current.pair_key,
        hidden_in_table=(
            hidden_in_table if hidden_in_table is not None else current.hidden_in_table
        ),
        starts_block=starts_block if starts_block is not None else current.starts_block,
        closes_block=closes_block if closes_block is not None else current.closes_block,
        is_conditional=(
            is_conditional if is_conditional is not None else current.is_conditional
        ),
        is_branch=is_branch if is_branch is not None else current.is_branch,
    )
    return FLOW_COMMAND_REGISTRY.register(updated, replace=True)


__all__ = [
    "DEFAULT_FLOW_COMMANDS",
    "FLOW_COMMAND_REGISTRY",
    "FlowCommandRegistry",
    "FlowCommandSpec",
    "FlowPaintType",
    "FlowRole",
    "canonical_flow_command",
    "customize_flow_command",
    "default_flow_pair_tails",
    "flow_command_aliases",
    "flow_command_key",
    "flow_command_source_name",
    "flow_command_spec",
    "flow_command_table_name",
    "flow_paint_type",
    "flow_pair_head",
    "flow_pair_tail",
    "flow_pair_tails",
    "flow_role",
    "is_flow_branch",
    "is_flow_only_table_command",
    "is_flow_start",
    "is_flow_tail",
    "register_flow_command",
]

"""Flow-guide layout for editable, potentially incomplete SuLang source."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from modules.core_syntax import CORE_SYNTAX

_ALIASES = {item.english_name.casefold(): item.name for item in CORE_SYNTAX if item.category == "流程控制"}
_STARTS = {
    "如果": "结束如果", "如果真": "结束如果", "判断": "判断尾",
    "判断循环首": "判断循环尾", "循环判断首": "循环判断尾",
    "计次循环首": "计次循环尾", "变量循环首": "变量循环尾",
}
_TAILS = set(_STARTS.values())
_CONDITIONALS = {"如果", "如果真", "判断"}
_EXTRA_ALIASES = {
    "如果尾": "结束如果", "如果真尾": "结束如果", "结束如果": "结束如果", "endif": "结束如果",
    "else": "否则", "elseif": "否则如果", "else if": "否则如果",
}
_COMMAND = re.compile(r"^\s*\.?\s*([\w\u4e00-\u9fff]+)(?=\s|[（(]|$)")


@dataclass(slots=True)
class FlowGuideRow:
    depth: int = 0
    role: str = "body"
    lane: int = -1
    ends: list[int] = field(default_factory=list)
    # 处理完本行命令后仍打开的流程层，包含新开的头部，不包含已关闭的
    # 尾部；绘制尾部入线需结合 ends，不能把此字段直接当作整行竖线。
    active_lanes: tuple[int, ...] = ()
    # 每条活动/结束轨道对应的源码缩进，供表格模式把流程线绘制到
    # 代码块内部的空白区域，而不是固定占用行号栏右侧。
    lane_indents: tuple[tuple[int, int], ...] = ()
    # 当前行是某个流程块正文的入口时，绘制从轨道指向代码的横向箭头。
    entries: tuple[int, ...] = ()
    # 条件块按缩进自动结束时，当前普通代码行承接的主流程轨道。
    continuations: tuple[int, ...] = ()


@dataclass(slots=True)
class FlowGuideLayout:
    rows: list[FlowGuideRow] = field(default_factory=list)
    depth: int = 0
    fold_ranges: dict[int, int] = field(default_factory=dict)


@dataclass(slots=True)
class _Frame:
    command: str
    indent: int
    lane: int
    start_row: int
    indented_body: bool = False


def _register_fold_range(layout: FlowGuideLayout, frame: _Frame, end_row: int) -> None:
    """记录包含正文或尾部的可折叠流程范围。"""
    if end_row > frame.start_row:
        layout.fold_ranges[frame.start_row] = end_row


def build_flow_guides(lines: Iterable[str]) -> FlowGuideLayout:
    """Pair explicit tails and use indentation for conditional draft blocks.

    Indentation can close a conditional only after an indented body has been
    seen. Flat, incomplete source keeps an open guide instead of inventing a
    branch destination. Compiler validation remains responsible for semantics.
    """
    source_lines = lines if isinstance(lines, list) else list(lines)
    # 从后向前缓存每个空行之后的第一条非空命令，避免连续空行时反复
    # 扫描剩余文本造成平方级耗时。
    next_commands: list[tuple[str, int]] = [("", 0)] * len(source_lines)
    next_command = ""
    next_indent = 0
    for index in range(len(source_lines) - 1, -1, -1):
        next_commands[index] = (next_command, next_indent)
        candidate = source_lines[index]
        if not candidate.strip():
            continue
        candidate_code, _ = _without_comments(candidate, False)
        candidate_match = _COMMAND.match(candidate_code)
        token = candidate_match.group(1).casefold() if candidate_match else ""
        next_command = _EXTRA_ALIASES.get(token, _ALIASES.get(token, token))
        next_indent = len(candidate.expandtabs(4)) - len(candidate.expandtabs(4).lstrip())
    layout = FlowGuideLayout()
    stack: list[_Frame] = []
    embedded = False
    block_comment = False
    last_meaningful = -1
    for line_index, text in enumerate(source_lines):
        pending_ends: list[int] = []
        pending_indent_map: dict[int, int] = {}
        pending_entries: list[int] = []
        auto_closed: list[int] = []
        stripped = text.strip()
        if stripped in {"#嵌入C开始", ".嵌入C++ 开始"}:
            embedded = True
        in_embed = embedded
        if stripped in {"#嵌入C结束", ".嵌入C++ 结束"}:
            embedded = False
        code, block_comment = _without_comments(text, block_comment)
        match = _COMMAND.match(code) if not in_embed else None
        token = match.group(1).casefold() if match else ""
        command = _EXTRA_ALIASES.get(token, _ALIASES.get(token, token))
        indent = len(text.expandtabs(4)) - len(text.expandtabs(4).lstrip())

        # 子程序或程序集边界不能继承前一段未闭合的流程。
        if command in {"子程序", "程序集", "版本", "项目"}:
            for frame in stack:
                _register_fold_range(layout, frame, len(layout.rows) - 1)
            stack.clear()
        meaningful = bool(code.strip()) and not in_embed
        if not meaningful and not stripped and stack and last_meaningful >= 0:
            # 空行通常表示用户已经离开未闭合代码块。若下一条内容不是
            # 该块的尾部、分支或缩进正文，流程线在空行前收束，避免随
            # 后续任意输入不断延伸。
            next_command, next_indent = next_commands[line_index]
            frame = stack[-1]
            is_continuation = (
                next_command in _TAILS
                or next_command in {"否则", "否则如果"}
                or next_indent > frame.indent
            )
            if next_command and not is_continuation:
                for open_frame in stack:
                    if open_frame.lane not in pending_ends:
                        pending_ends.append(open_frame.lane)
                        pending_indent_map[open_frame.lane] = open_frame.indent
                    _register_fold_range(layout, open_frame, last_meaningful)
                stack.clear()
        if meaningful:
            last_meaningful = len(layout.rows)
            # 第一个缩进正文（也可能是嵌套流程头）是条件分支的入口，
            # 入口线应在本行从左侧轨道横向指向代码。
            if stack and indent > stack[-1].indent and not stack[-1].indented_body:
                pending_entries.append(stack[-1].lane)
            while stack:
                frame = stack[-1]
                if _is_branch(command, frame, indent) or command in _TAILS:
                    break
                # 更深的语句仍属于当前流程正文。表格模式下用户有时
                # 会先输入同级正文再补尾部，因此在没有空行边界前保留
                # 这类内容，避免流程线在合法正文中途断开。
                if indent > frame.indent or (command not in _STARTS and not frame.indented_body):
                    break
                stack.pop()
                if layout.rows:
                    # 没有显式尾部时，轨道要延续到当前恢复外层缩进的
                    # 普通代码行，再在那里向下收束。
                    auto_closed.append(frame.lane)
                    if frame.lane not in layout.rows[-1].ends:
                        layout.rows[-1].ends.append(frame.lane)
                _register_fold_range(layout, frame, len(layout.rows) - 1)
            if stack and indent > stack[-1].indent:
                stack[-1].indented_body = True

        row = FlowGuideRow(depth=len(stack))
        if stack and _is_branch(command, stack[-1], indent):
            row.role, row.lane = "branch", stack[-1].lane
        elif command in _STARTS:
            # 有实际缩进时优先使用缩进层级，使流程线与代码的嵌套视觉
            # 对齐；未缩进或缩进不完整的编辑中仍使用打开块数量兜底。
            row.role, row.lane = "start", _visual_lane(indent, len(stack))
            stack.append(_Frame(command, indent, row.lane, line_index))
        elif stack and command in {"否则", "否则如果"} and stack[-1].command in _CONDITIONALS:
            row.role, row.lane = "branch", stack[-1].lane
        elif stack and _matches_tail(command, stack[-1]):
            frame = stack.pop()
            row.role, row.lane = "tail", frame.lane
            _register_fold_range(layout, frame, line_index)
            # A paired tail closes the current lane and returns execution to
            # the surrounding block.  Retain the lane on this row so the
            # painter can draw the short exit segment and its down arrow.
            row.ends.append(row.lane)
        row.ends.extend(lane for lane in pending_ends if lane not in row.ends)
        row.entries = tuple(dict.fromkeys(pending_entries))
        row.continuations = tuple(dict.fromkeys(auto_closed))
        row.active_lanes = tuple(frame.lane for frame in stack)
        # 尾部行需要包含刚刚关闭的轨道，但不能继续按关闭前的栈深度
        # 多画一条无效竖线。深度由当前有效轨道和本行结束轨道共同决定。
        visible_lanes = set(row.active_lanes) | set(row.ends)
        if row.lane >= 0:
            visible_lanes.add(row.lane)
        row.depth = max(visible_lanes, default=-1) + 1
        indent_map = {frame.lane: frame.indent for frame in stack}
        indent_map.update(pending_indent_map)
        if row.lane >= 0:
            if row.lane in indent_map:
                pass
            elif command in _STARTS:
                indent_map[row.lane] = indent
            elif row.role == "tail" and row.ends:
                # 尾部弹出的 frame 已从 stack 移除，使用本行缩进作为
                # 轨道位置；显式尾部通常与对应头部保持同级缩进。
                indent_map[row.lane] = indent
        row.lane_indents = tuple(sorted(indent_map.items()))
        layout.rows.append(row)
        layout.depth = max(layout.depth, row.depth, len(stack))
    # An editor often contains several trailing empty blocks.  Close open
    # visual lanes at the last real statement so they do not run to the bottom
    # of the viewport.  This is display-only; the source remains incomplete
    # and compiler validation still reports the missing tail.
    if last_meaningful >= 0 and stack:
        for frame in stack:
            if frame.lane not in layout.rows[last_meaningful].ends:
                layout.rows[last_meaningful].ends.append(frame.lane)
            _register_fold_range(layout, frame, last_meaningful)
    # 尾随空行仍保留原始 depth，便于行号和折叠范围稳定，但不再绘制
    # 流程竖线；否则未闭合代码块会把装饰线延伸到编辑框底部。
    if last_meaningful >= 0:
        for row in layout.rows[last_meaningful + 1:]:
            row.active_lanes = ()
    return layout


def _matches_tail(command: str, frame: _Frame) -> bool:
    return command == _STARTS[frame.command]


def _visual_lane(indent: int, stack_depth: int) -> int:
    """根据源码缩进计算流程线轨道，兼容尚未补齐缩进的草稿。"""
    indent_level = indent // 4
    return max(stack_depth, indent_level)


def _is_branch(command: str, frame: _Frame, indent: int) -> bool:
    return (
        command in {"否则", "否则如果"} and frame.command in {"如果", "如果真", "判断"}
        or command == "判断" and frame.command == "判断" and indent == frame.indent
    )


def _without_comments(text: str, in_comment: bool) -> tuple[str, bool]:
    result = []
    quote = ""
    escaped = False
    index = 0
    while index < len(text):
        char = text[index]
        pair = text[index:index + 2]
        if in_comment:
            if pair == "*/":
                in_comment = False
                index += 2
                continue
        elif quote:
            result.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
        elif pair == "//" or char == "'":
            break
        elif pair == "/*":
            in_comment = True
            result.append(" ")
            index += 2
            continue
        else:
            result.append(char)
            if char in {'"', "“"}:
                quote = "”" if char == "“" else char
        index += 1
    return "".join(result), in_comment

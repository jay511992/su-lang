"""为可编辑且可能未完成的 SuLang 源码构建流程线布局。"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from modules.core_syntax import CORE_SYNTAX
from ui.conditional_guides import ConditionalGuide, ConditionalJump, ConditionalStroke, build_conditional_strokes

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

# 源码仍按四个空格解析和格式化；流程装饰与正文只使用两列视觉缩进，
# 让嵌套层级接近主流 IDE 的紧凑显示，避免中文字体下每层间距过宽。
SOURCE_INDENT_COLUMNS = 4
VISUAL_INDENT_COLUMNS = 2


def visual_indent_columns(source_indent: float) -> float:
    """把源码缩进列映射到流程编辑区的视觉缩进列。"""
    return max(0.0, float(source_indent) * VISUAL_INDENT_COLUMNS / SOURCE_INDENT_COLUMNS)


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
    # 编辑边界独立于可见轨道；尾随空行即使不画线，也要保留块内缩进。
    minimum_indent: int = 0
    next_indent: int = 0
    # 当前行是某个流程块正文的入口时，绘制从轨道指向代码的横向箭头。
    entries: tuple[int, ...] = ()
    # 条件块按缩进自动结束时，当前普通代码行承接的主流程轨道。
    continuations: tuple[int, ...] = ()
    # 条件路径独立于循环等旧轨道，避免把父条件入口重复画到子条件头。
    conditional_lanes: tuple[int, ...] = ()
    conditional_strokes: tuple[ConditionalStroke, ...] = ()
    lane_levels: tuple[tuple[int, int], ...] = ()
    # 本行解析出的流程命令名，供视觉缩进层区分“判断”等特殊命令。
    command: str = ""
    # 绘制使用的目标缩进列在布局阶段一次性计算，避免滚动时向前递归扫描。
    visual_indent: float = 0.0


@dataclass(slots=True)
class FlowGuideLayout:
    rows: list[FlowGuideRow] = field(default_factory=list)
    depth: int = 0
    fold_ranges: dict[int, int] = field(default_factory=dict)
    conditionals: dict[int, ConditionalGuide] = field(default_factory=dict)
    conditional_jumps: tuple[ConditionalJump, ...] = ()
    visual_depth: int = 0


@dataclass(slots=True)
class _Frame:
    command: str
    indent: int
    lane: int
    start_row: int
    indented_body: bool = False
    level: int = 0


def _register_fold_range(layout: FlowGuideLayout, frame: _Frame, end_row: int) -> None:
    """记录包含正文或尾部的可折叠流程范围。"""
    if end_row > frame.start_row:
        layout.fold_ranges[frame.start_row] = end_row
    if frame.start_row in layout.conditionals:
        layout.conditionals[frame.start_row].end = max(frame.start_row, end_row)


def build_flow_guides(lines: Iterable[str]) -> FlowGuideLayout:
    """构建流程线布局，配对显式尾部并按缩进处理未完成条件块。

    参数：
        lines: 按源码顺序排列的代码行。
    返回：
        包含每行流程线元数据和折叠范围的布局对象。

    缩进只有在看到缩进正文后才能结束条件块；平铺的未完成源码保留
    打开的流程线，语义校验仍由编译器负责。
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
        next_indent = len(candidate.expandtabs(SOURCE_INDENT_COLUMNS)) - len(
            candidate.expandtabs(SOURCE_INDENT_COLUMNS).lstrip()
        )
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
        closed_conditionals: set[int] = set()
        closed_levels: dict[int, int] = {}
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
        indent = len(text.expandtabs(SOURCE_INDENT_COLUMNS)) - len(
            text.expandtabs(SOURCE_INDENT_COLUMNS).lstrip()
        )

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
                    closed_levels[open_frame.lane] = open_frame.level
                    if open_frame.command in {"如果", "如果真"}:
                        closed_conditionals.add(open_frame.lane)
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

        row = FlowGuideRow(depth=len(stack), command=command)
        if stack and _is_branch(command, stack[-1], indent):
            row.role, row.lane = "branch", stack[-1].lane
            if stack[-1].start_row in layout.conditionals:
                layout.conditionals[stack[-1].start_row].branches.append((line_index, command))
            # 新分支重新等待首条正文，以便每个分支都有独立入口箭头。
            stack[-1].indented_body = False
        elif command in _STARTS:
            # 有实际缩进时优先使用缩进层级，使流程线与代码的嵌套视觉
            # 对齐；未缩进或缩进不完整的编辑中仍使用打开块数量兜底。
            row.role, row.lane = "start", _visual_lane(indent, len(stack))
            level = len(stack)
            stack.append(_Frame(command, indent, row.lane, line_index, level=level))
            if command in {"如果", "如果真"}:
                layout.conditionals[line_index] = ConditionalGuide(line_index, level, line_index)
            layout.visual_depth = max(layout.visual_depth, len(stack))
        elif stack and command in {"否则", "否则如果"} and stack[-1].command in _CONDITIONALS:
            row.role, row.lane = "branch", stack[-1].lane
        elif stack and _matches_tail(command, stack[-1]):
            frame = stack.pop()
            row.role, row.lane = "tail", frame.lane
            # 编辑中的尾部缩进可能尚未对齐，轨道仍沿用对应头部的位置。
            pending_indent_map[frame.lane] = frame.indent
            closed_levels[frame.lane] = frame.level
            if frame.command in {"如果", "如果真"}:
                closed_conditionals.add(frame.lane)
            _register_fold_range(layout, frame, line_index)
            # 已配对的尾部关闭当前轨道并回到外层代码块；本行仍保留该轨道，
            # 供绘制器画出短出口线段和向下箭头。
            row.ends.append(row.lane)
        row.ends.extend(lane for lane in pending_ends if lane not in row.ends)
        row.entries = tuple(dict.fromkeys(pending_entries))
        row.continuations = tuple(dict.fromkeys(auto_closed))
        row.active_lanes = tuple(frame.lane for frame in stack)
        row.conditional_lanes = tuple(sorted(closed_conditionals | {
            frame.lane for frame in stack if frame.command in {"如果", "如果真"}
        }))
        row.lane_levels = tuple(sorted({**closed_levels, **{frame.lane: frame.level for frame in stack}}.items()))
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
        row.lane_indents = tuple(sorted(indent_map.items()))
        row.next_indent = indent
        if row.role in {"start", "branch", "tail"}:
            row.minimum_indent = indent_map.get(row.lane, indent)
            row.next_indent = row.minimum_indent + (
                0 if row.role == "tail" else SOURCE_INDENT_COLUMNS
            )
        elif stack and not in_embed:
            row.minimum_indent = stack[-1].indent + SOURCE_INDENT_COLUMNS
            row.next_indent = max(indent, row.minimum_indent)
        layout.rows.append(row)
        layout.depth = max(layout.depth, row.depth, len(stack))
    # 编辑器通常包含多个尾随空块。在最后一条真实语句处关闭可见轨道，避免
    # 流程线一直延伸到视口底部。这只影响显示；源码仍保持未完成状态，编译校验
    # 也会继续报告缺失尾部。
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
    _apply_visual_indents(layout.rows, source_lines)
    strokes, layout.conditional_jumps = build_conditional_strokes(layout.conditionals, len(layout.rows))
    for row, row_strokes in zip(layout.rows, strokes):
        row.conditional_strokes = tuple(row_strokes)
    return layout


def _apply_visual_indents(rows: list[FlowGuideRow], source_lines: list[str]) -> None:
    """线性计算每行视觉缩进，取代绘制阶段对前序行的重复回溯。"""
    latest_start: dict[int, float] = {}
    latest_body: dict[int, float] = {}
    for row, text in zip(rows, source_lines):
        lane_indents = dict(row.lane_indents)
        if row.role == "body":
            if row.active_lanes and row.active_lanes[-1] in latest_start:
                row.visual_indent = latest_start[row.active_lanes[-1]] + visual_indent_columns(
                    SOURCE_INDENT_COLUMNS
                )
            else:
                row.visual_indent = visual_indent_columns(row.minimum_indent)
        elif row.role == "start" and row.active_lanes:
            # active_lanes 已包含当前头部；有父层时取前一条轨道。
            parent_lane = row.active_lanes[-2] if len(row.active_lanes) > 1 else row.active_lanes[-1]
            row.visual_indent = latest_body.get(
                parent_lane,
                visual_indent_columns(lane_indents.get(row.lane, row.minimum_indent)),
            )
        elif row.role in {"branch", "tail"} and row.lane in latest_start:
            row.visual_indent = latest_start[row.lane]
        else:
            row.visual_indent = visual_indent_columns(lane_indents.get(row.lane, row.minimum_indent))

        actual_indent = len(text) - len(text.lstrip())
        actual_columns = len(text[:actual_indent].expandtabs(SOURCE_INDENT_COLUMNS))
        if row.role == "start":
            latest_start[row.lane] = row.visual_indent
        elif row.role == "body":
            # 编辑器只把正文左移，不会自动右移；记录上一正文实际可见列。
            visible_indent = min(float(actual_columns), row.visual_indent) if row.lane_indents else float(actual_columns)
            for lane in row.active_lanes:
                latest_body[lane] = visible_indent


def _matches_tail(command: str, frame: _Frame) -> bool:
    return command == _STARTS[frame.command]


def _visual_lane(indent: int, stack_depth: int) -> int:
    """根据源码缩进计算流程线轨道，兼容尚未补齐缩进的草稿。"""
    indent_level = indent // SOURCE_INDENT_COLUMNS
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

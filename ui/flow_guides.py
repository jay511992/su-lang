"""为可编辑且可能未完成的 SuLang 源码构建流程线布局。"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from modules.flow_commands import (
    FLOW_COMMAND_REGISTRY,
    FlowPaintType,
    canonical_flow_command,
    flow_command_key,
    flow_command_spec,
    flow_paint_type,
    flow_pair_tail,
    flow_pair_tails,
    is_flow_branch,
    is_flow_start,
)
from ui.conditional_guides import ConditionalGuide, ConditionalJump, ConditionalStroke, build_conditional_strokes

FLOW_PAIR_TAILS = {
    spec.canonical_name: flow_pair_tail(spec.key)
    for spec in FLOW_COMMAND_REGISTRY.all()
    if spec.starts_block and spec.pair_key
}
_STARTS = FLOW_PAIR_TAILS
_TAILS = set(_STARTS.values())
_CONDITIONALS = {
    spec.canonical_name for spec in FLOW_COMMAND_REGISTRY.all()
    if spec.is_conditional and spec.starts_block
}
_STRUCTURAL_COMMANDS = set(_STARTS) | _TAILS | {
    spec.canonical_name for spec in FLOW_COMMAND_REGISTRY.all() if spec.is_branch
} | {"子程序", "程序集", "版本", "项目"}
_COMMAND = re.compile(r"^\s*\.?\s*([\w\u4e00-\u9fff]+)(?=\s|[（(]|$)")
_REGISTRY_REVISION = -1


def _refresh_registry_views() -> None:
    """同步旧兼容常量，保证自定义命令名立即作用于布局。"""
    global _REGISTRY_REVISION, _STARTS, _TAILS, _CONDITIONALS, _STRUCTURAL_COMMANDS
    if _REGISTRY_REVISION == FLOW_COMMAND_REGISTRY.revision:
        return
    FLOW_PAIR_TAILS.clear()
    FLOW_PAIR_TAILS.update(
        {
            spec.canonical_name: flow_pair_tail(spec.key)
            for spec in FLOW_COMMAND_REGISTRY.all()
            if spec.starts_block and spec.pair_key
        }
    )
    _STARTS = FLOW_PAIR_TAILS
    _TAILS = set(FLOW_PAIR_TAILS.values())
    _CONDITIONALS = {
        spec.canonical_name for spec in FLOW_COMMAND_REGISTRY.all()
        if spec.is_conditional and spec.starts_block
    }
    _STRUCTURAL_COMMANDS = set(FLOW_PAIR_TAILS) | _TAILS | {
        spec.canonical_name for spec in FLOW_COMMAND_REGISTRY.all() if spec.is_branch
    } | {"子程序", "程序集", "版本", "项目"}
    _REGISTRY_REVISION = FLOW_COMMAND_REGISTRY.revision


def _command_token(code: str) -> str:
    """读取流程命令名。"""
    match = _COMMAND.match(code)
    return match.group(1).casefold() if match else ""


def _canonical_command(token: str) -> str:
    """将输入 token 映射为当前注册表的显示名称。"""
    return canonical_flow_command(token) or token


def _is_start(command: str) -> bool:
    return is_flow_start(command)


def _is_tail(command: str) -> bool:
    spec = flow_command_spec(command)
    return bool(spec and spec.closes_block)


def _is_conditional(command: str) -> bool:
    spec = flow_command_spec(command)
    return bool(spec and spec.is_conditional and spec.starts_block)


def _is_branch_command(command: str) -> bool:
    return is_flow_branch(command)

# 源码仍按四个空格解析和格式化；流程装饰与正文只使用两列视觉缩进，
# 让嵌套层级接近主流 IDE 的紧凑显示，避免中文字体下每层间距过宽。
SOURCE_INDENT_COLUMNS = 4
VISUAL_INDENT_COLUMNS = 2


def visual_indent_columns(source_indent: float) -> float:
    """把源码缩进列映射到流程编辑区的视觉缩进列。"""
    return max(0.0, float(source_indent) * VISUAL_INDENT_COLUMNS / SOURCE_INDENT_COLUMNS)


@dataclass(slots=True)
class FlowGuideRow:
    # 无分支“如果真”使用同一条主纵线向下收口，不复用普通条件的偏移出口。
    true_flow_lanes: tuple[int, ...] = ()
    true_flow_ends: tuple[int, ...] = ()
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
    # 稳定语义 key 和绘制类型与显示名称分离，便于后续自定义命令文本。
    command_key: str = ""
    paint_type: FlowPaintType = FlowPaintType.NONE
    # 绘制使用的目标缩进列在布局阶段一次性计算，避免滚动时向前递归扫描。
    visual_indent: float = 0.0
    # 流程正文和命令所属的语义层级。绘制时每层固定移动一个完整流程槽，
    # 使下一层竖线严格落在上一层文字起点，不受字体空格宽度影响。
    visual_level: int = 0
    # 每条活动或结束轨道的语义层级。行内可能同时绘制多层轨道，不能
    # 只依赖当前行的 lane_levels，否则旧父轨道在内层行会丢失层级。
    lane_visual_levels: tuple[tuple[int, int], ...] = ()
    # 进入当前行前已经经过“否则”且尚未到达“如果结束”的条件轨道。
    # 绘制器直接读取该缓存，滚动到假分支中部时无需回扫视口上方源码。
    closing_lanes_before: tuple[int, ...] = ()
    # 只有无条件“否则”才终止假条件主轨道；否则如果/判断仍需连接后续分支。
    final_branch_lanes_before: tuple[int, ...] = ()
    # 编辑器热路径直接读取本行是否属于嵌入 C/C++ 段，避免每次按键
    # 都从文档首行扫描到当前行。
    in_embedded_code: bool = False
    # 增量刷新用的轻量源码特征；只有这些特征不变时，普通字符编辑才
    # 能安全复用已有流程结构。
    is_meaningful: bool = False
    is_blank: bool = False
    source_indent: int = 0
    is_embedded_boundary: bool = False
    has_block_comment_marker: bool = False
    in_block_comment: bool = False


@dataclass(slots=True)
class FlowGuideLayout:
    rows: list[FlowGuideRow] = field(default_factory=list)
    depth: int = 0
    fold_ranges: dict[int, int] = field(default_factory=dict)
    conditionals: dict[int, ConditionalGuide] = field(default_factory=dict)
    conditional_jumps: tuple[ConditionalJump, ...] = ()
    visual_depth: int = 0
    # (分支头, 插入前一行)，仅为空分支或嵌套流程结束后补输入行。
    body_blank_insertions: tuple[tuple[int, int], ...] = ()
    required_body_blank_rows: frozenset[int] = frozenset()


@dataclass(slots=True)
class _Frame:
    command: str
    indent: int
    lane: int
    start_row: int
    indented_body: bool = False
    level: int = 0
    # 语义缩进可能为了表格平铺显示归零，尾部轨道仍需回到源码头部列。
    source_indent: int = 0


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
    _refresh_registry_views()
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
        token = _command_token(candidate_code)
        next_command = _canonical_command(token)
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
        is_embedded_boundary = stripped in {
            "#嵌入C开始", ".嵌入C++ 开始", "#嵌入C结束", ".嵌入C++ 结束",
        }
        if stripped in {"#嵌入C开始", ".嵌入C++ 开始"}:
            embedded = True
        in_embed = embedded
        if stripped in {"#嵌入C结束", ".嵌入C++ 结束"}:
            embedded = False
        in_block_comment = block_comment
        code, block_comment = _without_comments(text, block_comment)
        token = _command_token(code) if not in_embed else ""
        command = _canonical_command(token)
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
                _is_tail(next_command)
                or _is_branch_command(next_command)
                or any(_is_branch(next_command, item, next_indent) for item in stack)
                or next_indent > frame.indent
            )
            if next_command and not is_continuation:
                for open_frame in stack:
                    closed_levels[open_frame.lane] = open_frame.level
                    if _is_conditional(open_frame.command):
                        closed_conditionals.add(open_frame.lane)
                    if open_frame.lane not in pending_ends:
                        pending_ends.append(open_frame.lane)
                        pending_indent_map[open_frame.lane] = open_frame.indent
                    _register_fold_range(layout, open_frame, last_meaningful)
                stack.clear()
        if meaningful:
            last_meaningful = len(layout.rows)
            # 判断尾可以省略，内层如果也可能在外层循环尾前隐式结束。
            # 先处理这类缩进退栈，再把外层分支或尾部交回所属流程。
            while stack and _is_conditional(stack[-1].command):
                frame = stack[-1]
                if flow_command_key(frame.command) != "switch" and not (
                    _is_tail(command) and not _matches_tail(command, frame)
                ):
                    break
                if indent > frame.source_indent or (
                    indent == frame.source_indent
                    and (_is_branch(command, frame, indent) or _matches_tail(command, frame))
                ):
                    break
                stack.pop()
                auto_closed.append(frame.lane)
                if layout.rows and frame.lane not in layout.rows[-1].ends:
                    layout.rows[-1].ends.append(frame.lane)
                _register_fold_range(layout, frame, len(layout.rows) - 1)
            # 第一个缩进正文（也可能是嵌套流程头）是条件分支的入口，
            # 入口线应在本行从左侧轨道横向指向代码。
            if stack and not stack[-1].indented_body:
                # 表格正文经常去掉源码前导空格，固定三分支的首条正文
                # 仍必须视为当前条件的入口，不能依赖四空格缩进才能绘线。
                # 普通源码则继续优先使用实际缩进判断入口。
                first_frame = stack[-1]
                is_indented_body = indent > first_frame.indent
                is_flat_conditional_body = (
                    _is_conditional(first_frame.command)
                    and not _is_start(command)
                    and not _is_tail(command)
                    and not _is_branch_command(command)
                )
                if is_indented_body or is_flat_conditional_body:
                    pending_entries.append(first_frame.lane)
            while stack:
                frame = stack[-1]
                if _is_branch(command, frame, indent) or _is_tail(command):
                    break
                # 更深的语句仍属于当前流程正文。表格模式下用户有时
                # 会先输入同级正文再补尾部，因此在没有空行边界前保留
                # 这类内容，避免流程线在合法正文中途断开。
                if (
                    indent > frame.indent
                    or (not _is_start(command) and not frame.indented_body)
                    or frame.lane in pending_entries
                ):
                    break
                stack.pop()
                if layout.rows:
                    # 没有显式尾部时，轨道要延续到当前恢复外层缩进的
                    # 普通代码行，再在那里向下收束。
                    auto_closed.append(frame.lane)
                    if frame.lane not in layout.rows[-1].ends:
                        layout.rows[-1].ends.append(frame.lane)
                _register_fold_range(layout, frame, len(layout.rows) - 1)
            if stack and (
                indent > stack[-1].indent
                or stack[-1].lane in pending_entries
            ):
                stack[-1].indented_body = True

        row = FlowGuideRow(
            depth=len(stack),
            command=command,
            command_key=flow_command_key(command),
            paint_type=flow_paint_type(command),
            in_embedded_code=in_embed,
            is_meaningful=meaningful,
            is_blank=not stripped,
            source_indent=indent,
            is_embedded_boundary=is_embedded_boundary,
            has_block_comment_marker="/*" in text or "*/" in text,
            in_block_comment=in_block_comment,
        )
        if stack and _is_branch(command, stack[-1], indent):
            row.role, row.lane = "branch", stack[-1].lane
            if stack[-1].start_row in layout.conditionals:
                layout.conditionals[stack[-1].start_row].branches.append((line_index, command))
            # 新分支重新等待首条正文，以便每个分支都有独立入口箭头。
            stack[-1].indented_body = False
        elif _is_start(command):
            # 有实际缩进时优先使用缩进层级，使流程线与代码的嵌套视觉
            # 对齐；未缩进或缩进不完整的编辑中仍使用打开块数量兜底。
            row.role, row.lane = "start", max(
                _visual_lane(indent, len(stack)),
                stack[-1].lane + 1 if stack else 0,
            )
            level = len(stack)
            # 源码缩进用于配对同层分支；顶层视觉归零由 lane/level 负责，
            # 不能同时抹掉语义缩进，否则整体缩进的判断会被拆成嵌套块。
            frame_indent = indent
            stack.append(
                _Frame(
                    command,
                    frame_indent,
                    row.lane,
                    line_index,
                    level=level,
                    source_indent=indent,
                )
            )
            if _is_conditional(command):
                layout.conditionals[line_index] = ConditionalGuide(line_index, level, line_index)
            layout.visual_depth = max(layout.visual_depth, len(stack))
        elif stack and _matches_tail(command, stack[-1]):
            frame = stack.pop()
            row.role, row.lane = "tail", frame.lane
            # 编辑中的尾部缩进可能尚未对齐，轨道仍沿用对应头部的位置。
            pending_indent_map[frame.lane] = frame.source_indent
            closed_levels[frame.lane] = frame.level
            if _is_conditional(frame.command):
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
            frame.lane for frame in stack if _is_conditional(frame.command)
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
            elif _is_start(command):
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
    _cache_true_flow_routes(layout)
    _apply_visual_indents(layout.rows)
    strokes, layout.conditional_jumps = build_conditional_strokes(layout.conditionals, len(layout.rows))
    for row, row_strokes in zip(layout.rows, strokes):
        row.conditional_strokes = tuple(row_strokes)
    _cache_body_blank_lines(layout)
    return layout


def _cache_true_flow_routes(layout: FlowGuideLayout) -> None:
    """缓存无分支如果真的独立轨道，兼容显式尾部及按缩进收束。"""
    for head, guide in layout.conditionals.items():
        if layout.rows[head].command_key != "if_true" or guide.branches or guide.end <= head:
            continue
        lane = layout.rows[head].lane
        for row in layout.rows[head:guide.end + 1]:
            row.true_flow_lanes += (lane,)
        layout.rows[guide.end].true_flow_ends += (lane,)
        # 空行隐式收束时旧布局还在块外空行标记 ends；出口已归块内末行。
        if guide.end + 1 < len(layout.rows):
            following = layout.rows[guide.end + 1]
            if following.is_blank and lane in following.ends:
                following.ends.remove(lane)


def _cache_body_blank_lines(layout: FlowGuideLayout) -> None:
    """仅为空分支或嵌套流程结束后的正文缓存必要输入行。"""
    rows = layout.rows
    heads: dict[int, int] = {}
    insertions: list[tuple[int, int]] = []
    required: set[int] = set()

    def finish(head: int, end: int) -> None:
        indent = rows[head].next_indent
        last = end - 1
        # 草稿末尾可能有多层输入行，较浅缩进的空行属于外层。
        while last > head and end == len(rows) and rows[last].is_blank and rows[last].source_indent < indent:
            last -= 1

        def is_body_blank(number: int) -> bool:
            return (
                number > head and rows[number].role == "body" and rows[number].is_blank
                and not rows[number].in_embedded_code and not rows[number].in_block_comment
                and (
                    rows[number].source_indent == indent
                    or (end != len(rows) and rows[number].minimum_indent == indent)
                )
            )

        def needs_input_after(number: int) -> bool:
            # 普通正文已可继续回车输入，无需自动补尾部空行；空分支与
            # 已配对的嵌套流程尾才需要保留属于当前层级的输入位置。
            previous = rows[number]
            return number == head or (
                number > head and previous.role == "tail" and previous.lane >= 0
                and previous.paint_type in {FlowPaintType.LOOP_TAIL, FlowPaintType.CONDITIONAL_TAIL}
            )

        if is_body_blank(last):
            if needs_input_after(last - 1):
                required.add(last)
        elif needs_input_after(last):
            insertions.append((head, last))

    for number, row in enumerate(rows):
        levels = dict(row.lane_levels)
        for lane, head in tuple(heads.items()):
            if lane not in levels or (row.lane == lane and row.role in {"start", "branch", "tail"}):
                finish(head, number)
                del heads[lane]
        if (
            row.role in {"start", "branch"} and row.lane >= 0
            and row.paint_type in {FlowPaintType.START, FlowPaintType.BRANCH}
        ):
            heads[row.lane] = number
    for head in heads.values():
        finish(head, len(rows))
    layout.body_blank_insertions = tuple(insertions)
    layout.required_body_blank_rows = frozenset(required)


def refresh_flow_guide_rows(
    lines: list[str],
    layout: FlowGuideLayout,
    first_row: int,
    last_row: int,
) -> bool:
    """仅刷新不影响流程结构的普通正文行，成功时避免重建全文布局。"""
    _refresh_registry_views()
    if len(lines) != len(layout.rows) or first_row < 0 or last_row < first_row:
        return False
    last_row = min(last_row, len(lines) - 1)
    for row_number in range(first_row, last_row + 1):
        previous = layout.rows[row_number]
        text = lines[row_number]
        code, _ = _without_comments(text, previous.in_block_comment)
        token = _command_token(code) if not previous.in_embedded_code else ""
        command = _canonical_command(token)
        # 流程命令、嵌入边界和空白状态会改变相邻行布局，必须退回全文解析。
        current_structural = command if command in _STRUCTURAL_COMMANDS else ""
        previous_structural = (
            previous.command if previous.command in _STRUCTURAL_COMMANDS else ""
        )
        if current_structural != previous_structural:
            return False
        is_embedded_boundary = text.strip() in {
            "#嵌入C开始", ".嵌入C++ 开始", "#嵌入C结束", ".嵌入C++ 结束",
        }
        if is_embedded_boundary or previous.is_embedded_boundary:
            return False
        if "/*" in text or "*/" in text or previous.has_block_comment_marker:
            return False
        indent = len(text.expandtabs(SOURCE_INDENT_COLUMNS)) - len(
            text.expandtabs(SOURCE_INDENT_COLUMNS).lstrip()
        )
        meaningful = bool(code.strip()) and not previous.in_embedded_code
        if meaningful != previous.is_meaningful or (not text.strip()) != previous.is_blank:
            return False
        if previous.role in {"start", "branch", "tail"} and indent != previous.source_indent:
            return False
        if previous.is_blank and indent != previous.source_indent:
            return False
        expected_minimum = previous.minimum_indent
        # 普通正文允许增加额外缩进，但减少到结构边界以下会触发流程收束。
        if previous.role == "body" and previous.depth and indent < expected_minimum:
            return False
        # 嵌入式表格正文把逻辑缩进存放在块格式中，投影到流程布局时
        # 顶层正文也可能带有非零 source_indent。只要缩进没有变化，
        # 普通字符编辑不会改变流程结构，可以继续走行级增量路径；
        # 真正改变缩进时仍回退到完整布局重建。
        if previous.role == "body" and not previous.depth and indent != previous.source_indent:
            return False
        previous.command = command
        previous.command_key = flow_command_key(command)
        previous.paint_type = flow_paint_type(command)
        previous.is_meaningful = meaningful
        previous.source_indent = indent
        if previous.role == "body":
            previous.next_indent = max(indent, expected_minimum)
    return True


def flow_lane_visual_level(row: FlowGuideRow, lane: int) -> int:
    """返回轨道对应的语义层级，兼容缩进尚未整理的编辑中源码。"""
    return max(0, dict(row.lane_visual_levels).get(lane, int(lane)))


def _apply_visual_indents(rows: list[FlowGuideRow]) -> None:
    """按流程语义层级缓存文字位置，正文与所属流程头保持同列。"""
    known_levels: dict[int, int] = {}
    closing_lanes: set[int] = set()
    final_branch_lanes: set[int] = set()
    for row in rows:
        visible_lanes = set(row.active_lanes) | set(row.ends)
        # 轨道编号允许复用，显式尾部、隐式收束和子程序边界都必须清理状态。
        closing_lanes.intersection_update(visible_lanes)
        final_branch_lanes.intersection_update(visible_lanes)
        if row.role == "start":
            closing_lanes.discard(row.lane)
            final_branch_lanes.discard(row.lane)
        row.closing_lanes_before = tuple(sorted(closing_lanes))
        row.final_branch_lanes_before = tuple(sorted(final_branch_lanes))
        known_levels.update(row.lane_levels)
        row.lane_visual_levels = tuple(
            sorted(
                (lane, max(0, known_levels.get(lane, int(lane))))
                for lane in set(row.active_lanes) | set(row.ends) | ({row.lane} if row.lane >= 0 else set())
            )
        )
        if row.role in {"start", "branch", "tail"} and row.lane >= 0:
            lane = row.lane
        elif row.active_lanes:
            lane = row.active_lanes[-1]
        elif row.ends:
            lane = row.ends[-1]
        else:
            lane = -1
        row.visual_level = flow_lane_visual_level(row, lane) if lane >= 0 else 0
        row.visual_indent = row.visual_level * VISUAL_INDENT_COLUMNS
        if row.role == "branch" and row.lane >= 0:
            # 判断条件分支只给现有主轨道增加横向入口，不能提前激活
            # 偏移出口轨道；该轨道在默认分支处才开始，避免正文出现双线。
            # 这里只影响当前分支，外层已经激活的出口轨道仍须保留。
            if row.command_key != "switch":
                closing_lanes.add(row.lane)
            if row.command_key in {"else", "judge_default"}:
                final_branch_lanes.add(row.lane)
        closing_lanes.difference_update(row.ends)
        final_branch_lanes.difference_update(row.ends)


def _matches_tail(command: str, frame: _Frame) -> bool:
    return command in flow_pair_tails(frame.command)


def _visual_lane(indent: int, stack_depth: int) -> int:
    """根据源码缩进计算流程线轨道，兼容尚未补齐缩进的草稿。"""
    # 顶层命令即使携带了表格编辑器产生的前导空格，也不能被误判为
    # 内层流程；没有父流程时始终使用第 0 轨道，避免首条流程线右移。
    if stack_depth == 0:
        return 0
    indent_level = indent // SOURCE_INDENT_COLUMNS
    return max(stack_depth, indent_level)


def _is_branch(command: str, frame: _Frame, indent: int) -> bool:
    return (
        flow_command_key(command) in {"else", "else_if"}
        and flow_command_key(frame.command) in {"if_start", "if_true"}
        or (
            flow_command_key(command) in {"switch", "judge_default"}
            and flow_command_key(frame.command) in {"switch", "judge_start"}
            and indent == frame.source_indent
        )
    )


def _without_comments(text: str, in_comment: bool) -> tuple[str, bool]:
    # 常见代码行无需逐字符复制；字符串内的标记仍交给完整扫描器。
    if not in_comment and "//" not in text and "/*" not in text and "'" not in text:
        return text, False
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

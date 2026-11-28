"""流程线绘制编排。

把代码编辑器 ``_paint_flow_guides`` 中的逐行遍历、轨道定位和连接器调度
独立出来，编辑器只保留一次委托。几何计算与画笔绘制仍由
``ui.editor_geometry`` 与 ``ui.editor_painting`` 提供。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QTextBlock, QTextCursor

from model.flow_commands import FlowPaintType
from ui.editor_geometry import (
    FLOW_ARROW_ALTITUDE,
    FLOW_ARROW_LENGTH,
    FLOW_CONNECTOR_LENGTH,
    FLOW_LANE_OFFSET,
    FLOW_TEXT_GAP,
    collapsed_flow_arrow_geometry,
    connector_geometry,
    flow_lane_x_for_level,
)
from ui.editor_painting import paint_flow_arrows, paint_flow_connector
from ui.flow_guides import FlowGuideRow, flow_lane_visual_level

if TYPE_CHECKING:
    from ui.code_editor import CodeEditor


class FlowGuideRenderer:
    """按编辑器当前可见块绘制流程轨道、连接器和折叠箭头。"""

    def __init__(self, editor: CodeEditor) -> None:
        self._editor = editor

    def paint(self, painter: QPainter, rect: QRect, area_width: int | None = None) -> None:
        """在正文缩进空白中绘制块边界和分支短连接。

        坐标、嵌套轨道分工及回归约定见 docs/流程线绘制维护.md。
        """
        if not self._editor._show_flow_guides or not self._editor._flow_layout.depth:
            return
        painter.save()
        # 一帧内顺序建立块坐标，避免 Qt 为每个流程段从文档开头重复累加。
        # 使用浮点高度，不能逐行取整，否则 1.5 倍行距会累积偏差。
        geometry_cache: dict[int, QRectF] = {}
        geometry_block = self._editor._first_painted_block(rect.top())
        geometry_top = self._editor.blockBoundingGeometry(geometry_block).translated(self._editor.contentOffset()).top()

        def geometry(target: QTextBlock) -> QRectF:
            nonlocal geometry_block, geometry_top
            number = target.blockNumber()
            while geometry_block.isValid() and geometry_block.blockNumber() <= number:
                bounds = self._editor.blockBoundingRect(geometry_block)
                geometry_cache[geometry_block.blockNumber()] = QRectF(
                    self._editor.contentOffset().x(), geometry_top, bounds.width(), bounds.height(),
                )
                geometry_top += bounds.height()
                geometry_block = geometry_block.next()
            cached = geometry_cache.get(number)
            return cached if cached is not None else self._editor.blockBoundingGeometry(target).translated(self._editor.contentOffset())

        def line_middle(target: QTextBlock, *, last: bool = False) -> int:
            top = geometry(target).top()
            layout = target.layout()
            if layout is not None and layout.lineCount():
                line = layout.lineAt(layout.lineCount() - 1 if last else 0)
                return round(top + line.y() + line.height() / 2)
            return round(top + self._editor.fontMetrics().height() / 2)

        block = self._editor._first_painted_block(rect.top())
        top = round(geometry(block).top())
        pen = painter.pen()
        dark = self._editor.viewport().palette().base().color().lightness() < 128
        configured = QColor(self._editor._flow_line_color)
        pen.setColor(configured if configured.isValid() else QColor("#ffb000" if dark else "#c77a00"))
        # 流程栏使用固定宽度的细线，保持截图中的括号式连接路径。
        pen.setWidth(self._editor._flow_line_width)
        pen.setStyle({
            "dash": Qt.PenStyle.DashLine,
            "dot": Qt.PenStyle.DotLine,
            "dash_dot": Qt.PenStyle.DashDotLine,
        }.get(self._editor._flow_line_style, Qt.PenStyle.SolidLine))
        # 使用方形端帽，保证短横线和箭头端点不向相邻行扩散像素。
        pen.setCapStyle(Qt.PenCapStyle.SquareCap)
        painter.setPen(pen)
        # 取当前文档行首的实际屏幕位置，兼容编辑器内边距和水平滚动。
        first_cursor = QTextCursor(self._editor.document().firstBlock())
        text_origin = self._editor.cursorRect(first_cursor).left()
        font_height = self._editor.fontMetrics().height()
        if self._editor._external_line_number_area:
            # 嵌入式表格正文的共享行号栏已经通过正文视觉偏移让出一
            # 个流程槽位，这里只补一次同等偏移；此前重复补偿会使顶层
            # 流程竖线整体右移一个缩进。
            text_origin += FLOW_LANE_OFFSET

        def lane_x(lane: int, row: FlowGuideRow) -> int:
            """使当前轨道严格对齐上一层流程命令的文字起点。"""
            return flow_lane_x_for_level(
                text_origin,
                flow_lane_visual_level(row, lane),
            )

        def draw_connector(
            x: int,
            y: int,
            *,
            arrow: bool,
            stem_to: int | None = None,
            down_arrow_to: int | None = None,
            draw_shaft: bool = True,
            draw_stem: bool = True,
            stem_x: int | None = None,
            stem_start: int | None = None,
        ) -> None:
            """绘制流程轨道到代码方向的连接、箭头及可选下行线。"""
            geometry = connector_geometry(
                x,
                y,
                arrow=arrow,
                show_arrows=self._editor._flow_show_arrows,
                stem_to=stem_to,
                down_arrow_to=down_arrow_to,
                stem_x=stem_x,
            )
            # 线段始终服从用户配置的实线、虚线或点线；只有实心箭头由
            # 共用绘制函数单独填充，不能在结束节点临时把纵线改为实线。
            if draw_stem and geometry.stem is not None:
                stem_x, geometry_start, _stem_x, stem_end = geometry.stem
                draw_vertical_segment(
                    stem_x, geometry_start if stem_start is None else stem_start, stem_end,
                )
            paint_flow_connector(
                painter,
                geometry,
                pen.color(),
                draw_shaft=draw_shaft,
                draw_stem=False,
            )

        def draw_vertical_segment(x: int, start: int, end: int) -> None:
            """正文及连接器纵线共用视口 Y 相位，偏移换算为画笔宽度单位。"""
            if end < start:
                start, end = end, start
            if pen.style() == Qt.PenStyle.SolidLine:
                painter.drawLine(x, start, x, end)
                return
            painter.save()
            # 用视口 Y 对齐逐行线段的相位，避免每段都从虚线首部开始。
            # Qt 偏移单位为画笔宽度，不能直接把像素 Y 用作粗线的偏移。
            pen_segment = painter.pen()
            pen_segment.setDashOffset(start / max(1.0, pen_segment.widthF()))
            painter.setPen(pen_segment)
            painter.drawLine(x, start, x, end)
            painter.restore()

        # 隐藏结束节点会向上一行投影；局部重绘也要读取裁剪下沿之后
        # 半行范围内的结构节点，否则滚动/选区刷新时出口箭头会消失。
        # 条件尾投影到可见正文时仍需知道对应头部，结束连接的横线应
        # 锚定在“如果”头部，而不是随着隐藏尾部落到最后一行。
        flow_tail_heads = self._editor._flow_tail_heads
        while block.isValid() and top <= rect.bottom() + font_height:
            # 流程线绘制步骤 1：定位当前可见源码块，并计算该行的屏幕
            # 顶部、底部和垂直中心；所有后续线段都使用同一个 middle，
            # 确保横线与当前行文字基线稳定对齐。
            # 隐藏块的布局高度为零，不能人为加一，否则折叠后的后续
            # 流程线会逐行向下漂移。
            bounds = geometry(block)
            top = round(bounds.top())
            height = max(0, round(bounds.height()))
            bottom = top + height
            number = block.blockNumber()
            if (
                height
                and bottom >= rect.top()
                and number < len(self._editor._flow_layout.rows)
                and block.text().strip()
                and (
                    number in self._editor._structural_hidden_flow_rows
                    or self._editor._flow_only_text_fallback(block.text(), number)
                )
                and self._editor._is_hidden_embedded_flow_row(number)
            ):
                # 隐藏结构行与流程装饰在同一次可见块遍历中处理。
                painter.fillRect(
                    QRect(0, top, self._editor.viewport().width(), height),
                    self._editor._flow_text_background(block, self._editor.viewport().palette()),
                )
            structural_projection = (
                number in self._editor._structural_hidden_flow_rows
                and number not in self._editor._fold_hidden_flow_rows
            )
            # 上一行的端帽或出口箭头可能跨过行底，局部重绘同样要让
            # QPainter 裁剪这部分，不能按块边界提前丢掉整条线。
            if ((structural_projection or bottom + FLOW_ARROW_LENGTH >= rect.top())
                    and number <= self._editor._last_flow_row
                    and (block.isVisible() or structural_projection)
                    and number < len(self._editor._flow_layout.rows)):
                row = self._editor._flow_layout.rows[number]
                is_hidden_branch = structural_projection and row.role == "branch"
                is_hidden_tail = structural_projection and row.role == "tail"
                # “否则”入口投影到下一条可见假分支正文；“如果结束”
                # 则收束在前一条可见分支正文底部，不能借用后续代码行。
                paint_height = font_height if is_hidden_branch else height
                paint_bottom = top + paint_height
                middle = (
                    max(0, top - font_height // 2)
                    if is_hidden_tail
                    else line_middle(block)
                )
                conditional_head_middle: int | None = None
                conditional_exit_middle: int | None = None
                hidden_tail_bottom: int | None = None
                if is_hidden_branch or is_hidden_tail:
                    target = block.previous() if is_hidden_tail else block.next()
                    while target.isValid() and not target.isVisible():
                        target = target.previous() if is_hidden_tail else target.next()
                    if target.isValid():
                        middle = line_middle(target, last=is_hidden_tail)
                        if is_hidden_branch:
                            paint_bottom = round(
                                geometry(target).bottom()
                            )
                            paint_height = paint_bottom - top
                        elif is_hidden_tail:
                            # 隐藏的“如果结束”没有独立高度，结束箭头仍须
                            # 延伸到上一条可见正文的下边界；使用隐藏节点
                            # 的 top 会让箭头终点退回连接中心，导致横线、
                            # 纵线和箭头全部退化为不可见的零长度。
                            hidden_tail_bottom = round(
                                geometry(target).bottom()
                            )
                            head_number = flow_tail_heads.get(number)
                            # 只有经过无条件“否则”的条件尾，横向出口才
                            # 属于头部；没有分支的“如果结束”仍在正文
                            # 末端绘制横线，保持普通 if 的原有布局。
                            has_final_branch = row.lane in row.closing_lanes_before
                            if head_number is not None and has_final_branch:
                                head_block = self._editor.document().findBlockByNumber(head_number)
                                if head_block.isValid() and head_block.isVisible():
                                    conditional_head_middle = line_middle(head_block)
                                # 结束纵线的起点 Y 必须和右侧出口横线重合；
                                # 该横线位于隐藏“否则”前一条可见正文中心。
                                probe = block.previous()
                                while probe.isValid() and not probe.isVisible():
                                    probe = probe.previous()
                                if probe.isValid():
                                    # 结束横线和结束纵线都从上一条可见正文
                                    # 的实际文字中心起画，保持同一 Y 坐标。
                                    conditional_exit_middle = line_middle(
                                        probe, last=True
                                    )
                previous_middle = None
                if row.role == "branch":
                    previous_visible = block.previous()
                    while previous_visible.isValid() and not previous_visible.isVisible():
                        previous_visible = previous_visible.previous()
                else:
                    previous_visible = block
                if row.role == "branch" and previous_visible.isValid():
                    previous_middle = line_middle(previous_visible, last=True)
                empty_hidden_branch = bool(
                    is_hidden_branch
                    and (
                        row.lane in row.ends
                        or (
                            number + 1 < len(self._editor._flow_layout.rows)
                            and self._editor._flow_layout.rows[number + 1].role == "tail"
                            and self._editor._flow_layout.rows[number + 1].lane == row.lane
                        )
                    )
                )
                if empty_hidden_branch:
                    # 空否则没有可投影的正文，入口只能收束到上一可见行，
                    # 不能把箭头画到整个条件块之后的普通语句上。
                    middle = previous_middle if previous_middle is not None else top
                    paint_height = 0
                    paint_bottom = top
                # 流程线绘制步骤 2：从布局元数据读取当前行角色。
                # active_lanes 是仍在延伸的竖向轨道，ends 是本行收束的
                # 轨道，lane 表示当前 `.如果/.否则/.如果结束` 所属轨道。
                ends = set(row.ends)
                collapsed = number in self._editor._collapsed_flow_starts
                end_if_stem_to = paint_bottom
                end_if_arrow_to = end_if_stem_to
                # 布局层和源码统一使用标准命令名“如果结束”。
                if row.paint_type == FlowPaintType.CONDITIONAL_TAIL:
                    # 箭头以当前行和下一行的边界为中心分布。5px 长度无法
                    # 绝对二等分，因此按上方 2px、下方 3px 均匀落位。
                    line_boundary = (
                        hidden_tail_bottom
                        if is_hidden_tail and hidden_tail_bottom is not None
                        else paint_bottom
                    )
                    end_if_arrow_to = max(
                        middle + 1,
                        line_boundary + FLOW_ARROW_LENGTH // 2,
                    )
                    end_if_stem_to = max(
                        middle + 1,
                        round(end_if_arrow_to + 1 - FLOW_ARROW_ALTITUDE),
                    )
                if collapsed:
                    # 父块若也在隐藏区域结束，收口随最后一个可见头部上移。
                    end_row = self._editor._flow_layout.fold_ranges[number]
                    ends.update(self._editor._flow_layout.rows[end_row].ends)
                painter.save()
                # 流程线绘制步骤 3：先建立裁剪区域。裁剪只限制装饰线，
                # 不改变源码文字位置；隐藏的分支命令也要为横线和箭头
                # 预留完整宽度，结束节点还要额外预留向下出口高度。
                text = block.text()
                if text.strip():
                    # 草稿尾部或正文的缩进可能尚未对齐，只裁剪装饰线，不移动文字。
                    text_cursor = QTextCursor(block)
                    text_cursor.setPosition(block.position() + len(text) - len(text.lstrip()))
                    flow_offset = FLOW_LANE_OFFSET if self._editor._external_line_number_area else 0
                    visual_text_x = (
                        round(self._editor.contentOffset().x() + block.layout().lineAt(0).cursorToX(text_cursor.positionInBlock())[0])
                        + flow_offset
                        - self._editor._aligned_body_shift(block, row)
                    )
                    # 裁剪边界跟随最终视觉文字位置。固定流程层距可能使
                    # 深层文字向右补齐，若仍按源码首字符裁剪会截断该层横线。
                    right = round(visual_text_x) - FLOW_TEXT_GAP
                    if row.role in {"start", "branch"} and row.lane >= 0:
                        # 判断/分支命令的横线位于文字左侧；即使文字可见，
                        # 文字安全间距也可能把箭头尖端裁掉，因此裁剪边界
                        # 至少覆盖完整连接线和箭头。
                        connector_right = (
                            lane_x(row.lane, row)
                            + FLOW_CONNECTOR_LENGTH
                            + FLOW_ARROW_LENGTH
                            + 2
                        )
                        right = max(right, connector_right)
                    # “如果结束”的出口纵线需要跨出当前行；扩大本行装饰裁剪，
                    # 让固定长度的出口线能够落到下一行区域，而文字本身仍只
                    # 在当前行绘制。
                    clip_top = top
                    if row.role == "branch" and previous_middle is not None:
                        # 结束路径起点位于否则上一行中心，必须把上一行
                        # 的横向起点纳入装饰裁剪，但不改变正文文字区域。
                        clip_top = min(clip_top, previous_middle - 1)
                    elif is_hidden_tail:
                        # 尾部投影位于上一条可见正文的下半行，裁剪也要
                        # 向上覆盖该区域，但不能延伸到后续代码行。
                        clip_top = min(
                            clip_top,
                            middle,
                            conditional_head_middle
                            if conditional_head_middle is not None
                            else middle,
                        )
                    clip_height = max(
                        paint_height,
                        end_if_arrow_to - clip_top + 2,
                        1 if is_hidden_tail else 0,
                    )
                    painter.setClipRect(QRect(0, clip_top, max(0, right + 1), clip_height),
                                        Qt.ClipOperation.IntersectClip)
                # 结束轨道 X 由连接长度和箭头高度计算，Y 随可见正文布局。
                # 不使用旧固定 10px 偏移或 20px 回溯描述替代当前公式。
                closing_stem_lanes = set(row.closing_lanes_before)
                closing_stem_x = {
                    # 结束纵线沿历史流程图几何落在横线与箭头基部之间的中心。
                    closing_lane: lane_x(closing_lane, row)
                    + round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE) / 2)
                    for closing_lane in closing_stem_lanes
                }
                if (
                    row.role == "branch"
                    and row.lane >= 0
                    and row.command_key != "switch"
                ):
                    # 判断分支只增加横向箭头，不创建偏移出口线。
                    # 其他条件分支保留原有出口，默认/否则在此收束主轨道。
                    if row.command_key in {"else", "judge_default"}:
                        draw_vertical_segment(lane_x(row.lane, row), top, middle)
                    closing_stem_x[row.lane] = lane_x(row.lane, row) + round(
                        (FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE) / 2
                    )
                    # 隐藏分支的结束头部位于上一条可见正文中心；
                    # 横线和短纵段复用此 Y，移动时还需同步上方裁剪范围。
                    closing_start_y = (
                        previous_middle
                        if is_hidden_branch and previous_middle is not None
                        else conditional_exit_middle
                        if conditional_exit_middle is not None
                        else previous_middle if previous_middle is not None else middle
                    )
                    # 隐藏“否则”同时补横线和短纵段；纵段只接到下一条
                    # 可见正文顶部前 1px，避免覆盖后续行负责的整段纵线。
                    painter.drawLine(
                        closing_stem_x[row.lane],
                        closing_start_y,
                        lane_x(row.lane, row) + FLOW_CONNECTOR_LENGTH,
                        closing_start_y,
                    )
                    draw_vertical_segment(
                        closing_stem_x[row.lane],
                        closing_start_y,
                        (
                            round(
                                geometry(target).top()
                            )
                            - 1
                            if is_hidden_branch and target.isValid()
                            else paint_bottom + 1
                        ),
                    )
                # 内层分支只负责自己的入口，外层出口线仍须穿过本行。
                for closing_lane in closing_stem_lanes:
                    if row.role == "branch" and row.lane == closing_lane:
                        continue
                    x = closing_stem_x[closing_lane]
                    if (
                        row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                        and row.lane == closing_lane
                    ):
                        # 条件尾的结束纵线由下面的 draw_connector(stem=...)
                        # 统一绘制；这里跳过同一轨道，避免两次 drawLine
                        # 叠加后把虚线局部填成实线。
                        continue
                    next_row = number + 1
                    closes_on_hidden_tail = (
                        next_row < len(self._editor._flow_layout.rows)
                        and next_row in self._editor._structural_hidden_flow_rows
                        and next_row not in self._editor._fold_hidden_flow_rows
                        and self._editor._flow_layout.rows[next_row].role == "tail"
                        and self._editor._flow_layout.rows[next_row].lane == closing_lane
                    )
                    end = middle if closing_lane in ends else paint_bottom
                    # 零高度结构行由相邻可见正文覆盖父轨道，避免点线重复叠画。
                    if structural_projection:
                        continue
                    segment_start = top - 1
                    # 最后一行的结束轨道整段交给隐藏尾节点绘制，避免在
                    # 行中心拼接两段虚线，方形端帽还会改变拼接处的空隙。
                    if closes_on_hidden_tail:
                        continue
                    segment_end = end + 1
                    draw_vertical_segment(x, segment_start, segment_end)
                for level in set(row.active_lanes) | ends:
                    if collapsed and level == row.lane:
                        continue
                    if level in row.true_flow_lanes:
                        # 如果真只画头部横线和贯穿正文的主轨道，向下箭头
                        # 与主轨道同 X；内外层分别处理，不生成普通条件尾横线。
                        # 嵌入视口无文档边距，顶层轨道可能恰在 X=0；
                        # 给向下箭头留出半个底边，防止左半边被视口裁掉。
                        x = max(FLOW_ARROW_LENGTH // 2, lane_x(level, row))
                        start_y = middle if row.role == "start" and level == row.lane else top
                        if level in row.true_flow_ends:
                            boundary = hidden_tail_bottom if is_hidden_tail else paint_bottom
                            if boundary is None:
                                boundary = paint_bottom
                            tip_y = boundary + FLOW_ARROW_LENGTH // 2
                            stem_end = round(tip_y + 1 - FLOW_ARROW_ALTITUDE)
                            if is_hidden_tail:
                                start_y = middle
                            draw_connector(
                                x, start_y, arrow=False, draw_shaft=False,
                                stem_x=x, stem_to=max(start_y + 1, stem_end),
                                down_arrow_to=tip_y,
                            )
                        else:
                            next_number = number + 1
                            end_y = paint_bottom
                            if (
                                next_number < len(self._editor._flow_layout.rows)
                                and next_number in self._editor._structural_hidden_flow_rows
                                and level in self._editor._flow_layout.rows[next_number].true_flow_ends
                            ):
                                end_y = line_middle(block, last=True)
                            if not structural_projection:
                                draw_vertical_segment(x, start_y, end_y)
                        if row.role == "start" and level == row.lane:
                            draw_connector(x, middle, arrow=False)
                        continue
                    # 无条件否则终止主轨道；否则如果和判断仍需把假条件
                    # 连到下一分支，不能在第一条条件分支处提前断线。
                    skip_old_vertical = (
                        level in row.final_branch_lanes_before
                        or (row.command_key in {"else", "judge_default"} and row.role == "branch" and level == row.lane)
                    )
                    # 如果结束的旧主轨道由 ends 带入会在左侧再画一条
                    # 尾线；结束纵向线已由分支状态线负责，跳过旧轨道。
                    skip_old_vertical = skip_old_vertical or (
                        row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                        and level == row.lane
                        and (level in row.final_branch_lanes_before or is_hidden_tail)
                    )
                    x = lane_x(level, row)
                    # 当前流程头的主竖线从横线中心起画；穿过本行的
                    # 其他轨道从块顶部开始，不能借用内层命令的中心 Y。
                    start_y = middle if row.role == "start" and level == row.lane else top
                    # 真分支主纵线在“否则”行收止；否则之后的流程由
                    # 结束出口线接管，避免起始线贯穿整个判断块。
                    end_y = (
                        middle
                        if level in ends or (row.command_key in {"else", "judge_default"} and row.role == "branch" and level == row.lane)
                        else paint_bottom
                    )
                    next_number = number + 1
                    if (
                        next_number < len(self._editor._flow_layout.rows)
                        and next_number in self._editor._structural_hidden_flow_rows
                        and next_number not in self._editor._fold_hidden_flow_rows
                        and self._editor._flow_layout.rows[next_number].role == "tail"
                        and self._editor._flow_layout.rows[next_number].lane == level
                    ):
                        # 无否则的主轨道在隐藏出口中心收口，不能先延伸到
                        # 行底再由尾节点反向叠画，造成虚线变实线。
                        end_y = max(start_y, line_middle(block, last=True))
                    if not skip_old_vertical:
                        draw_vertical_segment(x, start_y, end_y)
                    if row.role == "start" and level == row.lane:
                        # 流程线绘制步骤 5：`.如果` 起始行只画横向连接线，
                        # 不绘制箭头；连接线在命令文字左侧收止。
                        # 起始判断行只绘制连接横线，不加箭头；箭头留给
                        # `否则` 分支和结束节点，保持流程图入口简洁。
                        draw_connector(x, middle, arrow=False)
                    elif level in ends or (row.role == "branch" and level == row.lane):
                        # 流程线绘制步骤 6：`.否则` 行或收束轨道绘制横线。
                        # 分支使用右向箭头；`.如果结束` 改为从横线节点
                        # 向下延伸，并在出口末端绘制向下箭头。
                        # Qt 端点也会计入像素，短连接末端补右向箭头，
                        # 让分支和流程尾部具备明确的执行方向。
                        draw_connector(
                            x,
                            (
                                conditional_exit_middle
                                if (
                                    is_hidden_tail
                                    and row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                    and level == row.lane
                                    and conditional_exit_middle is not None
                                )
                                else middle
                            ),
                            arrow=not (
                                row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                and level == row.lane
                            ),
                            draw_shaft=not (
                                row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                and level == row.lane
                                and level in row.final_branch_lanes_before
                                and not is_hidden_tail
                            ) and not (
                                is_hidden_tail
                                and row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                and level == row.lane
                                and conditional_exit_middle is not None
                            ),
                            # 隐藏结束节点也必须绘制横线中心到出口箭头的
                            # 纵向连接；其几何已投影到上一条可见正文。
                            draw_stem=True,
                            stem_start=(
                            round(geometry(target).top()) - 1
                                if is_hidden_tail and target.isValid()
                                and level == row.lane
                                and level in row.final_branch_lanes_before
                                else None
                            ),
                            stem_x=(
                                x + round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE) / 2)
                                if row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                and level == row.lane
                                else None
                            ),
                            stem_to=(
                                end_if_stem_to
                                if row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                and level == row.lane
                                and end_if_stem_to > (
                                    conditional_exit_middle
                                    if is_hidden_tail and conditional_exit_middle is not None
                                    else middle
                                )
                                else None
                            ),
                            down_arrow_to=(
                                end_if_arrow_to
                                if row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                and level == row.lane
                                and end_if_stem_to > (
                                    conditional_exit_middle
                                    if is_hidden_tail and conditional_exit_middle is not None
                                    else middle
                                )
                                else None
                            ),
                        )
                if collapsed and row.lane >= 0 and self._editor._flow_show_arrows:
                    # 收起后正文和尾节点均不可见，用双右箭头明确表示该
                    # 流程仍包含隐藏内容。偶数像素高度有上下两个中心像素，
                    # 固定取上方中心，避免箭头视觉重心落到代码行底部。
                    collapsed_middle = top + max(0, height - 1) // 2
                    paint_flow_arrows(
                        painter,
                        collapsed_flow_arrow_geometry(
                            lane_x(row.lane, row),
                            collapsed_middle,
                        ),
                        pen.color(),
                    )
                painter.restore()
            top = bottom
            block = block.next()
        painter.restore()

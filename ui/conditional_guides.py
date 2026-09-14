"""条件分支的跳转布局；只描述执行路径，不依赖 Qt 或修改源码。"""

from dataclasses import dataclass, field


@dataclass
class ConditionalGuide:
    start: int
    level: int
    end: int
    branches: list[tuple[int, str]] = field(default_factory=list)


@dataclass(frozen=True)
class ConditionalJump:
    """一条语义跳转：假条件进入下一分支，已执行分支退出整个判断。"""

    owner: int
    source: int
    target: int
    kind: str


@dataclass(frozen=True)
class ConditionalStroke:
    """单行内的路径片段，锚点由绘制层转换为像素。"""

    owner: int
    level: int
    route: str
    top: str
    bottom: str
    enter: bool = False
    arrow: str = ""


def build_conditional_strokes(guides: dict[int, ConditionalGuide], row_count: int):
    """按行缓存真假分支和分支结束跳转线。"""
    rows: list[list[ConditionalStroke]] = [[] for _ in range(row_count)]
    jumps: list[ConditionalJump] = []
    for guide in guides.values():
        branches = [(row, command) for row, command in guide.branches if guide.start < row <= guide.end]
        if not branches:
            continue
        first_branch = branches[0][0]
        # false: 条件失败时从头部绕到第一个否则入口。
        jumps.append(ConditionalJump(guide.start, guide.start, first_branch, "false"))
        _append_route(rows, guide, guide.start, first_branch, "false", enter=True, arrow="right")
        # exit: 条件成立分支执行完后越过否则区域，在结束位置汇合。
        jumps.append(ConditionalJump(guide.start, guide.start, guide.end, "exit"))
        _append_route(rows, guide, guide.start, guide.end, "exit", enter=True, arrow="right")
        # 否则分支也从入口继续到公共结束点；结束点只绘制一次出口箭头。
        if first_branch < guide.end:
            _append_route(rows, guide, first_branch, guide.end, "false", enter=False, arrow="merge")
    return rows, tuple(jumps)


def _append_route(rows, guide, source, target, route, *, enter, arrow):
    for row in range(source, target + 1):
        rows[row].append(ConditionalStroke(
            guide.start, guide.level, route,
            "middle" if row == source else "top",
            "middle" if row == target else "bottom",
            enter=enter and row == source,
            arrow=arrow if row == target else "",
        ))

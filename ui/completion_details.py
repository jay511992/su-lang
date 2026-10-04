"""候选详情的纯文本转富文本规则，不依赖 Qt 控件和候选模型。"""

from __future__ import annotations

import re
from html import escape

# 内部接口字段不展示在面向用户的候选详情中。
_HIDDEN_DETAIL_FIELDS = frozenset({"英文名", "英文名称", "稳定名称", "内部名称", "C++ 名称"})
_DETAIL_TYPE_PATTERN = re.compile(
    r"(?:无返回值|通用型|字节型|短整数型|整数型|长整数型|小数型|双精度小数型|"
    r"逻辑型|日期时间型|文本型|字节集|子程序指针)(?:数组)?"
)
_DETAIL_TYPE_COLOR = "#4ec9b0"
# 候选列表与详情标题复用语义配色，修改颜色只需维护这一处。
COMPLETION_CATEGORY_COLORS = {
    "系统语法": "#dcdcaa",
    "系统关键词": "#dcdcaa",
    "内置类型": "#4ec9b0",
    "数据类型": "#4ec9b0",
    "支持库函数": "#7fc98d",
    "支持库类型": "#4ec9b0",
    "支持库常量": "#d7ba7d",
    "项目符号": "#75bfff",
    "程序集": "#e4b179",
    "函数": "#c3a0e8",
    "类型": "#4ec9b0",
    "参数": "#9cdcfe",
    "局部变量": "#79b9e8",
    "全局变量": "#7ec6df",
    "成员变量": "#8cc7ea",
    "组件实例": "#e4b179",
    "组件方法": "#7fc98d",
    "类方法": "#c3a0e8",
    "类成员": "#8cc7ea",
    "组件属性": "#8cc7ea",
}


def format_completion_detail(
    detail: str,
    *,
    title: str = "",
    category: str = "",
    parent: str = "",
) -> str:
    """把候选详情转换成仅使用文字着色和分割线的富文本。"""
    lines = [line.rstrip() for line in str(detail).splitlines() if line.strip()]
    if not lines:
        return ""

    heading = str(title).strip()
    first_line = lines[0].strip()
    uses_detail_heading = not heading or (
        len(lines) > 1
        and (
            first_line == heading
            or first_line.startswith((f"{heading}（", f"{heading}("))
        )
    )
    if uses_detail_heading:
        heading = first_line
        lines = lines[1:]
    # 详情标题始终使用候选显示名，避免把括号内的英文接口名带到界面。
    heading = str(title).strip() or re.sub(r"[（(][A-Za-z_][\w:<>*&\s]*[）)]$", "", heading).strip()

    accent = COMPLETION_CATEGORY_COLORS.get(str(category), "#75bfff")
    badge = (
        f'<span style="color:#aebdca;">&nbsp;&nbsp;{escape(str(category))}</span>'
        if category
        else ""
    )
    parent_line = (
        f'<div style="color:#8494a6; margin-top:3px;">{escape(str(parent))}</div>'
        if parent and str(parent).strip() not in {heading, category}
        else ""
    )

    rows: list[str] = []

    def colorize_type_value(label: str, raw_value: str) -> str:
        """给字段值中的中文数据类型增加类型色。"""
        escaped_value = escape(raw_value.strip()) or "&nbsp;"
        if label in {"类型", "数据类型"}:
            return f'<span style="color:{_DETAIL_TYPE_COLOR};">{escaped_value}</span>'
        matches = list(_DETAIL_TYPE_PATTERN.finditer(escaped_value))
        if not matches:
            return escaped_value
        parts: list[str] = []
        end = 0
        for match in matches:
            parts.append(escaped_value[end:match.start()])
            parts.append(
                f'<span style="color:{_DETAIL_TYPE_COLOR};">{match.group(0)}</span>'
            )
            end = match.end()
        parts.append(escaped_value[end:])
        return "".join(parts)

    for raw_line in lines:
        stripped = raw_line.strip()
        if stripped.endswith(("：", ":")) and stripped.count("：") + stripped.count(":") == 1:
            section = stripped[:-1].strip()
            rows.append(
                '<tr><td colspan="2" style="padding:7px 9px 3px 9px; '
                'border-top:1px solid #3f4b57; color:#d7ba7d;">'
                f'<b>{escape(section)}</b></td></tr>'
            )
            continue
        field = re.match(r"^(?P<label>[^：:]+)[：:]\s*(?P<value>.*)$", stripped)
        if field is not None:
            raw_label = field.group("label").strip()
            if raw_label in _HIDDEN_DETAIL_FIELDS:
                continue
            label = escape(raw_label)
            value = colorize_type_value(raw_label, field.group("value"))
            rows.append(
                '<tr><td valign="top" style="padding:3px 9px; color:#9cb2c8; '
                'white-space:nowrap;">'
                f'{label}</td><td style="padding:3px 10px 3px 2px; color:#d7e2ee;">'
                f'{value}</td></tr>'
            )
            continue
        rows.append(
            '<tr><td colspan="2" style="padding:3px 9px; color:#d7e2ee;">'
            f'{escape(stripped)}</td></tr>'
        )

    body = "".join(rows) or (
        '<tr><td style="padding:4px 9px; color:#8494a6;">暂无详细说明</td></tr>'
    )
    return (
        '<table cellspacing="0" cellpadding="0" width="420">'
        '<tr><td style="padding:6px 8px; border-bottom:1px solid #5a6570;">'
        f'<span style="color:{accent}; font-size:13px;"><b>{escape(heading)}</b></span>'
        f'{badge}{parent_line}</td></tr>'
        f'<tr><td><table cellspacing="0" cellpadding="0" width="100%">{body}</table></td></tr>'
        '</table>'
    )

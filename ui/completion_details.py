"""候选详情的纯文本转富文本规则，不依赖 Qt 控件和候选模型。"""

from __future__ import annotations

import re
from html import escape

from ui import themes

# 内部接口字段不展示在面向用户的候选详情中。
_HIDDEN_DETAIL_FIELDS = frozenset({"英文名", "英文名称", "稳定名称", "内部名称", "C++ 名称"})
_DETAIL_TYPE_PATTERN = re.compile(
    r"(?:无返回值|通用型|字节型|短整数型|整数型|长整数型|小数型|双精度小数型|"
    r"逻辑型|日期时间型|文本型|字节集|子程序指针)(?:数组)?"
)
# 类别色与类型色统一由主题模块按当前主题取语法色，浅色/深色各自可读。


def format_completion_detail(
    detail: str,
    *,
    title: str = "",
    category: str = "",
    parent: str = "",
    theme_id: str = "",
) -> str:
    """把候选详情转换成仅使用文字着色和分割线的富文本。"""
    resolved_theme = theme_id or themes.current_theme_id()
    semantic = themes.semantic_colors(resolved_theme)
    muted = semantic.popup_muted
    text = semantic.popup_text
    border = semantic.popup_border
    section_color = semantic.warning
    label_color = semantic.timestamp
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

    accent = themes.completion_category_color(resolved_theme, str(category))
    badge = (
        f'<span style="color:{label_color};">&nbsp;&nbsp;{escape(str(category))}</span>'
        if category
        else ""
    )
    parent_line = (
        f'<div style="color:{muted}; margin-top:3px;">{escape(str(parent))}</div>'
        if parent and str(parent).strip() not in {heading, category}
        else ""
    )

    rows: list[str] = []

    def colorize_type_value(label: str, raw_value: str) -> str:
        """给字段值中的中文数据类型增加类型色。"""
        type_color = themes.detail_type_color(resolved_theme)
        escaped_value = escape(raw_value.strip()) or "&nbsp;"
        if label in {"类型", "数据类型"}:
            return f'<span style="color:{type_color};">{escaped_value}</span>'
        matches = list(_DETAIL_TYPE_PATTERN.finditer(escaped_value))
        if not matches:
            return escaped_value
        parts: list[str] = []
        end = 0
        for match in matches:
            parts.append(escaped_value[end:match.start()])
            parts.append(
                f'<span style="color:{type_color};">{match.group(0)}</span>'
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
                f'border-top:1px solid {border}; color:{section_color};">'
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
                f'<tr><td valign="top" style="padding:3px 9px; color:{label_color}; '
                'white-space:nowrap;">'
                f'{label}</td><td style="padding:3px 10px 3px 2px; color:{text};">'
                f'{value}</td></tr>'
            )
            continue
        rows.append(
            f'<tr><td colspan="2" style="padding:3px 9px; color:{text};">'
            f'{escape(stripped)}</td></tr>'
        )

    body = "".join(rows) or (
        f'<tr><td style="padding:4px 9px; color:{muted};">暂无详细说明</td></tr>'
    )
    return (
        '<table cellspacing="0" cellpadding="0" width="420">'
        f'<tr><td style="padding:6px 8px; border-bottom:1px solid {border};">'
        f'<span style="color:{accent}; font-size:13px;"><b>{escape(heading)}</b></span>'
        f'{badge}{parent_line}</td></tr>'
        f'<tr><td><table cellspacing="0" cellpadding="0" width="100%">{body}</table></td></tr>'
        '</table>'
    )

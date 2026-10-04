"""确定性整理模型上下文，保留任务、工具调用配对与最近的源码观察。"""

from __future__ import annotations

import json


def context_size(messages: list[dict]) -> int:
    return sum(len(json.dumps(message, ensure_ascii=False)) for message in messages)


def compact_context(messages: list[dict], budget: int, *, task_index: int) -> tuple[list[dict], bool]:
    """只缩短旧工具数据与已结束的历史轮次，不截断工具调用协议。"""
    size = context_size(messages)
    if size <= budget:
        return messages, False
    result = [dict(message) for message in messages]
    definitions = {}
    for message in result:
        for call in message.get("tool_calls", []):
            definitions[call["id"]] = call["function"]
    # 每次工具回复仍保留，防止服务端拒绝缺少 tool_call_id 配对的消息。
    latest_calls: dict[str, int] = {}
    for index, message in enumerate(result):
        if message.get("role") == "tool":
            function = definitions.get(message.get("tool_call_id"), {})
            latest_calls[function.get("name", "")] = index
    for index, message in enumerate(result):
        if message.get("role") != "tool":
            continue
        function = definitions.get(message.get("tool_call_id"), {})
        name = function.get("name", "")
        if index >= len(result) - 4 or latest_calls.get(name) == index:
            continue
        content = message.get("content", "")
        if len(content) < 1000:
            continue
        previous_size = len(json.dumps(message, ensure_ascii=False))
        message["content"] = json.dumps({
            "context_note": "较早的工具数据已省略；需要时重新读取源码或诊断，不能依据旧内容猜测。",
            "tool": name,
        }, ensure_ascii=False)
        size += len(json.dumps(message, ensure_ascii=False)) - previous_size
        if size <= budget:
            return result, True
    # 历史仅含已结束的用户/助手消息；当前任务及本轮工具链始终保留。
    if task_index > 1:
        result = [result[0], *result[task_index:]]
    if context_size(result) > budget:
        raise ValueError("当前任务上下文仍过大，请缩小任务或提高上下文字符上限")
    return result, True

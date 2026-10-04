"""长任务上下文整理不破坏工具配对或当前任务。"""

from copy import deepcopy

import pytest

from plugins.ai_agent.context import compact_context, context_size


def conversation():
    messages = [{"role": "system", "content": "规则"}, {"role": "user", "content": "当前任务"}]
    for index in range(4):
        messages.extend([
            {"role": "assistant", "content": "", "tool_calls": [{"id": str(index), "type": "function",
             "function": {"name": "read_source", "arguments": '{"path":"主.su"}'}}]},
            {"role": "tool", "tool_call_id": str(index), "content": str(index) * 5000},
        ])
    return messages


def test_compaction_keeps_pairing_latest_observation_and_original_messages():
    messages = conversation()
    original = deepcopy(messages)
    compacted, changed = compact_context(messages, 12_000, task_index=1)
    assert changed
    assert context_size(compacted) <= 12_000
    assert "已省略" in compacted[3]["content"]
    assert compacted[-4:] == messages[-4:]
    assert compacted[:2] == messages[:2]
    for call, result in zip(compacted[2::2], compacted[3::2], strict=True):
        assert call["tool_calls"][0]["id"] == result["tool_call_id"]
    assert messages == original


def test_compaction_drops_finished_history_and_preserves_current_tool_chain():
    original = conversation()
    messages = [original[0], {"role": "user", "content": "旧任务" * 5000},
                {"role": "assistant", "content": "旧回答" * 5000}, *original[1:]]
    compacted, changed = compact_context(messages, 12_000, task_index=3)
    assert changed
    assert compacted[1] == original[1]
    assert "旧任务" not in str(compacted)
    assert compacted[-4:] == original[-4:]


def test_oversized_current_observation_fails_without_truncating_source():
    messages = conversation()
    original = deepcopy(messages)
    with pytest.raises(ValueError, match="上下文仍过大"):
        compact_context(messages, 1000, task_index=1)
    assert original == messages
    compacted, changed = compact_context(messages, 100_000, task_index=1)
    assert not changed and compacted == messages

"""调试断点与稳定语句 ID 的绑定、迁移与行号归一化。

该协作对象只依赖序列化器，不依赖 ``ProjectDocument``，便于独立测试。
``ProjectDocument`` 通过同名委托方法保留既有公共接口。
"""
from __future__ import annotations

from model.ast import Program
from model.breakpoints import BreakpointManager
from storage.source_serializer import SourceSerializer


class BreakpointBinding:
    """将持久化断点映射到稳定语句 ID，并维护行号回退。"""

    def __init__(self, serializer: SourceSerializer):
        self.serializer = serializer

    def get(self, program: Program) -> list[dict[str, object]]:
        """返回项目持久化断点列表的独立副本。"""
        value = program.metadata.get("debug_breakpoints", [])
        return [dict(item) for item in value if isinstance(item, dict)] if isinstance(value, list) else []

    def set(self, program: Program, breakpoints: list[dict[str, object]]) -> None:
        """将规范化后的断点列表写回项目元数据。"""
        program.metadata["debug_breakpoints"] = BreakpointManager.from_list(breakpoints).to_list()

    def statement_line_ranges(self, program: Program, code_file_id: str) -> dict[str, tuple[int, int]]:
        """返回当前序列化源码中语句 ID 到行范围的映射。"""
        return self.serializer.statement_line_ranges(program, code_file_id)

    def line(self, program: Program, breakpoint: dict[str, object]) -> int | None:
        """将持久化断点解析为当前源码行号。

        优先使用稳定语句 ID（表格编辑会移动行号）；存储的 ``line`` 仅作为
        旧项目的兼容回退。
        """
        file_id = str(breakpoint.get("file_id", ""))
        statement_id = str(breakpoint.get("statement_id", ""))
        if file_id and statement_id:
            try:
                line_range = self.statement_line_ranges(program, file_id).get(statement_id)
            except (KeyError, ValueError):
                line_range = None
            if line_range:
                return line_range[0]
            return None
        try:
            raw_line = breakpoint.get("line", 0)
            if not isinstance(raw_line, (str, bytes, bytearray, int, float)) or isinstance(raw_line, bool):
                return None
            line = int(raw_line)
        except (TypeError, ValueError):
            return None
        return line if line > 0 else None

    def normalize(self, program: Program, serialization: Program) -> None:
        """在文档编辑后刷新断点的行号回退，并删除已失效的断点。

        稳定语句 ID 仍为权威来源，``line`` 字段在行移动后同步更新；被删除
        的语句或文件对应的断点会在同一事务内清除。
        """
        raw = program.metadata.get("debug_breakpoints", [])
        if not isinstance(raw, list) or not raw:
            return
        ranges: dict[str, dict[str, tuple[int, int]]] = {}
        # 切换断点时只序列化实际含断点的文件，避免遍历整个项目的正文。
        requested = {str(item.get("file_id", "")) for item in raw if isinstance(item, dict)}
        for code_file in program.code_files:
            if code_file.id not in requested:
                continue
            try:
                ranges[code_file.id] = self.serializer.statement_line_ranges(serialization, code_file.id)
            except (KeyError, ValueError):
                ranges[code_file.id] = {}
        normalized = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            file_id = str(item.get("file_id", ""))
            statement_id = str(item.get("statement_id", ""))
            if file_id not in ranges:
                continue
            if not statement_id:
                line = item.get("line")
                if isinstance(line, int) and not isinstance(line, bool):
                    statement_id = next((node_id for node_id, (start, end) in ranges[file_id].items()
                                         if start <= line <= end), "")
                    if statement_id:
                        item["statement_id"] = statement_id
            line_range = ranges.get(file_id, {}).get(statement_id)
            if statement_id and line_range is None:
                continue
            if line_range:
                item["line"] = line_range[0]
            normalized.append(item)
        if "debug_breakpoints" in program.metadata:
            program.metadata["debug_breakpoints"] = normalized

    def migrate(self, program: Program, serialization: Program) -> None:
        """在源码变更前把旧的行号断点绑定到语句 ID，不记录历史。"""
        raw = program.metadata.get("debug_breakpoints", [])
        if isinstance(raw, list) and any(isinstance(item, dict) and not item.get("statement_id") for item in raw):
            self.normalize(program, serialization)

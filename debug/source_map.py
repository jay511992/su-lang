from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath


@dataclass(frozen=True, slots=True)
class SourceMapEntry:
    generated_file: str
    generated_line: int
    source_file_id: str
    source_line: int
    node_id: str = ""


class SourceMap:
    MARKER = re.compile(r"// EIDE_SOURCE (?P<file>[A-Za-z0-9_-]+) (?P<line>\d+) (?P<node>[A-Za-z0-9_-]+)")

    def __init__(self, entries: list[SourceMapEntry] | None = None):
        self.entries = entries or []

    def add(self, entry: SourceMapEntry) -> None:
        self.entries.append(entry)

    def by_generated(self, path: str, line: int) -> SourceMapEntry | None:
        """按编译器报告的位置查找源码映射。

        编译器可能使用绝对路径或不同的相对路径前缀，且错误行可能落在
        同一易代码语句生成的后续 C++ 行，因此精确匹配失败时取最近的前置映射。
        """
        normalized = self._normalize_path(path)
        candidates = [
            item for item in self.entries
            if self._normalize_path(item.generated_file) == normalized
        ]
        if not candidates:
            file_name = PurePosixPath(normalized).name.casefold()
            candidates = [
                item for item in self.entries
                if PurePosixPath(self._normalize_path(item.generated_file)).name.casefold() == file_name
            ]
        if not candidates:
            return None
        exact = next((item for item in candidates if item.generated_line == line), None)
        if exact is not None:
            return exact
        preceding = [item for item in candidates if item.generated_line <= line]
        if not preceding:
            return None
        nearest = max(preceding, key=lambda item: item.generated_line)
        return nearest if line - nearest.generated_line <= 50 else None

    def by_generated_exact(self, path: str, line: int) -> SourceMapEntry | None:
        """精确匹配生成行，供调用栈避免把入口或函数尾映射到上一语句。"""
        normalized = self._normalize_path(path)
        exact = next(
            (
                item
                for item in self.entries
                if self._normalize_path(item.generated_file) == normalized
                and item.generated_line == line
            ),
            None,
        )
        if exact is not None:
            return exact
        file_name = PurePosixPath(normalized).name.casefold()
        return next(
            (
                item
                for item in self.entries
                if PurePosixPath(self._normalize_path(item.generated_file)).name.casefold() == file_name
                and item.generated_line == line
            ),
            None,
        )

    @staticmethod
    def _normalize_path(path: str) -> str:
        value = str(path).replace("\\", "/")
        while value.startswith("./"):
            value = value[2:]
        return value.rstrip("/").casefold()

    def by_source(self, file_id: str, line: int) -> list[SourceMapEntry]:
        return [item for item in self.entries if item.source_file_id == file_id and item.source_line == line]

    @classmethod
    def from_generated(cls, files, source_positions: dict[str, tuple[str, int]] | None = None) -> SourceMap:
        result = cls()
        for generated in files:
            mappings = getattr(generated, "source_mappings", None)
            if mappings:
                for mapping in mappings:
                    node_id = str(getattr(mapping, "node_id", ""))
                    source = (
                        str(getattr(mapping, "source_file_id", "")),
                        int(getattr(mapping, "source_line", 0)),
                    )
                    if source_positions and node_id in source_positions:
                        source = source_positions[node_id]
                    if source[0] and source[1] > 0:
                        result.add(SourceMapEntry(
                            generated.relative_path,
                            int(getattr(mapping, "generated_line", 0)),
                            source[0],
                            source[1],
                            node_id,
                        ))
                continue
            # 兼容读取旧生成结果中的注释标记；新生成器不再输出这类注释。
            for line_number, line in enumerate(generated.content.splitlines(), 1):
                match = cls.MARKER.search(line)
                if not match:
                    continue
                node_id = match.group("node")
                source = (match.group("file"), int(match.group("line")))
                if source_positions and node_id in source_positions:
                    source = source_positions[node_id]
                if source:
                    # Standalone markers describe the following generated code
                    # line. GDB reports the executable line, not its comment.
                    result.add(SourceMapEntry(generated.relative_path, line_number + 1, source[0], source[1], node_id))
        return result

    def generated_for_source(self, file_id: str, line: int) -> list[SourceMapEntry]:
        return [item for item in self.entries if item.source_file_id == file_id and item.source_line == line]

    def generated_for_breakpoint(
        self,
        file_id: str,
        line: int,
        statement_id: str = "",
    ) -> list[SourceMapEntry]:
        """按稳定语句 ID 解析断点，旧断点再回退到源码行号。"""
        if statement_id:
            matches = [
                item
                for item in self.entries
                if item.source_file_id == file_id and item.node_id == statement_id
            ]
            if matches:
                return matches
            # 项目升级或历史编辑可能使持久化的语句 ID 失效；行号仍是
            # 旧项目可用的兼容信息，且已由断点绑定层同步到当前源码。
            return self.generated_for_source(file_id, line)
        return self.generated_for_source(file_id, line)

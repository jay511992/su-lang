from __future__ import annotations

import re
from dataclasses import dataclass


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
        return next((item for item in self.entries if item.generated_file == path and item.generated_line == line), None)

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

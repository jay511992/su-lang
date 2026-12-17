"""源码文件的内容缓存；输入来自独立保存快照，不依赖可变文档版本号。"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Sequence

from model.ast import Assembly, CodeFile, Program
from storage.source_serializer import SourceSerializer

# 缓存上限：超过时淘汰最久未访问的条目，避免长期运行内存无限增长。
_MAX_CACHE_ENTRIES = 64


class SourceFileCache:
    """比较当前文件涉及的声明，未改变时复用序列化文本。LRU 淘汰。"""

    def __init__(self, max_entries: int = _MAX_CACHE_ENTRIES) -> None:
        self._entries: OrderedDict[str, tuple[tuple, str]] = OrderedDict()
        self._max_entries = max_entries

    def prune(self, program: Program) -> None:
        ids = {file.id for file in program.code_files}
        for key in [k for k in self._entries if k not in ids]:
            del self._entries[key]

    @staticmethod
    def index_assemblies_by_file(program: Program) -> dict[str, list[Assembly]]:
        """一次索引所有归属关系，保持程序集在项目中的顺序。"""
        files_by_assembly: dict[str, list[str]] = {}
        for code_file in program.code_files:
            if code_file.file_kind != "resources":
                for assembly_id in set(code_file.assembly_ids):
                    files_by_assembly.setdefault(assembly_id, []).append(code_file.id)
        assemblies_by_file: dict[str, list[Assembly]] = {}
        no_files: list[str] = []
        for assembly in program.assemblies:
            for file_id in files_by_assembly.get(assembly.id, no_files):
                assemblies_by_file.setdefault(file_id, []).append(assembly)
        return assemblies_by_file

    def serialize(
        self, serializer: SourceSerializer, program: Program, code_file: CodeFile, assemblies: Sequence[Assembly],
    ) -> str:
        """接收只读保存快照，避免未来编辑改写缓存的比较基准。"""
        content: object
        if code_file.file_kind == "resources":
            content = program.resources
        elif code_file.file_kind == "globals":
            content = [item.global_variables for item in assemblies]
        elif code_file.file_kind == "types":
            content = [item.type_definitions for item in assemblies]
        elif program.metadata.get("split_declaration_files"):
            content = [(item.name, item.remark, item.is_class, item.base_class,
                        item.assembly_variables, item.subroutines) for item in assemblies]
        else:
            content = assemblies
        key = (code_file, bool(program.metadata.get("split_declaration_files")), content)
        previous = self._entries.get(code_file.id)
        if previous is not None and previous[0] == key:
            # 命中：移到末尾标记最近使用。
            self._entries.move_to_end(code_file.id)
            return previous[1]
        text = serializer.serialize_resolved_code_file(program, code_file, assemblies)
        self._entries[code_file.id] = (key, text)
        self._entries.move_to_end(code_file.id)
        # 淘汰最久未访问的条目。
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)
        return text

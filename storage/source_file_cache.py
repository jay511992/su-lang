"""源码文件的内容缓存；输入来自独立保存快照，不依赖可变文档版本号。"""

from __future__ import annotations

from model.ast import CodeFile, Program
from storage.source_serializer import SourceSerializer


class SourceFileCache:
    """比较当前文件涉及的声明，未改变时复用序列化文本。"""

    def __init__(self) -> None:
        self._entries: dict[str, tuple[tuple, str]] = {}

    def prune(self, program: Program) -> None:
        ids = {file.id for file in program.code_files}
        self._entries = {key: value for key, value in self._entries.items() if key in ids}

    def serialize(self, serializer: SourceSerializer, program: Program, code_file: CodeFile) -> str:
        """接收只读保存快照，避免未来编辑改写缓存的比较基准。"""
        assemblies = [item for item in program.assemblies if item.id in code_file.assembly_ids]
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
            return previous[1]
        text = serializer.serialize_code_file(program, code_file.id)
        self._entries[code_file.id] = (key, text)
        return text

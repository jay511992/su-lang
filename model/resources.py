from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

from model.ast import new_id

RESOURCE_KINDS: dict[str, str] = {
    "icon": "图标",
    "bitmap": "图片",
    "cursor": "光标",
    "rcdata": "原始文件",
}

# 资源源码使用中文指令表达资源类别。解析时也接受“原始文件”，便于
# 兼容界面中的完整中文名称；保存时统一使用较简洁的“.文件”。
RESOURCE_DIRECTIVE_KINDS: dict[str, str] = {
    "图片": "bitmap",
    "图标": "icon",
    "光标": "cursor",
    "文件": "rcdata",
    "原始文件": "rcdata",
}
RESOURCE_KIND_DIRECTIVES: dict[str, str] = {
    "bitmap": "图片",
    "icon": "图标",
    "cursor": "光标",
    "rcdata": "文件",
}


@dataclass(slots=True)
class ProjectResource:
    """项目资源清单项；二进制内容始终保存在项目目录的独立文件中。"""

    id: str = field(default_factory=lambda: new_id("resource"))
    name: str = "新资源"
    kind: str = "rcdata"
    path: str = ""
    resource_id: str = ""
    remark: str = ""

    def to_dict(self) -> dict[str, str]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object) -> ProjectResource:
        if not isinstance(data, dict):
            raise TypeError("资源项必须是对象")
        return cls(
            id=str(data.get("id") or new_id("resource")),
            name=str(data.get("name", "新资源")),
            kind=str(data.get("kind", "rcdata")),
            path=str(data.get("path", "")),
            resource_id=str(data.get("resource_id", "")),
            remark=str(data.get("remark", "")),
        )

    def source_path(self, project_root: str | Path) -> Path:
        path = Path(self.path)
        return path.resolve() if path.is_absolute() else (Path(project_root) / path).resolve()

    @property
    def kind_name(self) -> str:
        return RESOURCE_KINDS.get(self.kind, self.kind)


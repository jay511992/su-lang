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

# 资源源码使用统一的“.资源”指令和中文类型字段。旧版按类别区分的
# 指令继续保留在解析映射中，便于打开历史项目。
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

RESOURCE_KIND_ALIASES: dict[str, str] = {
    **{key: key for key in RESOURCE_KINDS},
    **RESOURCE_DIRECTIVE_KINDS,
    **{label: key for key, label in RESOURCE_KINDS.items()},
}

_RESERVED_HASH_NAMES = frozenset({"嵌入C开始", "嵌入C结束"})


def resource_reference_names(resource: ProjectResource) -> tuple[str, ...]:
    """返回可在易代码中通过井号引用的资源名称和资源 ID。"""
    return tuple(dict.fromkeys(
        value for raw in (resource.name, resource.resource_id)
        if (value := str(raw).strip().removeprefix("#").strip())
        and value not in _RESERVED_HASH_NAMES
    ))


def normalize_resource_kind(value: str) -> str:
    """把源码或界面中的资源类型名称统一为内部类型键。"""
    normalized = str(value).strip()
    return RESOURCE_KIND_ALIASES.get(normalized, normalized)


@dataclass(slots=True)
class ProjectResource:
    """项目资源清单项；二进制内容始终保存在项目目录的独立文件中。"""

    id: str = field(default_factory=lambda: new_id("resource"))
    name: str = "新资源"
    kind: str = "rcdata"
    path: str = ""
    resource_id: str = ""
    remark: str = ""
    is_public: bool = False

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object) -> ProjectResource:
        if not isinstance(data, dict):
            raise TypeError("资源项必须是对象")
        public_value = data.get("is_public", False)
        if isinstance(public_value, str):
            public_value = public_value.strip().casefold() in {"1", "true", "yes", "是", "公开"}
        return cls(
            id=str(data.get("id") or new_id("resource")),
            name=str(data.get("name", "新资源")),
            kind=normalize_resource_kind(str(data.get("kind", "rcdata"))),
            path=str(data.get("path", "")),
            resource_id=str(data.get("resource_id", "")),
            is_public=bool(public_value),
            remark=str(data.get("remark", "")),
        )

    def source_path(self, project_root: str | Path) -> Path:
        path = Path(self.path)
        return path.resolve() if path.is_absolute() else (Path(project_root) / path).resolve()

    @property
    def kind_name(self) -> str:
        return RESOURCE_KINDS.get(self.kind, self.kind)


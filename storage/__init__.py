"""存储公开接口按需加载，最近项目列表无需导入解析器和整个模型。"""

from importlib import import_module
from typing import TYPE_CHECKING

from project_formats import MODULE_SUFFIX, PROJECT_SUFFIX, SOURCE_SUFFIX, is_module_path

if TYPE_CHECKING:
    from .manifest_store import ManifestStore
    from .paths import ProjectPaths
    from .project_store import ProjectStore
    from .recent_projects import RecentProjects
    from .source_file_store import SourceFileStore
    from .source_serializer import SourceSerializer

_MODULES = {"ManifestStore": "manifest_store", "ProjectPaths": "paths", "ProjectStore": "project_store",
            "RecentProjects": "recent_projects", "SourceFileStore": "source_file_store",
            "SourceSerializer": "source_serializer"}


def __getattr__(name: str):
    if name not in _MODULES:
        raise AttributeError(name)
    value = getattr(import_module(f"storage.{_MODULES[name]}"), name)
    globals()[name] = value
    return value

__all__ = [
    "MODULE_SUFFIX",
    "PROJECT_SUFFIX",
    "SOURCE_SUFFIX",
    "ManifestStore",
    "ProjectPaths",
    "ProjectStore",
    "RecentProjects",
    "SourceFileStore",
    "SourceSerializer",
    "is_module_path",
]

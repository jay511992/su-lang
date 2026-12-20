from __future__ import annotations

from pathlib import Path

from model.ast import Program
from project_formats import is_project_path, is_source_path, project_path
from services.recovery_service import RecoveryEdit, RecoveryService
from state.document import ProjectDocument
from storage.recovery_files import RecoveryFile
from storage.source_serializer import SourceSerializer


class ProjectService:
    """项目生命周期用例，供 UI 和未来非 Qt 前端复用。"""

    def __init__(self, recovery: RecoveryService | None = None, serializer: SourceSerializer | None = None):
        """初始化项目服务。

        参数：
            recovery: 可选的自动恢复服务。
            serializer: 可选的源码序列化器。
        """
        self.recovery = recovery or RecoveryService()
        self.serializer = serializer or SourceSerializer()

    def create(self, program: Program | None = None) -> ProjectDocument:
        """创建默认项目文档。

        参数：
            program: 可选的项目 AST；未提供时创建默认项目。
        返回：
            新的项目文档。
        """
        return ProjectDocument(program) if program is not None else ProjectDocument.create_default()

    def open(self, path: str | Path) -> ProjectDocument:
        """打开项目文件或项目源码。

        参数：
            path: 项目文件或源码文件路径。
        返回：
            已加载的项目文档。
        """
        source_path = Path(path).expanduser()
        if not source_path.exists():
            raise FileNotFoundError(f"找不到项目或源码文件：{source_path}")
        if source_path.is_dir():
            raise ValueError(f"项目路径不能是目录：{source_path}")
        if is_source_path(source_path):
            source_path = source_path.resolve()
            document = ProjectDocument(
                self.serializer.deserialize(source_path.read_text(encoding="utf-8"))
            )
            document.path = project_path(source_path)
            return document
        if not is_project_path(source_path):
            raise ValueError("请打开 .suproj 项目或 .su 源码。易语言工程请使用导入易项目。")
        return ProjectDocument.load(source_path.resolve())

    def save(
        self,
        document: ProjectDocument,
        path: str | Path | None = None,
    ) -> Path:
        """保存项目文档。

        参数：
            document: 待保存的项目文档。
            path: 可选的目标项目路径。
        返回：
            实际保存的项目路径。
        """
        return document.save(path)

    def autosave(self, document: ProjectDocument,
                 edits: tuple[RecoveryEdit, ...] = ()) -> Path | None:
        """保存项目恢复副本。"""
        return self.recovery.save(document, edits)

    def recover(self, document: ProjectDocument, selected: RecoveryFile | None = None) -> bool:
        """从恢复副本恢复项目文档。"""
        return self.recovery.recover(document, selected)

    def discard_recovery(self, document: ProjectDocument, selected: RecoveryFile | None = None) -> None:
        """删除项目恢复副本。"""
        self.recovery.discard(document, selected)

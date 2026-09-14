"""项目生命周期模块的保存失败、切换确认和主窗口集成测试。"""

from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from model.ast import Program
from services.project_service import ProjectService
from ui.project_lifecycle import ProjectLifecycleMixin


class _EmptyTabs:
    """提供无打开页面的最小标签容器。"""

    @staticmethod
    def count() -> int:
        return 0

    @staticmethod
    def widget(_index):
        return None


class _LifecycleHost(ProjectLifecycleMixin):
    """仅承载保存确认逻辑的轻量宿主。"""

    def __init__(self):
        self.project_service = ProjectService()
        self._startup_document = self.project_service.create(Program(name=""))
        self.document = self.project_service.create()
        self.document.dirty = True
        self.current_file: Path | None = Path("现有.suproj")
        self.code_tabs = _EmptyTabs()
        self.saved = False
        self.saved_as = False

    @property
    def has_open_project(self) -> bool:
        return True

    def _save_to(self, _path: Path, *, validate: bool = True) -> bool:
        self.saved = True
        return False

    def save_as_project(self) -> bool:
        self.saved_as = True
        return False

    def sync_all_pages(self, *, validate: bool = True) -> None:
        return None


def test_confirm_save_failure_blocks_project_switch(monkeypatch):
    """验证用户选择保存但保存失败时不能继续切换项目。"""
    host = _LifecycleHost()
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Save,
    )

    assert host._confirm_discard_or_save() is False
    assert host.saved is True


def test_unsaved_project_requires_save_as_before_switch(monkeypatch):
    """验证无路径项目不能用不存在的恢复文件伪装成已保存。"""
    host = _LifecycleHost()
    host.current_file = None
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Save,
    )

    assert host._confirm_discard_or_save() is False
    assert host.saved_as is True


def test_close_save_failure_blocks_window_exit():
    """验证关闭前保存失败会传递失败状态。"""
    host = _LifecycleHost()

    assert host._save_on_close() is False
    assert host.saved is True


@pytest.mark.ui
def test_main_window_save_reports_failure_and_keeps_dirty_document(qtbot, tmp_path, monkeypatch):
    """验证真实主窗口保存错误不会把页面或文档误标为已保存。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create()
    window._activate_project_document(document)
    document.dirty = True
    messages: list[str] = []
    monkeypatch.setattr(document, "save", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("磁盘失败")))
    monkeypatch.setattr(QMessageBox, "critical", lambda _parent, _title, message: messages.append(str(message)))

    assert window._save_to(tmp_path / "失败.suproj") is False
    assert document.dirty is True
    assert window.current_file is None
    assert messages == ["磁盘失败"]

    document.dirty = False

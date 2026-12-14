"""新建项目对话框：目标目录已存在时保持窗口并显示原因。"""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFileDialog

from ui.project_template_dialog import ProjectTemplateDialog


class _Settings:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def value(self, key: str, default=None):
        return self.values.get(key, default)

    def setValue(self, key: str, value) -> None:  # noqa: N802 - QSettings 接口
        self.values[key] = str(value)

    def sync(self) -> None:
        pass


def _select_template(dialog: ProjectTemplateDialog, template_id: str) -> None:
    for index in range(dialog.template_list.count()):
        item = dialog.template_list.item(index)
        if item.data(Qt.ItemDataRole.UserRole) == template_id:
            dialog.template_list.setCurrentItem(item)
            return
    raise AssertionError(f"模板不存在：{template_id}")


def _make_dialog(qtbot, monkeypatch, tmp_path: Path) -> ProjectTemplateDialog:
    monkeypatch.setattr(
        "ui.project_template_dialog.create_user_settings",
        lambda: _Settings(),
    )
    dialog = ProjectTemplateDialog()
    qtbot.addWidget(dialog)
    _select_template(dialog, "console")
    dialog.name_edit.setText("示例项目")
    dialog.location_edit.setText(str(tmp_path))
    return dialog


def test_non_empty_target_keeps_dialog_open(qtbot, monkeypatch, tmp_path: Path) -> None:
    target = tmp_path / "示例项目"
    target.mkdir()
    (target / "旧文件.txt").write_text("keep", encoding="utf-8")
    dialog = _make_dialog(qtbot, monkeypatch, tmp_path)
    try:
        dialog.accept()
        assert dialog.result() != QDialog.DialogCode.Accepted
        assert "目标文件夹已存在且不为空" in dialog.error_label.text()
    finally:
        dialog.deleteLater()


def test_existing_project_file_keeps_dialog_open(qtbot, monkeypatch, tmp_path: Path) -> None:
    target = tmp_path / "示例项目"
    target.mkdir()
    (target / "示例项目.suproj").write_text("{}", encoding="utf-8")
    dialog = _make_dialog(qtbot, monkeypatch, tmp_path)
    try:
        dialog.accept()
        assert dialog.result() != QDialog.DialogCode.Accepted
        assert "项目已存在，未覆盖" in dialog.error_label.text()
    finally:
        dialog.deleteLater()


def test_empty_existing_target_can_be_used(qtbot, monkeypatch, tmp_path: Path) -> None:
    (tmp_path / "示例项目").mkdir()
    dialog = _make_dialog(qtbot, monkeypatch, tmp_path)
    try:
        dialog.accept()
        assert dialog.result() == QDialog.DialogCode.Accepted
    finally:
        dialog.deleteLater()


def test_browsing_existing_folder_does_not_close_dialog(
    qtbot, monkeypatch, tmp_path: Path,
) -> None:
    existing = tmp_path / "已存在目录"
    existing.mkdir()
    dialog = _make_dialog(qtbot, monkeypatch, tmp_path)
    monkeypatch.setattr(
        QFileDialog,
        "getExistingDirectory",
        staticmethod(lambda *args, **kwargs: str(existing)),
    )
    try:
        dialog.show()
        dialog._browse_location()
        assert dialog.result() != QDialog.DialogCode.Accepted
        assert dialog.location_edit.text() == str(existing)
    finally:
        dialog.deleteLater()

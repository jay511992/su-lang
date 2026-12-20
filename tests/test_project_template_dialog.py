"""新建项目对话框：目标目录已存在时保持窗口并显示原因。"""

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QSpinBox

from ui.project_template_dialog import ProjectTemplateDialog


class _Settings:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def value(self, key: str, default=None):
        return self.values.get(key, default)

    def setValue(self, key: str, value) -> None:  # QSettings 接口命名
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
    assert dialog.template_list.currentItem().data(Qt.ItemDataRole.UserRole) == "window_win32"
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


@pytest.mark.parametrize("template", ["window", "window_win32"])
def test_window_size_from_template_survives_reopen(qtbot, monkeypatch, tmp_path, template):
    import json
    from unittest.mock import Mock

    from model import project_templates
    from services.project_service import ProjectService
    from ui import project_lifecycle

    monkeypatch.setattr(project_templates, "TEMPLATE_DIRECTORY", tmp_path / "templates")
    directory = project_templates.ensure_template_directory()
    path = directory / f"{template}.json"
    data = json.loads(path.read_text(encoding="utf8"))
    assert (data["window_width"], data["window_height"]) == (960, 640)
    data.update(window_width=1280, window_height=720)
    path.write_text(json.dumps(data), encoding="utf8")
    form = project_templates.create_project(template).forms[0]
    assert (form.width, form.height) == (1280, 720)
    dialog = _make_dialog(qtbot, monkeypatch, tmp_path)
    dialog.show()
    _select_template(dialog, template)
    project_templates.validate_project_name(dialog.name_edit.text())
    assert not dialog.findChildren(QSpinBox)
    dialog.name_edit.setText("窗口测试")
    monkeypatch.setattr(dialog, "exec", lambda: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(project_lifecycle, "ProjectTemplateDialog", lambda _parent: dialog)
    monkeypatch.setattr(project_lifecycle, "initialize_default_support_libraries", lambda p, _registry: (p, []))
    host = Mock(project_service=ProjectService())
    host._execution_active.return_value = False
    assert project_lifecycle.ProjectLifecycleMixin.new_project_from_template(host)
    loaded = host.project_service.open(tmp_path / "窗口测试" / "窗口测试.suproj")
    assert (loaded.program.forms[0].width, loaded.program.forms[0].height) == (1280, 720)
    assert json.loads(path.read_text(encoding="utf8")) == data


def test_window_template_invalid_dimensions_fall_back(monkeypatch, tmp_path):
    import json

    from model import project_templates

    monkeypatch.setattr(project_templates, "TEMPLATE_DIRECTORY", tmp_path)
    path = project_templates.ensure_template_directory() / "window.json"
    data = json.loads(path.read_text(encoding="utf8"))
    for width, height in [(239, 720), (1280, 159), (10001, 720), (1280, True), (1280, 500.5)]:
        data.update(window_width=width, window_height=height)
        path.write_text(json.dumps(data), encoding="utf8")
        form = project_templates.create_project("window").forms[0]
        assert (form.width, form.height) == (960, 640)

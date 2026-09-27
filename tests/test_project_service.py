"""项目服务的路径和格式边界回归。"""

import pytest

from services.project_service import ProjectService
from state.document import ProjectDocument


def test_open_source_assigns_project_path(tmp_path):
    source = tmp_path / "demo.su"
    source.write_text(ProjectDocument.create_default().read_source(), encoding="utf-8")

    document = ProjectService().open(source)

    assert document.path == (tmp_path / "demo.suproj").resolve()
    assert document.program.code_files


@pytest.mark.parametrize("name, message", [
    ("missing.suproj", "找不到项目或源码文件"),
    ("notes.txt", "仅支持"),
])
def test_open_rejects_missing_or_unsupported_paths(tmp_path, name, message):
    path = tmp_path / name
    if path.suffix == ".txt":
        path.write_text("不是项目", encoding="utf-8")

    with pytest.raises((FileNotFoundError, ValueError), match=message):
        ProjectService().open(path)


def test_open_rejects_directory(tmp_path):
    with pytest.raises(ValueError, match="不能是目录"):
        ProjectService().open(tmp_path)

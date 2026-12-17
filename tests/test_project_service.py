"""项目服务的路径和格式边界回归。"""

import json

import pytest

from services.project_service import ProjectService
from state.document import ProjectDocument


def test_open_source_assigns_project_path(tmp_path):
    source = tmp_path / "demo.su"
    source.write_text(ProjectDocument.create_default().read_source(), encoding="utf-8")

    document = ProjectService().open(source)

    assert document.path == (tmp_path / "demo.suproj").resolve()
    assert document.program.code_files


def test_open_rejects_pseudo_cpp_source_format(tmp_path):
    source = tmp_path / "old.su"
    source.write_text("// SuLang source v1\nnamespace Old {}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="当前源码格式为易源码"):
        ProjectService().open(source)


@pytest.mark.parametrize("name, message", [
    ("missing.suproj", "找不到项目或源码文件"),
    ("notes.txt", "请打开 .suproj"),
    ("old.eproj", "请打开 .suproj"),
    ("import.e", "导入易项目"),
])
def test_open_rejects_missing_or_unsupported_paths(tmp_path, name, message):
    path = tmp_path / name
    if not name.startswith("missing"):
        path.write_text("不是项目", encoding="utf-8")

    with pytest.raises((FileNotFoundError, ValueError), match=message):
        ProjectService().open(path)


def test_open_rejects_directory(tmp_path):
    with pytest.raises(ValueError, match="不能是目录"):
        ProjectService().open(tmp_path)


def test_project_open_and_autosave_use_distinct_formats(tmp_path):
    document = ProjectDocument.create_default()
    project = document.save(tmp_path / "demo.suproj")
    document.program.name = "草稿"
    document.dirty = True
    draft = document.autosave()
    assert draft is not None
    old_project = tmp_path / "old.suproj"
    old_project.write_bytes(draft.read_bytes())
    with pytest.raises(ValueError, match="项目清单版本"):
        ProjectService().open(old_project)

    loaded = ProjectService().open(project)
    assert loaded.has_autosave()
    assert loaded.load_autosave() and loaded.program.name == "草稿"

    payload = json.loads(project.read_text(encoding="utf-8"))
    path = payload["code_files"][0]["relative_path"]
    payload["code_files"][0]["relative_path"] = "main.e"
    old_project.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="代码文件必须使用 .su"):
        ProjectService().open(old_project)

    payload["code_files"][0]["relative_path"] = path
    payload["assemblies"] = payload.pop("source_index")
    old_project.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="source_index"):
        ProjectService().open(old_project)

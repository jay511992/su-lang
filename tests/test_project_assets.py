"""项目资源复制：图片/资源文件统一落到 resources 并保存相对路径。"""

from __future__ import annotations

from storage.project_assets import copy_into_resources, relative_resource_path


def test_copy_into_resources_copies_file_into_project(tmp_path) -> None:
    source = tmp_path / "外部" / "logo.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"png")
    project_root = tmp_path / "项目"
    project_root.mkdir()

    target = copy_into_resources(source, project_root)

    assert target == project_root / "resources" / "logo.png"
    assert target.read_bytes() == b"png"
    assert relative_resource_path(target, project_root) == "resources/logo.png"


def test_copy_into_resources_renames_on_name_conflict(tmp_path) -> None:
    project_root = tmp_path / "项目"
    project_root.mkdir()
    first = tmp_path / "一" / "logo.png"
    second = tmp_path / "二" / "logo.png"
    for path, payload in ((first, b"first"), (second, b"second")):
        path.parent.mkdir(parents=True)
        path.write_bytes(payload)

    assert copy_into_resources(first, project_root).name == "logo.png"
    assert copy_into_resources(second, project_root).name == "logo_2.png"
    assert (project_root / "resources" / "logo.png").read_bytes() == b"first"
    assert (project_root / "resources" / "logo_2.png").read_bytes() == b"second"


def test_copy_into_resources_reuses_file_already_inside_project(tmp_path) -> None:
    project_root = tmp_path / "项目"
    resource = project_root / "resources" / "logo.png"
    resource.parent.mkdir(parents=True)
    resource.write_bytes(b"png")
    before = resource.stat().st_mtime_ns

    target = copy_into_resources(resource, project_root)

    assert target == resource
    assert resource.stat().st_mtime_ns == before, "重复选择同一张图片不应再复制一份"
    assert not (project_root / "resources" / "logo_2.png").exists()

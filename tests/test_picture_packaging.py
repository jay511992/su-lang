"""图片框图片的嵌入口径：图片编入 EXE 的 SUIMAGE 资源，不复制到 EXE 旁边。"""

from __future__ import annotations

import re
from pathlib import Path

from compiler.picture_assets import (
    materialize_picture_resources,
    picture_resource_expression,
    picture_resource_files,
)
from model.ast import Program
from model.project_templates import create_project
from model.window_form import WindowComponent


def _program_with_picture(image: str) -> Program:
    program = create_project("window", "图片嵌入测试")
    program.forms[0].components = [
        WindowComponent(id="pic1", kind="picture", name="图片框1", text="图片", properties={"image": image})
    ]
    return program


def test_expression_is_none_when_image_missing(tmp_path: Path) -> None:
    """图片文件不在时不给资源引用，生成器回落到原属性值。"""
    assert picture_resource_expression("resources/gone.png", tmp_path) is None
    assert picture_resource_expression("", tmp_path) is None
    assert picture_resource_expression("resources/相对路径.png", None) is None


def test_resource_name_is_stable_and_ascii(tmp_path: Path) -> None:
    project_root = tmp_path / "项目"
    (project_root / "resources").mkdir(parents=True)
    (project_root / "resources" / "标记.png").write_bytes(b"png")

    first = picture_resource_expression("resources/标记.png", project_root)
    second = picture_resource_expression("resources/标记.png", project_root)

    assert first == second, "同一张图片每次生成的资源名必须一致"
    assert first is not None
    assert re.fullmatch(r"res='SU_PIC_[0-9A-F]{10}' restype='SUIMAGE'", first), first


def test_picture_resource_files_dedupes_and_skips_missing(tmp_path: Path) -> None:
    project_root = tmp_path / "项目"
    (project_root / "resources").mkdir(parents=True)
    (project_root / "resources" / "mark.png").write_bytes(b"png")
    program = _program_with_picture("resources/mark.png")
    program.forms[0].components.append(
        WindowComponent(id="pic2", kind="picture", name="图片框2", text="图片", properties={"image": "resources/mark.png"})
    )
    program.forms[0].components.append(
        WindowComponent(id="pic3", kind="picture", name="图片框3", text="图片", properties={"image": "resources/gone.png"})
    )

    files = picture_resource_files(program, project_root)

    assert len(files) == 1, "同一张图片应只编入一条资源"
    source, relative, name = files[0]
    assert source == project_root / "resources" / "mark.png"
    assert relative == f"images/{name.lower()}.png"


def test_materialize_copies_image_into_generated_directory(tmp_path: Path) -> None:
    project_root = tmp_path / "项目"
    (project_root / "resources").mkdir(parents=True)
    (project_root / "resources" / "mark.png").write_bytes(b"png")
    program = _program_with_picture("resources/mark.png")
    target_root = tmp_path / "gen"

    written = materialize_picture_resources(program, project_root, target_root)

    assert [path.relative_to(target_root).as_posix() for path in written] == [
        f"images/{picture_resource_files(program, project_root)[0][2].lower()}.png"
    ]
    assert written[0].read_bytes() == b"png"


def test_materialize_is_idempotent(tmp_path: Path) -> None:
    project_root = tmp_path / "项目"
    (project_root / "resources").mkdir(parents=True)
    (project_root / "resources" / "mark.png").write_bytes(b"png")
    program = _program_with_picture("resources/mark.png")
    target_root = tmp_path / "gen"

    first = materialize_picture_resources(program, project_root, target_root)
    second = materialize_picture_resources(program, project_root, target_root)

    assert first == second
    assert len(list((target_root / "images").iterdir())) == 1, "重复生成不应堆积图片副本"

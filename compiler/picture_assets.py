"""窗体图片资源：编入 EXE 资源，而不是复制到 EXE 旁边。

项目里的「图片」属性存相对项目根的 posix 路径（``resources/logo.png``），
构建时把文件复制进生成目录，并写进 ``rc.exe`` 的自定义资源类型（``SUIMAGE``）；
生成代码里的 ``bkimage`` 用 ``res='SU_PIC_<摘要>' restype='SUIMAGE'`` 引用它。
单文件 EXE 拷到任何机器都能显示图片，不再依赖旁边的 ``resources`` 目录。

``rc.exe`` 的资源名与类型最终由 duilib 以字符串交给 ``FindResource``，所以资源名
统一是大写 ASCII，类型名固定为 ``SUIMAGE``。
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from model.ast import Program

PICTURE_PROPERTIES = {
    "picture": ("image",),
    "image_button": ("image", "hot_image", "pushed_image", "disabled_image"),
}
# EXE 内资源的类型名：必须与 .rc 里写的类型字符串完全一致。
PICTURE_RESOURCE_TYPE = "SUIMAGE"
# 图片在生成目录/编译工作区中的落地目录（纯 ASCII，rc.exe 直接引用）。
PICTURE_RESOURCE_DIR = "images"
# rc.exe 能安全读取的扩展名；其他后缀统一写成 .bin（内容仍交给 stbi 解码）。
_RC_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".bmp", ".gif", ".ico"})


def picture_source_path(value: object, project_root: str | Path | None) -> Path | None:
    """把组件里的图片属性解析成磁盘文件；没有项目根时无法解析相对路径。"""
    raw = str(value or "").strip()
    if not raw:
        return None
    candidate = Path(raw)
    if not candidate.is_absolute():
        if project_root is None:
            return None
        candidate = Path(project_root) / candidate
    return candidate if candidate.is_file() else None


def picture_resource_name(value: object, project_root: str | Path | None) -> str:
    """图片的资源名：按文件绝对路径取摘要，同一图片每次生成结果一致。"""
    source = picture_source_path(value, project_root)
    if source is None:
        raise ValueError(f"图片文件不存在：{value}")
    digest = hashlib.sha1(source.resolve().as_posix().encode("utf-8")).hexdigest()
    return f"SU_PIC_{digest[:10].upper()}"


def picture_resource_expression(value: object, project_root: str | Path | None) -> str | None:
    """生成代码里的 ``bkimage`` 值；图片缺失时返回 ``None`` 交给调用方兜底。"""
    try:
        name = picture_resource_name(value, project_root)
    except ValueError:
        return None
    return f"res='{name}' restype='{PICTURE_RESOURCE_TYPE}'"


def _resource_target(source: Path, name: str) -> str:
    suffix = source.suffix.lower()
    if suffix not in _RC_SUFFIXES:
        suffix = ".bin"
    return f"{PICTURE_RESOURCE_DIR}/{name.lower()}{suffix}"


def picture_resource_files(
    program: Program,
    project_root: str | Path | None,
) -> list[tuple[Path, str, str]]:
    """收集图片框和图形按钮引用的图片：``(源文件, 生成目录内相对路径, 资源名)``。

    同一张图片被多个图片框引用时只保留一条；文件不存在的条目直接跳过。
    """
    entries: dict[str, tuple[Path, str, str]] = {}
    for form in program.forms:
        for component in form.components:
            for key in PICTURE_PROPERTIES.get(component.kind, ()):
                value = component.properties.get(key, "")
                source = picture_source_path(value, project_root)
                if source is None:
                    continue
                name = picture_resource_name(value, project_root)
                if name not in entries:
                    entries[name] = (source, _resource_target(source, name), name)
    return [entries[name] for name in sorted(entries)]


def materialize_picture_resources(
    program: Program,
    project_root: str | Path | None,
    target_root: str | Path,
) -> list[Path]:
    """把图片复制到生成目录，供 ``rc.exe`` 用相对路径编入 EXE；返回落地文件。"""
    root = Path(target_root)
    written: list[Path] = []
    for source, relative, _name in picture_resource_files(program, project_root):
        target = root / Path(relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.is_file() or target.stat().st_size != source.stat().st_size \
                or target.stat().st_mtime_ns != source.stat().st_mtime_ns:
            shutil.copy2(source, target)
        written.append(target)
    return written

"""项目内资源文件：把外部文件复制进项目 ``resources`` 目录并给出相对路径。

图片框的「图片」、资源编辑器的资源路径都存成相对项目根的 posix 路径
（``resources/logo.png``），项目整体移动后仍然能定位文件。生成器和设计器
加载时再用 ``model.window_form.resolve_component_image_path`` 换回绝对路径。
"""

from __future__ import annotations

import shutil
from pathlib import Path

# 图片框「浏览…」对话框的过滤器；与 duilib 实际能解码的格式一致。
IMAGE_FILE_FILTER = (
    "图片文件 (*.png *.jpg *.jpeg *.bmp *.gif *.ico);;所有文件 (*.*)"
)
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".bmp", ".gif", ".ico"})


def copy_into_resources(source: Path, project_root: Path) -> Path:
    """把 ``source`` 复制到 ``project_root/resources``，重名时追加 ``_2``、``_3``。

    返回项目内的目标路径；``source`` 已经在 resources 目录里时直接返回原文件，
    避免用户重复选择同一张图片时多出一份副本。
    """
    resource_dir = project_root / "resources"
    resource_dir.mkdir(parents=True, exist_ok=True)
    source = source.resolve()
    target = resource_dir / source.name
    counter = 2
    while target.exists() and target.resolve() != source:
        target = resource_dir / f"{source.stem}_{counter}{source.suffix}"
        counter += 1
    if target.resolve() != source:
        shutil.copy2(source, target)
    return target


def relative_resource_path(target: Path, project_root: Path) -> str:
    """返回写入项目文件的相对路径（统一用 ``/``，跨平台可移植）。"""
    return target.resolve().relative_to(project_root.resolve()).as_posix()

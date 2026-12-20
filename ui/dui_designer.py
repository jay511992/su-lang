"""DUI 设计宿主的场景和布局适配器。"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from compiler.designer_scene import HOST_NAME, encode_layout, encode_scene, native_components
from compiler.environment import ide_tools_root
from ui.designer_backend import DesignerBackend

if TYPE_CHECKING:
    from ui.form_designer import FormCanvas

HOST = ide_tools_root() / HOST_NAME


class DuiDesigner(DesignerBackend):
    scene_encoder = staticmethod(encode_scene)
    layout_encoder = staticmethod(encode_layout)
    select_components = staticmethod(native_components)

    @property
    def host(self):
        return HOST


def attach_designer(canvas: FormCanvas) -> DuiDesigner | None:
    if sys.platform == "win32" and HOST.is_file():
        return DuiDesigner(canvas)
    return None

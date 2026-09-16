"""解决方案树代码文件操作入口测试。"""

from __future__ import annotations

import pytest

from model.ast import Program
from ui.panels import ProjectPanel


@pytest.mark.ui
def test_code_file_context_menu_exposes_move_action(qtbot):
    """代码文件右键菜单必须提供已接入文档事务的目录移动入口。"""
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    program = Program.create_default()
    panel.refresh(program)
    code_file = program.code_files[0]
    item = panel._nodes[("code_file", code_file.id)]

    menu = panel.build_context_menu(item)

    assert "move_code_file" in [action.data() for action in menu.actions()]

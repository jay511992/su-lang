"""易语言风格项目树分类、程序集导航与代码文件定位别名测试。"""

from __future__ import annotations

from model.ast import Assembly, CodeFile, Constant, ModuleReference, Program, Subroutine
from ui.panels import NODE_ROLE, ProjectPanel
from ui.solution_tree import build_modern_solution_tree


def _program() -> Program:
    main = Assembly(name="主程序集", subroutines=[Subroutine(name="启动")])
    helper = Assembly(name="工具类", is_class=True, subroutines=[Subroutine(name="执行")])
    return Program(
        name="分类示例",
        assemblies=[main, helper],
        code_files=[
            CodeFile(name="主程序", relative_path="程序/主程序.su", assembly_ids=[main.id]),
            CodeFile(name="工具类", relative_path="类/工具类.su", assembly_ids=[helper.id]),
        ],
    )


def test_project_categories_follow_e_language_layout() -> None:
    program = _program()
    root = build_modern_solution_tree(program)
    assert [(item.label, item.kind) for item in root.children] == [
        ("窗口", "windows_root"),
        ("程序集", "assemblies_root"),
        ("类模块", "classes_root"),
        ("自定义数据类型", "types_root"),
        ("全局变量", "global_variables_root"),
        ("DLL命令", "dll_commands_root"),
        ("常量表", "constants_root"),
        ("资源表", "resources_root"),
        ("模块", "modules_root"),
        ("支持库", "support_libraries_root"),
        ("C++依赖", "native_dependencies_root"),
    ]

    assemblies, classes = root.children[1], root.children[2]
    assert [item.label for item in assemblies.children] == ["主程序集"]
    assert [item.label for item in assemblies.children[0].children] == ["启动"]
    assert assemblies.children[0].kind == "assembly"
    assert assemblies.children[0].node_id == program.assemblies[0].id
    assert [item.label for item in classes.children] == ["工具类"]
    assert [item.label for item in classes.children[0].children] == ["执行"]
    assert "程序/主程序.su" in assemblies.children[0].tooltip


def test_constants_table_does_not_expand_constant_nodes() -> None:
    program = _program()
    program.constants = [
        Constant(name="最大数量", value="100", is_public=True, remark="数组上限"),
        Constant(name="内部标记", value="1"),
    ]

    root = build_modern_solution_tree(program)
    constants = next(item for item in root.children if item.kind == "constants_root")

    assert constants.label == "常量表"
    assert constants.children == []
    assert "点击查看常量列表" in constants.tooltip


def test_invalid_constant_draft_blocks_tab_close(qtbot, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from ui.constant_table_page import ConstantTablePage
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document = window.project_service.create(_program())
    page = window._open_constant_table()
    index = window.code_tabs.indexOf(page)
    monkeypatch.setattr(ConstantTablePage, "has_pending", property(lambda self: True))
    monkeypatch.setattr(page.table, "submit", lambda: False)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))
    window.close_code_tab(index)
    assert warnings and window.code_tabs.widget(index) is page


def test_dll_node_opens_compact_code_tab_with_declarations(qtbot):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QTabBar

    from ui.dll_declaration_page import DllDeclarationPage
    from ui.main_window import MainWindow

    program = _program()
    program.metadata.update(
        dll_commands=[
            {"name": "取时间", "library": "kernel32.dll", "function": "GetTickCount", "is_public": True},
            {"name": "读数据", "parameters": [{"name": "缓冲区", "type": "字节型", "by_ref": True, "is_array": True}]},
            {"name": "模块命令"},
        ],
        module_dll_names={"模块": ["模块命令"]},
    )
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document = window.project_service.create(program)
    window.refresh_project_tree()
    window.show()
    node = window.project_panel._nodes["dll_commands_root", program.id]
    window.project_tree.setCurrentItem(node)
    tabs = window.code_tabs
    page = tabs.currentWidget()
    assert isinstance(page, DllDeclarationPage)
    assert window.editor_stack.currentWidget() is tabs
    first, second = page.blocks.values()
    commands = first.commands.model()
    assert commands.rowCount() == second.commands.model().rowCount() == 1
    assert first.parameters is None
    assert commands.index(0, 3).data() == "GetTickCount"
    assert commands.index(0, 4).data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
    params = second.parameters.model()
    assert [params.index(0, i).data() for i in range(2)] == ["缓冲区", "字节型"]
    assert params.index(0, 2).data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
    assert params.index(0, 3).data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked

    window.open_code_file(program.code_files[1].id)
    class_index = tabs.currentIndex()
    assert tabs.tabBar().tabData(class_index) == "class"
    window.open_dll_declarations()
    assert tabs.currentWidget() is page
    index = tabs.currentIndex()
    bar = tabs.tabBar()
    assert not tabs.tabIcon(index).isNull()
    assert tabs.tabIcon(index).cacheKey() != tabs.tabIcon(class_index).cacheKey()
    assert bar.tabRect(index).height() < window.project_panel.tabs.tabBar().tabRect(0).height()
    window._capture_workspace_session()
    assert program.metadata["workspace_session"]["active"]["kind"] == "dll_commands"
    button = bar.tabButton(index, QTabBar.ButtonPosition.RightSide)
    assert button is not None
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    assert tabs.indexOf(page) == -1


def test_declaration_tables_open_context_menus_and_paint_bottom_border(qtbot, monkeypatch):
    from PySide6.QtCore import QMimeData, QPoint
    from PySide6.QtGui import QColor, QContextMenuEvent
    from PySide6.QtWidgets import QApplication

    from ui.main_window import MainWindow
    from ui.table_view import StructureTableView

    program = _program()
    program.metadata["dll_commands"] = [
        {"name": "命令", "parameters": [{"name": "数值", "type": "整数型"}]},
        {"name": "无参命令"},
    ]
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document = window.project_service.create(program)
    window.refresh_project_tree()
    window.show()
    clipboard = QMimeData()
    monkeypatch.setattr(QApplication, "clipboard", lambda: clipboard)
    dll_node = window.project_panel._nodes["dll_commands_root", program.id]
    monkeypatch.setattr(window, "_save_on_close", lambda: True)
    dll_menu = window.project_panel.build_context_menu(dll_node)
    assert [action.text() for action in dll_menu.actions()][:2] == ["打开 DLL 命令表", "新建 DLL 命令"]
    dll_menu.actions()[0].trigger()
    page = window.code_tabs.currentWidget()
    first, second = page.blocks.values()
    qtbot.waitUntil(lambda: first.parameters.isVisible())

    captured = []
    monkeypatch.setattr(StructureTableView, "show_context_menu", lambda table, pos: captured.append(
        table.build_context_menu(table.viewport().mapFromGlobal(pos))
    ))

    def right_click(widget):
        count = len(captured)
        position = QPoint(5, 5)
        QApplication.sendEvent(widget, QContextMenuEvent(
            QContextMenuEvent.Reason.Mouse, position, widget.mapToGlobal(position)
        ))
        assert len(captured) == count + 1
        return captured[-1]

    for table, label in ((first.commands, "新建 DLL 命令"), (first.parameters, "新建参数")):
        for target in (table.viewport(), table.horizontalHeader().viewport()):
            actions = right_click(target).actions()
            assert label in actions[0].text() and actions[0].isEnabled()
            assert any("删除行" in action.text() and action.isEnabled() for action in actions)
        assert table.height() <= table.horizontalHeader().height() + table.model().rowCount() * table.rowHeight(0) + 2
    assert first.parameters.grab().toImage().pixelColor(5, first.parameters.height() - 1) == QColor(window.editor_settings.table_grid)
    assert first.parameters.y() == first.commands.geometry().bottom() + 1
    assert first.parameters.width() == first.commands.width()
    assert second.y() == first.geometry().bottom() + 1 + page.content_layout.spacing()
    assert second.parameters is None
    point = second.commands.visualRect(second.commands.model().index(0, 0)).center()
    menu = second.commands.build_context_menu(point)
    next(action for action in menu.actions() if "复制" in action.text()).trigger()
    assert QApplication.clipboard().text().startswith(".DLL命令 无参命令,")
    assert first.parameters.isVisible()

    constant_node = window.project_panel._nodes["constants_root", program.id]
    constant_menu = window.project_panel.build_context_menu(constant_node)
    assert [action.text() for action in constant_menu.actions()][:2] == ["打开常量表", "新建常量"]
    constant_menu.actions()[0].trigger()
    constants = window.current_constant_page()
    assert constants is not None
    assert constants.layout().itemAt(1).spacerItem() is not None
    assert constants.table.y() == constants.layout().contentsMargins().top()
    menu = right_click(constants)
    next(action for action in menu.actions() if "新建常量" in action.text()).trigger()
    assert constants.model.rowCount() == 1
    cell = constants.table.cell_delegate.active_editor
    assert cell is not None
    assert any("新建常量" in action.text() for action in right_click(cell).actions())


def test_dll_context_actions_edit_save_and_restore_declarations(qtbot, tmp_path, monkeypatch):
    from PySide6.QtCore import QMimeData, QPoint, Qt
    from PySide6.QtWidgets import QApplication

    from state.document import ProjectDocument
    from ui.main_window import MainWindow

    def action(table, label, index=None):
        position = table.visualRect(index).center() if index is not None else QPoint(-1, -1)
        return next(item for item in table.build_context_menu(position).actions() if label in item.text())

    program = _program()
    module_command = {"name": "模块命令", "parameters": [{"name": "模块参数"}]}
    program.metadata.update(dll_commands=[module_command], module_dll_names={"模块": ["模块命令"]})
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document = window.project_service.create(program)
    window.refresh_project_tree()
    window.show()
    # 测试剪贴板数据往返，避免 Windows 剪贴板被其他进程临时占用。
    clipboard = QMimeData()
    monkeypatch.setattr(QApplication, "clipboard", lambda: clipboard)
    page = window.open_dll_declarations()
    empty = page.active_table()
    assert empty.model().rowCount() == 0
    assert not any("新建参数" in a.text() for a in empty.build_context_menu(QPoint()).actions())
    assert action(empty, "新建 DLL 命令").isEnabled()

    dll_node = window.project_panel._nodes["dll_commands_root", program.id]
    menu = window.project_panel.build_context_menu(dll_node)
    next(item for item in menu.actions() if "新建 DLL 命令" in item.text()).trigger()
    block = next(iter(page.blocks.values()))
    commands = block.commands.model()
    assert commands.rowCount() == 1
    editor = block.commands.cell_delegate.active_editor
    assert editor is not None
    editor.setText("测试命令")
    assert block.commands.submit()
    assert not commands.setData(commands.index(0, 0), "模块命令")
    assert commands.setData(commands.index(0, 2), "kernel32.dll")
    assert commands.setData(commands.index(0, 3), "GetTickCount")
    assert commands.setData(commands.index(0, 4), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)

    action(block.commands, "新建参数").trigger()
    parameters = block.parameters.model()
    editor = block.parameters.cell_delegate.active_editor
    assert editor is not None
    editor.setText("长度")
    qtbot.keyClick(editor, Qt.Key.Key_Return)
    assert parameters.rowCount() == 2
    assert parameters.index(0, 0).data() == "长度"
    block.parameters.cell_delegate.cancel()
    action(block.parameters, "删除行", parameters.index(1, 0)).trigger()
    assert parameters.rowCount() == 1
    assert parameters.setData(parameters.index(0, 2), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    action(block.parameters, "编辑当前行", parameters.index(0, 4)).trigger()
    editor = block.parameters.cell_delegate.active_editor
    assert editor is not None
    editor.setText("尚未失焦的备注")
    assert page.has_pending

    path = tmp_path / "DLL.suproj"
    assert window._save_to(path)
    saved = ProjectDocument.load(path).program.metadata["dll_commands"]
    assert saved[0] == module_command
    assert saved[1]["name"] == "测试命令"
    assert saved[1]["is_public"] is True
    assert saved[1]["parameters"][0]["by_ref"] is True
    assert saved[1]["parameters"][0]["remark"] == "尚未失焦的备注"
    assert not page.has_pending

    with monkeypatch.context() as blocked:
        blocked.setattr(QMimeData, "setText", lambda *_args: None)
        action(block.commands, "剪切", commands.index(0, 0)).trigger()
        assert commands.rowCount() == parameters.rowCount() == 1
    action(block.commands, "剪切", commands.index(0, 0)).trigger()
    assert page.active_table().model().rowCount() == 0
    assert window.document.program.metadata["dll_commands"] == [module_command]
    window.undo_current()
    restored_block = next(iter(page.blocks.values()))
    assert restored_block.commands.model().rowCount() == restored_block.parameters.model().rowCount() == 1
    window.redo_current()
    assert page.active_table().model().rowCount() == 0
    action(page.active_table(), "粘贴").trigger()
    pasted = next(iter(page.blocks.values()))
    assert pasted.commands.model().rowCount() == pasted.parameters.model().rowCount() == 1
    restored = window.document.program.metadata["dll_commands"][1]
    assert restored["name"] == saved[1]["name"]
    assert restored["parameters"][0]["remark"] == saved[1]["parameters"][0]["remark"]


def test_generated_dll_bridges_use_current_declarations():
    from compiler.cpp_generator import CppGenerator

    program = _program()
    command = {"name": "取时间", "library": "kernel32.dll", "function": "GetTickCount", "return_type": "整数型"}
    program.metadata.update(dll_commands=[], e_project={"dll_commands": [command]})
    generator = CppGenerator()
    assert generator._render_dll_commands(program) == []

    program.metadata["dll_commands"] = [
        {"name": "计算长度", "library": "kernel32.dll", "function": "lstrlenA",
         "parameters": [{"name": "", "type": "文本型"}]},
        command,
    ]
    generated = "\n".join(generator._render_dll_commands(program))
    assert 'resolve(L"kernel32.dll", "GetTickCount"' in generated
    assert 'resolve(L"kernel32.dll", "lstrlenA"' not in generated
    assert any("lstrlenA" in diagnostic for diagnostic in generator._library_diagnostics)


def test_assembly_tree_only_lists_subroutine_names() -> None:
    """项目树只做名称导航，不再展开程序集变量、类成员和参数。"""
    from model.ast import Variable

    program = _program()
    program.assemblies[0].assembly_variables = [Variable(name="计数")]
    program.assemblies[1].assembly_variables = [Variable(name="名称")]
    root = build_modern_solution_tree(program)

    assembly_node = root.children[1].children[0]
    assert [(item.label, item.kind) for item in assembly_node.children] == [
        ("启动", "subroutine"),
    ]
    class_node = root.children[2].children[0]
    assert [(item.label, item.kind) for item in class_node.children] == [
        ("执行", "subroutine"),
    ]


def test_project_references_are_grouped_with_native_dependencies() -> None:
    """C++ 依赖包含项目引用，模块和支持库各有自己的列表。"""
    program = _program()
    kinds = (
        "project", "module_library", "include_directory", "source_directory",
        "static_library", "dynamic_library", "package",
    )
    program.module_references = [ModuleReference(name=kind, kind=kind) for kind in kinds]
    program.module_references.append(
        ModuleReference(name="核心支持库", kind="static_library", module_id="sulang-core-support", enabled=False)
    )
    root = build_modern_solution_tree(program)
    by_kind = {item.kind: item for item in root.children}

    modules = by_kind["modules_root"]
    support = by_kind["support_libraries_root"]
    native = by_kind["native_dependencies_root"]
    assert "references_root" not in by_kind
    assert modules.label == "模块"
    assert support.label == "支持库"
    assert native.label == "C++依赖"
    assert [(node.label, node.node_id, node.children) for node in modules.children] == [
        ("module_library", program.module_references[1].id, []),
    ]
    assert [(node.label, node.node_id, node.children) for node in support.children] == [
        ("核心支持库", program.module_references[-1].id, []),
    ]
    assert support.children[0].muted
    assert [group.node_id for group in native.children] == [
        "project", "static_library", "dynamic_library", "include_directory", "source_directory", "package",
    ]
    assert all(group.kind == "native_dependency_group" for group in native.children)

    # 分类只是投影，旧清单一字不改地往返，生成器消费方式不受影响。
    restored = Program.from_dict(program.to_dict())
    assert [item.kind for item in restored.module_references] == [*kinds, "static_library"]
    assert restored.module_references[-1].module_id == "sulang-core-support"


def test_multiple_code_files_of_one_assembly_are_searchable() -> None:
    program = _program()
    shared = program.assemblies[0]
    program.code_files.append(
        CodeFile(name="主程序补充", relative_path="程序/主程序补充.su", assembly_ids=[shared.id])
    )
    root = build_modern_solution_tree(program)
    tooltip = root.children[1].children[0].tooltip
    assert "程序/主程序.su" in tooltip
    assert "程序/主程序补充.su" in tooltip


def test_code_file_key_aliases_assembly_node(qtbot) -> None:
    program = _program()
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    panel.refresh(program)

    code_file = program.code_files[0]
    assembly_item = panel._nodes[("assembly", program.assemblies[0].id)]
    assert panel._nodes[("code_file", code_file.id)] is assembly_item
    assert assembly_item.data(0, NODE_ROLE) == ("assembly", program.assemblies[0].id)

    panel.select_node("code_file", code_file.id, reveal=True)
    assert panel.tree.currentItem() is assembly_item
    panel.filter_tree("程序/主程序.su")
    assert not assembly_item.isHidden()

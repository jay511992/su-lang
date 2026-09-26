"""支持库树形节点图标与项目树声明图标保持一致。"""

from types import SimpleNamespace

from modules.symbols import LibraryFunction, LibrarySymbolSet, LibraryType
from ui.panels import NODE_ROLE, ProjectPanel


def _manifest(symbols: LibrarySymbolSet):
    """构造不依赖文件系统的测试支持库清单。"""
    return SimpleNamespace(
        id="tree-icons",
        name="树图标测试库",
        author="",
        documentation="",
        parse_symbols=lambda: symbols,
    )


def _child_by_text(parent, text: str):
    return next(parent.child(index) for index in range(parent.childCount())
                if parent.child(index).text(0) == text)


def test_support_library_function_and_types_use_project_icons(qtbot):
    """函数使用子程序图标，结构体和类使用项目树对应的数据类型图标。"""
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    symbols = LibrarySymbolSet(
        functions=[LibraryFunction(name="DoWork", display_name="执行任务")],
        types=[
            LibraryType(name="Record", display_name="记录型"),
            LibraryType(name="Widget", kind="class", display_name="控件类"),
        ],
    )
    panel.set_support_libraries([_manifest(symbols)])

    library = panel.library_tree.topLevelItem(0)
    function = _child_by_text(library, "执行任务")
    record = _child_by_text(library, "记录型")
    widget = _child_by_text(library, "控件类")

    assert function.data(0, NODE_ROLE) == ("support_library_symbol", "tree-icons", "library_function", "DoWork")
    assert function.icon(0).cacheKey() == panel.icons.icon("subroutine").cacheKey()
    assert record.icon(0).cacheKey() == panel.icons.icon("type_definition").cacheKey()
    assert widget.icon(0).cacheKey() == panel.icons.icon("class").cacheKey()


def test_support_library_category_uses_category_icon(qtbot):
    """来源分类节点使用分类图标，不冒充支持库根节点。"""
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    symbols = LibrarySymbolSet(
        functions=[LibraryFunction(name="DoWork", display_name="执行任务", category="文本")],
        categories=["文本"],
    )
    panel.set_support_libraries([_manifest(symbols)])

    category = panel.library_tree.topLevelItem(0).child(0)
    assert category.text(0) == "文本 (1)"
    assert category.icon(0).cacheKey() == panel.icons.icon("references_root").cacheKey()


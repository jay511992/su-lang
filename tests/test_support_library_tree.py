"""支持库树形节点图标与项目树声明图标保持一致。"""

from types import SimpleNamespace

from PySide6.QtCore import Qt

from modules.manifest import ModuleManifest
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


def test_bundled_component_methods_show_reference_signatures_from_library_tree(qtbot):
    from ui.main_window import MainWindow
    from ui.structured_editor import StructuredCodeEditor

    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    module_id = "sulang-dui-controls"
    panel = window.project_panel
    assert panel.locate_support_library(module_id)
    library = panel.library_tree.currentItem()
    page = window.support_library_page
    assert "来源目录" in page.detail_header.text()
    assert "组件方法" in page.detail_header.text()
    components = _child_by_text(library, "组件")
    assert all(components.child(i).icon(0).cacheKey() == panel.icons.icon("component").cacheKey()
               for i in range(components.childCount()))
    combo = _child_by_text(components, "组合框")
    methods = _child_by_text(combo, "方法")
    panel.library_tree.setCurrentItem(methods)
    assert f"方法 {methods.childCount()} 项" in page.detail_header.text()
    assert page._declaration_view is None

    panel.library_tree.setCurrentItem(_child_by_text(methods, "加入项目"))
    assert window.code_tabs.currentWidget() is page
    assert "〈整数型〉 对象．加入项目（文本型 欲加入项目的文本，［整数型 与欲加入项目相关的数值］）" in page.detail_header.text()
    view = page.detail_stack.currentWidget()
    assert isinstance(view, StructuredCodeEditor)
    block, = view.blocks.values()
    declaration = block.tables["declaration"].model()
    assert declaration.index(0, 0).data() == "加入项目"
    parameters = block.tables["parameters"].model()
    assert parameters.rowCount() == 2
    assert parameters.index(0, 3).data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Unchecked
    assert parameters.index(1, 3).data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
    assert "可省略" in parameters.index(1, 5).data()

    edit_names = [components.child(i).text(0) for i in range(components.childCount()) if "编辑框" in components.child(i).text(0)]
    assert edit_names == ["编辑框"]
    edit = _child_by_text(components, "编辑框")
    panel.library_tree.setCurrentItem(_child_by_text(_child_by_text(edit, "属性"), "是否允许多行"))
    table = page.detail_tables.currentWidget().model()
    assert [table.index(0, col).data() for col in range(table.columnCount())] == ["是否允许多行", "逻辑型", "allow_multiline"]
    panel.library_tree.setCurrentItem(_child_by_text(_child_by_text(edit, "方法"), "加入文本"))
    assert "〈无返回值〉 对象．加入文本（文本型 欲加入文本，...）" in page.detail_header.text()
    block, = page.detail_stack.currentWidget().blocks.values()
    assert "可重复传入" in block.tables["parameters"].model().index(0, 5).data()

    button = _child_by_text(components, "按钮")
    panel.library_tree.setCurrentItem(_child_by_text(_child_by_text(button, "属性"), "鼠标指针"))
    table = page.detail_tables.currentWidget().model()
    assert [table.index(0, col).data() for col in range(table.columnCount())] == ["鼠标指针", "字节集", "mouse_pointer"]

    grid = _child_by_text(components, "表格")
    panel.library_tree.setCurrentItem(_child_by_text(_child_by_text(grid, "方法"), "选择"))
    assert "［整数型 行数］，［整数型 列数］" in page.detail_header.text()
    panel.library_tree.setCurrentItem(_child_by_text(_child_by_text(grid, "事件"), "内容被改变"))
    block, = page.detail_stack.currentWidget().blocks.values()
    parameters = block.tables["parameters"].model()
    assert [parameters.index(row, 0).data() for row in range(parameters.rowCount())] == [
        "行号", "列号", "行数", "列数",
    ]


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
    assert category.text(0) == "文本"
    assert category.icon(0).cacheKey() == panel.icons.icon("references_root").cacheKey()


def test_support_library_classes_render_as_class_nodes(qtbot):
    """类模块单独成组：类节点使用类图标，成员方法挂在类节点下，不再混入函数分类。"""
    from modules.symbols import LibraryClass

    panel = ProjectPanel()
    qtbot.addWidget(panel)
    symbols = LibrarySymbolSet(
        functions=[
            LibraryFunction(name="ExtSupport1TimerCreate", display_name="类_时钟.创建实例",
                            category="类模块·时钟"),
            LibraryFunction(name="ExtSupport1TimerM01", display_name="类_时钟.置周期",
                            category="类模块·时钟"),
            LibraryFunction(name="TextLen", display_name="取文本长度", category="文本"),
        ],
        classes=[LibraryClass(
            name="类_时钟",
            handle="ExtSupport1TimerHandle",
            methods=(
                LibraryFunction(name="ExtSupport1TimerM01", display_name="类_时钟.置周期",
                                category="类模块·时钟"),
            ),
            category="类模块·时钟",
        )],
        categories=["文本", "类模块·时钟"],
    )
    panel.set_support_libraries([_manifest(symbols)])

    library = panel.library_tree.topLevelItem(0)
    labels = [library.child(index).text(0) for index in range(library.childCount())]
    assert "类模块" in labels
    assert "文本" in labels
    assert "类模块·时钟" not in labels  # 类分类不再平铺为函数分组

    class_root = _child_by_text(library, "类模块")
    class_item = class_root.child(0)
    assert class_item.text(0) == "类_时钟"
    assert class_item.icon(0).cacheKey() == panel.icons.icon("class").cacheKey()
    assert class_item.data(0, NODE_ROLE) == ("support_library_class", "tree-icons", "类_时钟")

    # 生命周期命令排在成员方法之前，方法节点沿用命令路由，详情页仍按 library_function 展示。
    assert class_item.child(0).text(0) == "创建实例"
    method = class_item.child(1)
    assert method.text(0) == "置周期"
    assert method.icon(0).cacheKey() == panel.icons.icon("subroutine").cacheKey()
    assert method.data(0, NODE_ROLE) == (
        "support_library_symbol", "tree-icons", "library_function", "ExtSupport1TimerM01",
    )

    from ui.panels import SupportLibraryPage
    from ui.structured_editor import StructuredCodeEditor

    page = SupportLibraryPage()
    qtbot.addWidget(page)
    manifest_stub = _manifest(LibrarySymbolSet(classes=symbols.classes))
    manifest_stub.kind = "static"
    manifest_stub.root = "."
    # 旧索引可能只在类节点保存方法声明。
    page.show_symbol(manifest_stub, "library_function", method.data(0, NODE_ROLE)[3])
    view = page.detail_stack.currentWidget()
    assert isinstance(view, StructuredCodeEditor)
    block, = view.blocks.values()
    assert block.tables["declaration"].model().index(0, 0).data() == method.text(0)
    assert page.detail_header.text().splitlines()[0] == "置周期"
    assert block.body.isHidden()

    # 真实清单：18 个类模块全部进入类模块分组；类_json 也以类节点展示。
    manifest = ModuleManifest.load("lib/ext_support_1/ext_support_1.sulib")
    panel.set_support_libraries([manifest])
    real_library = next(
        panel.library_tree.topLevelItem(index)
        for index in range(panel.library_tree.topLevelItemCount())
        if panel.library_tree.topLevelItem(index).data(0, NODE_ROLE) == ("support_library", "ext-support-1")
    )
    real_class_root = _child_by_text(real_library, "类模块")
    assert real_class_root.childCount() == 18
    timer_class = _child_by_text(real_class_root, "类_时钟")
    # 创建实例 + 4 个声明方法（创建/取周期/销毁/置周期）+ 释放。
    assert timer_class.childCount() == 6
    assert timer_class.child(0).text(0) == "创建实例"
    assert timer_class.child(timer_class.childCount() - 1).text(0) == "释放"
    json_class = _child_by_text(real_class_root, "类_json")
    assert json_class.childCount() == 24
    assert real_class_root.data(0, NODE_ROLE) == ("support_library_group", "ext-support-1", "类模块")


def test_builtin_parameters_use_chinese_names_in_details_and_completion(qtbot):
    from modules.loader import ModuleRegistry
    from modules.syntax_registry import build_syntax_registry
    from ui.panels import SupportLibraryPage

    manifest = ModuleManifest.load("lib/ext_support_1/ext_support_1.sulib")
    page = SupportLibraryPage()
    qtbot.addWidget(page)
    for symbol, label, names in (
        ("ExtSupport1TextLeft", "文本_取左边", ["被查找的文本", "欲寻找的文本", "起始寻找位置", "是否不区分大小写"]),
        ("ExtSupport1PostDataM07", "取值", ["键名"]),
    ):
        page.show_symbol(manifest, "library_function", symbol)
        header = page.detail_header.text()
        assert f" {label}(" in header
        for name in names:
            assert name in header
        block, = page.detail_stack.currentWidget().blocks.values()
        model = block.tables["parameters"].model()
        assert [model.index(row, 0).data() for row in range(model.rowCount())] == names

    registry = ModuleRegistry()
    registry.modules[manifest.id] = manifest
    entries = build_syntax_registry(registry).entries["library_function"]
    detail = next(item.description for item in entries if item.name == "文本_取长度")
    assert "源文本: 文本型" in detail


def test_call_properties_use_library_parameter_names(qtbot):
    from model.ast import DataType, Variable
    from state.document import ProjectDocument
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document = ProjectDocument.create_default()
    program = window.document.program
    manifest = ModuleManifest.load("lib/ext_support_1/ext_support_1.sulib")
    program.module_references.append(manifest.to_reference())
    routine = next(program.all_subroutines())
    routine.variables = [Variable(name="表单数据", type=DataType("类_POST数据类", "类_POST数据类", True))]
    window._refresh_project_syntax_registry()
    window.open_code_file(program.code_files[0].id)
    page = window.current_page()
    editor = page.structured.blocks[routine.id].body
    for name, parameter in (("文本_取长度", "源文本"), ("表单数据.取值", "键名")):
        fields, signature, _, _ = window._call_fields(name, editor)
        assert [field.name for field in fields] == [parameter]
        assert parameter in signature



def test_component_browser_is_independent_of_project_framework(qtbot):
    from model.project_templates import create_project
    from model.window_form import component_definition, isolated_component_definitions
    from state.document import ProjectDocument
    from ui.main_window import MainWindow

    with isolated_component_definitions():
        window = MainWindow()
        qtbot.addWidget(window)
        window.autosave_timer.stop()
        panel = window.project_panel
        page = window.support_library_page
        for template in (None, "window_win32", "window"):
            if template:
                window._activate_project_document(ProjectDocument(create_project(template)))
            active = component_definition("button")
            native = "sulang-win32-controls"
            assert panel.locate_support_library("sulang-win32-sdk")
            assert "关联组件库：基础组件支持库" in page.detail_header.text()
            assert "关联组件 22 项" in page.detail_header.text()
            table = page.detail_tables.currentWidget().model()
            assert table.rowCount() == 22
            assert all(table.index(i, 1).data() == "基础组件支持库" for i in range(22))
            assert panel.locate_support_library(native)
            assert "组件 22 项" in page.detail_header.text()
            group = _child_by_text(panel.library_tree.currentItem(), "组件")
            assert group.childCount() == 22
            button = _child_by_text(group, "按钮")
            panel.library_tree.setCurrentItem(button)
            assert "Win32 工厂：button" in page.detail_header.text()
            assert "DUI 类" not in page.detail_header.text()
            panel.library_tree.setCurrentItem(_child_by_text(_child_by_text(button, "属性"), "按钮类型"))
            assert "button_type" in page.detail_header.text()
            panel.library_tree.setCurrentItem(_child_by_text(_child_by_text(button, "事件"), "被单击"))
            assert "用户单击组件时触发" in page.detail_header.text()
            assert panel.locate_support_library("sulang-dui-controls")
            dui = _child_by_text(panel.library_tree.currentItem(), "组件")
            panel.library_tree.setCurrentItem(_child_by_text(dui, "按钮"))
            assert "DUI 类" in page.detail_header.text()
            assert component_definition("button") is active
            assert bool(active.win32) == (template != "window")

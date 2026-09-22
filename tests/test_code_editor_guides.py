import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QInputMethodEvent,
    QKeyEvent,
    QPalette,
    QTextCursor,
)
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import ui.code_editor as code_editor_module
from model.editor_settings import EditorSettings
from modules.loader import ModuleLoader
from modules.pinyin import search_keys
from modules.syntax_registry import SyntaxEntry, SyntaxRegistry, build_syntax_registry
from state.document import ProjectDocument
from state.structure_editor import SubroutineEditor
from ui.code_editor import _EDITOR_CURSOR_COLOR, CodeEditor, SmartCompleter
from ui.completion import (
    COMPLETION_DETAIL_DELAY_MS,
    COMPLETION_DETAIL_ROLE,
    COMPLETION_TOOLTIP_STYLE,
    format_completion_detail,
)
from ui.editor_geometry import (
    FLOW_ARROW_ALTITUDE,
    FLOW_CONNECTOR_LENGTH,
    FLOW_LANE_OFFSET,
    FLOW_TEXT_GAP,
    LINE_NUMBER_TRAILING_PADDING,
)
from ui.subroutine_body_editor import PlainBodyEditor
from ui.table_code_editor import TableCodeEditor


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    # Windows 离屏插件需要显式加载中文字体，才能验证真实数字和文字像素。
    font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc"
    if os.name == "nt" and not QFontDatabase.families() and font_path.exists():
        font_id = QFontDatabase.addApplicationFont(str(font_path))
        families = QFontDatabase.applicationFontFamilies(font_id)
        if families:
            app.setFont(QFont(families[0], 9))
    return app


@pytest.fixture(params=["source", "body"])
def editor(qapp, request):
    if request.param == "body":
        document = ProjectDocument.create_default()
        routine = next(document.program.all_subroutines())
        editor = PlainBodyEditor(SubroutineEditor(document, routine.id))
    else:
        editor = CodeEditor(show_flow_guides=True)
    palette = editor.palette()
    palette.setColor(QPalette.ColorRole.Base, QColor("#1e1e1e"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#d4d4d4"))
    editor.setPalette(palette)
    editor.resize(800, 650)
    editor.show()
    qapp.processEvents()
    yield editor
    editor.stop_deferred_updates()
    editor.close()
    editor.deleteLater()
    qapp.processEvents()


def _middle(editor, row):
    block = editor.document().findBlockByNumber(row)
    top = round(editor.blockBoundingGeometry(block).translated(editor.contentOffset()).top())
    return top + editor.fontMetrics().height() // 2


def _yellow_pixels(image):
    yellow = QColor("#ffb000")
    return {(x, y) for y in range(image.height()) for x in range(image.width())
            if image.pixelColor(x, y) == yellow}


def test_gutter_reserves_digits_and_keeps_code_start_stable(editor, qapp):
    editor.set_line_number_origin(120)
    starts = set()
    for source in ("普通代码", "信息框（1）", ".如果（）\n    内容\n如果结束（）", "普通代码"):
        editor.setPlainText(source)
        editor.set_breakpoint_lines({120})
        qapp.processEvents()
        starts.add(editor.viewport().geometry().left())
        left, width = editor.line_number_text_geometry()
        assert width >= editor.fontMetrics().horizontalAdvance("122")
        image = editor.line_number_area.grab().toImage()
        assert image.pixelColor(10, _middle(editor, 0)) == QColor("#e51400")
        assert any(image.pixelColor(x, y) == QColor("#858585")
                   for x in range(left, left + width) for y in range(_middle(editor, 0) * 2))
        assert editor.line_number_area.geometry().right() < editor.viewport().geometry().left()
        # 旧参数箭头覆盖层会截获正文首字符的鼠标事件，即使线条已移走。
        assert editor.childAt(editor.viewport().geometry().topLeft() + QPoint(8, 8)) is editor.viewport()
    assert len(starts) == 1


def test_line_number_gutter_uses_even_font_scaled_columns(editor):
    """三栏应按字体缓和缩放，并保持紧凑、均匀的横向留白。"""
    editor.set_line_number_origin(120)
    editor.setPlainText("普通代码")
    dimensions = []
    for font_size in (10, 18):
        editor.apply_editor_settings(EditorSettings(font_size=font_size))
        metrics = editor.gutter_metrics()
        area_width = editor.line_number_width()
        text_left, text_width = editor.line_number_text_geometry()
        marker_left = editor.fold_marker_hit_start(area_width)
        marker_right = editor.fold_marker_right(area_width)
        rendered_marker_left = marker_right - metrics.fold_marker_size
        left_padding = rendered_marker_left - marker_left
        right_padding = area_width - marker_right

        assert editor.breakpoint_gutter_width() == editor.fold_marker_gutter_width()
        assert text_left - editor.breakpoint_gutter_width() == metrics.item_padding
        assert text_width >= editor.fontMetrics().horizontalAdvance("120")
        assert marker_left - (text_left + text_width) == metrics.item_padding
        assert abs(left_padding - metrics.item_padding) <= 1
        assert right_padding >= LINE_NUMBER_TRAILING_PADDING
        assert left_padding >= metrics.item_padding
        dimensions.append((area_width, metrics.breakpoint_diameter, metrics.fold_marker_size))

    assert dimensions[1][0] > dimensions[0][0]
    assert dimensions[1][0] < dimensions[0][0] * 2
    assert dimensions[1][1] > dimensions[0][1]
    assert dimensions[1][2] > dimensions[0][2]


def test_line_number_gutter_has_no_document_margin_at_top_or_tail(qapp):
    """行号栏底色只覆盖实际代码行，首尾留白与正文底色一致。"""
    editor = CodeEditor(show_flow_guides=True)
    editor.resize(360, 180)
    editor.setPlainText(".如果（）\n    内容\n如果结束（）")
    editor.show()
    qapp.processEvents()

    first = editor.document().firstBlock()
    last = editor.document().lastBlock()
    first_top = round(editor.blockBoundingGeometry(first).translated(editor.contentOffset()).top())
    last_bottom = round(
        editor.blockBoundingGeometry(last).translated(editor.contentOffset()).bottom()
    )
    image = editor.line_number_area.grab().toImage()
    editor_background = editor.viewport().palette().base().color()
    assert first_top > 0
    assert last_bottom < editor.line_number_area.height()
    assert image.pixelColor(2, 0) == editor_background
    # 编辑器初始光标位于首行，行号栏应与正文一起显示当前行高亮。
    assert image.pixelColor(2, first_top) == QColor("#2a2d2e")
    assert image.pixelColor(2, first_top - 1) == editor_background
    assert image.pixelColor(2, last_bottom) == editor_background
    editor.stop_deferred_updates()
    editor.close()


def test_completion_popup_is_available_after_typing_in_plain_code_editor(qapp):
    """普通源码编辑器输入前缀后应显示统一语法候选。"""
    editor = CodeEditor(show_flow_guides=True)
    editor.resize(800, 400)
    editor.show()
    editor.setFocus()
    qapp.processEvents()

    # CodeEditor 独立使用时没有 CodePage 的项目符号刷新流程，仍应具备
    # 基础语法候选；输入后的行尾规范化也不能把弹窗再次隐藏。
    assert editor._completer.source_model.rowCount() > 0
    QTest.keyClicks(editor, "ru")
    qapp.processEvents()

    assert editor._completer.proxy_model.rowCount() > 0
    assert editor._completer.popup().isVisible()

    # 回车沿用编辑器统一确认路径，候选文本替换输入前缀并收起弹窗。
    QTest.keyClick(editor, Qt.Key.Key_Return)
    qapp.processEvents()
    assert editor.toPlainText() != "ru"
    assert not editor._completer.popup().isVisible()

    editor.stop_deferred_updates()
    editor.close()
    editor.deleteLater()
    qapp.processEvents()


def test_completion_popup_space_inserts_separator_without_accepting(qapp):
    """候选显示时，空格应作为代码分隔符插入，不能确认当前候选。"""
    editor = CodeEditor(show_flow_guides=True)
    editor.resize(800, 400)
    editor.show()
    editor.setFocus()
    QTest.keyClicks(editor, "ru")
    qapp.processEvents()
    assert editor._completer.popup().isVisible()

    QTest.keyClick(editor, Qt.Key.Key_Space)
    qapp.processEvents()

    assert editor.toPlainText() == "ru "
    assert not editor._completer.popup().isVisible()
    QTest.keyClicks(editor, "more")
    assert editor.toPlainText() == "ru more"

    editor.stop_deferred_updates()
    editor.close()
    editor.deleteLater()
    qapp.processEvents()


def test_line_end_space_is_kept_while_continuing_code(editor):
    """编辑过程中保留行尾空格，后续字符可把它变为代码内部空格。"""
    editor.setPlainText(".如果（）\n    代码")
    block = editor.document().findBlockByNumber(1)
    cursor = QTextCursor(block)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Space)
    assert block.text() == "    代码 "
    QTest.keyClicks(editor, "more")
    assert block.text() == "    代码 more"


def test_enter_cleans_unused_line_end_space(editor):
    """行尾空格若未形成代码内容，回车时再统一清理。"""
    editor.setPlainText(".如果（）\n    代码")
    block = editor.document().findBlockByNumber(1)
    cursor = QTextCursor(block)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Space)
    assert block.text().endswith(" ")
    QTest.keyClick(editor, Qt.Key.Key_Return)

    assert editor.toPlainText() == ".如果（）\n    代码\n    "


def test_switching_lines_and_losing_focus_clean_unused_line_end_space(editor, qapp):
    """切换代码行或失去焦点时，清理未继续输入的行尾空格。"""
    editor.setPlainText("第一行\n第二行")
    first = editor.document().findBlockByNumber(0)
    cursor = QTextCursor(first)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Space)
    assert first.text() == "第一行 "

    second = editor.document().findBlockByNumber(1)
    QTest.mouseClick(editor.viewport(), Qt.MouseButton.LeftButton,
                     pos=editor.cursorRect(QTextCursor(second)).center())
    assert first.text() == "第一行"

    cursor = QTextCursor(second)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Space)
    assert second.text() == "第二行 "
    editor.clearFocus()
    qapp.processEvents()
    assert second.text() == "第二行"


@pytest.mark.parametrize("depth", [1, 3, 8])
def test_nested_block_pixels_have_no_head_stub_or_clipped_lanes(editor, qapp, depth):
    editor._flow_line_style = "solid"
    lines = ["", *["    " * level + ".如果（）" for level in range(depth)], "",
             "    " * depth + "内容", "",
             *["    " * level + "如果结束（）" for level in reversed(range(depth))], "后续代码"]
    editor.setPlainText("\n".join(lines))
    qapp.processEvents()
    pixels = _yellow_pixels(editor.viewport().grab().toImage())
    body_y = _middle(editor, depth + 1)
    lanes = sorted(x for x, y in pixels if y == body_y)
    assert len(lanes) == depth
    for level, x in enumerate(lanes):
        first_y = _middle(editor, level + 1)
        tail_row = 2 * depth + 3 - level
        tail = editor.document().findBlockByNumber(tail_row)
        tail_top = round(
            editor.blockBoundingGeometry(tail).translated(editor.contentOffset()).top()
        )
        tail_middle = _middle(editor, tail_row)
        tail_bottom = tail_top + round(editor.blockBoundingRect(tail).height())
        # 主轨道只延伸到尾部行边界；“如果结束”改由横线有效段中心的
        # 独立纵线和箭头收止，不能再要求旧主轨道穿过尾部行中心。
        assert all((x, y) in pixels for y in range(first_y, tail_top))
        assert (x, first_y - 2) not in pixels
        assert (x, tail_middle) not in pixels
        stem_x = x + round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE) / 2)
        assert any((stem_x, y) in pixels for y in range(tail_middle, tail_bottom))
    assert not _yellow_pixels(editor.line_number_area.grab().toImage())
    before = pixels
    editor.selectAll()
    qapp.processEvents()
    assert _yellow_pixels(editor.viewport().grab().toImage()) == before


def test_nested_flow_tail_aligns_with_its_flow_head(editor, qapp):
    """嵌套尾部即使源码多缩进一级，视觉上仍与对应头部对齐。"""
    editor.setPlainText(
        ".如果（）\n"
        "    外层正文\n"
        "    .如果（）\n"
        "        .如果结束（）\n"
        "后续代码"
    )
    qapp.processEvents()

    head = editor.document().findBlockByNumber(2)
    tail = editor.document().findBlockByNumber(3)
    head_cursor = QTextCursor(head)
    head_cursor.setPosition(head.position() + len(head.text()) - len(head.text().lstrip()))
    tail_cursor = QTextCursor(tail)
    tail_cursor.setPosition(tail.position() + len(tail.text()) - len(tail.text().lstrip()))
    head_left = editor.cursorRect(head_cursor).left() - round(
        editor._aligned_body_shift(head, editor._flow_layout.rows[2])
    )
    tail_left = editor.cursorRect(tail_cursor).left() - round(
        editor._aligned_body_shift(tail, editor._flow_layout.rows[3])
    )
    assert tail_left == head_left


def test_nested_flow_text_uses_fixed_parent_aligned_columns(editor, qapp):
    """直属正文同列、内嵌判断右移一槽、内层轨道对齐外层文字。"""
    lines = [
        ".如果（）",
        "    外层正文",
        "    .如果（）",
        "        内层正文",
        "    .如果结束（）",
        ".如果结束（）",
    ]
    editor.setPlainText("\n".join(lines))
    qapp.processEvents()

    flow_offset = FLOW_LANE_OFFSET if editor._external_line_number_area else 0

    def visual_text_left(row_number):
        block = editor.document().findBlockByNumber(row_number)
        leading = len(block.text()) - len(block.text().lstrip())
        cursor = QTextCursor(block)
        cursor.setPosition(block.position() + leading)
        shift = editor._aligned_body_shift(block, editor._flow_layout.rows[row_number])
        return editor.cursorRect(cursor).left() + flow_offset - round(shift)

    outer = visual_text_left(0)
    assert visual_text_left(1) == outer
    assert visual_text_left(2) == outer + FLOW_LANE_OFFSET
    assert visual_text_left(3) == outer + FLOW_LANE_OFFSET
    assert visual_text_left(4) == outer + FLOW_LANE_OFFSET
    assert visual_text_left(5) == outer

    pixels = _yellow_pixels(editor.viewport().grab().toImage())
    inner_row = editor._flow_layout.rows[2]
    text_origin = editor.cursorRect(QTextCursor(editor.document().firstBlock())).left() + flow_offset
    inner_lane_x = text_origin + (
        dict(inner_row.lane_visual_levels)[inner_row.lane] - 1
    ) * FLOW_LANE_OFFSET
    assert inner_lane_x == outer
    assert (inner_lane_x, _middle(editor, 2)) in pixels


def test_support_library_completion_enter_inserts_empty_arguments(qapp):
    """确认支持库函数候选时自动生成空参数，并把光标停在首个参数位置。"""
    modules = ModuleLoader().discover([Path("lib")])
    registry = build_syntax_registry(modules, ("testlib",))
    editor = CodeEditor(registry, show_flow_guides=True)
    editor.resize(800, 400)
    editor.show()
    editor.setFocus()

    QTest.keyClicks(editor, "SuTestAdd")
    qapp.processEvents()
    assert editor._completer.popup().isVisible()

    QTest.keyClick(editor, Qt.Key.Key_Return)
    qapp.processEvents()

    assert editor.toPlainText() == "两数相加 (, )"
    assert editor.textCursor().position() == len("两数相加 (")

    editor.stop_deferred_updates()
    editor.close()
    editor.deleteLater()
    qapp.processEvents()


@pytest.mark.parametrize("editor_type", [CodeEditor, TableCodeEditor])
def test_completion_popup_does_not_open_after_enter_at_line_start(qapp, editor_type):
    """行首回车只换行，不能把右侧原有单词误判成新查询。"""
    registry = SyntaxRegistry()
    registry.register(
        SyntaxEntry("测试函数", "library_function", ("TestFunction",))
    )
    editor = editor_type(registry)
    editor.resize(800, 400)
    editor.show()
    editor.setFocus()
    editor.setPlainText("    测试函数")
    cursor = editor.textCursor()
    cursor.setPosition(0)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Return)
    qapp.processEvents()

    assert not editor._completer.popup().isVisible()
    editor.stop_deferred_updates()
    editor.close()
    editor.deleteLater()
    qapp.processEvents()


@pytest.mark.parametrize("editor_type", [CodeEditor, TableCodeEditor])
def test_completion_popup_hides_when_query_is_deleted_to_word_start(qapp, editor_type):
    """删除到标识符起点后，右侧残留文本不能继续触发候选。"""
    registry = SyntaxRegistry()
    registry.register(
        SyntaxEntry("测试函数", "library_function", ("TestFunction",))
    )
    editor = editor_type(registry)
    editor.resize(800, 400)
    editor.show()
    editor.setFocus()
    QTest.keyClicks(editor, "Te")
    qapp.processEvents()
    assert editor._completer.popup().isVisible()

    QTest.keyClick(editor, Qt.Key.Key_Backspace)
    QTest.keyClick(editor, Qt.Key.Key_Backspace)
    qapp.processEvents()

    assert editor.toPlainText() == ""
    assert not editor._completer.popup().isVisible()
    editor.stop_deferred_updates()
    editor.close()
    editor.deleteLater()
    qapp.processEvents()


def test_completion_popup_hides_when_cursor_moves_without_editing(qapp):
    """光标移动后旧候选应立即失效，不能沿用原替换范围。"""
    editor = CodeEditor(show_flow_guides=True)
    editor.resize(800, 400)
    editor.show()
    editor.setFocus()
    QTest.keyClicks(editor, "ru")
    qapp.processEvents()
    assert editor._completer.popup().isVisible()

    QTest.keyClick(editor, Qt.Key.Key_Left)
    qapp.processEvents()

    assert not editor._completer.popup().isVisible()
    editor.stop_deferred_updates()
    editor.close()
    editor.deleteLater()
    qapp.processEvents()


@pytest.mark.parametrize("editor_type", [CodeEditor, TableCodeEditor])
def test_completion_popup_is_available_after_ime_commit(qapp, editor_type):
    """中文输入法正式提交文字后，源码和表格正文都应立即显示候选。"""
    registry = SyntaxRegistry()
    registry.register(
        SyntaxEntry(
            "测试函数",
            "library_function",
            ("TestFunction",),
            description="用于验证输入法候选",
        )
    )
    editor = editor_type(registry)
    editor.resize(800, 400)
    editor.show()
    editor.setFocus()
    qapp.processEvents()

    input_event = QInputMethodEvent()
    input_event.setCommitString("测试")
    QApplication.sendEvent(editor, input_event)
    qapp.processEvents()

    assert editor.toPlainText() == "测试"
    assert editor._completer.proxy_model.rowCount() == 1
    assert editor._completer.popup().isVisible()

    editor.stop_deferred_updates()
    editor.close()
    editor.deleteLater()
    qapp.processEvents()


@pytest.mark.parametrize("editor_type", [CodeEditor, TableCodeEditor])
def test_ime_commit_normalizes_code_punctuation(qapp, editor_type):
    editor = editor_type()
    input_event = QInputMethodEvent()
    input_event.setCommitString('函数（“中文，内容”，参数）')

    QApplication.sendEvent(editor, input_event)

    assert editor.toPlainText() == '函数("中文，内容",参数)'
    editor.stop_deferred_updates()
    editor.close()


@pytest.mark.parametrize("editor_type", [CodeEditor, TableCodeEditor])
def test_key_input_normalizes_full_width_code_symbol(qapp, editor_type):
    editor = editor_type()
    event = QKeyEvent(
        QKeyEvent.Type.KeyPress,
        Qt.Key.Key_ParenLeft,
        Qt.KeyboardModifier.NoModifier,
        "（",
    )

    QApplication.sendEvent(editor, event)

    assert editor.toPlainText() == "("
    editor.stop_deferred_updates()
    editor.close()


@pytest.mark.parametrize("editor_type", [CodeEditor, TableCodeEditor])
def test_paste_normalizes_structure_but_preserves_string_punctuation(qapp, editor_type):
    editor = editor_type()
    mime = QMimeData()
    mime.setText('函数（“中文，内容”，参数）')

    editor.insertFromMimeData(mime)

    assert editor.toPlainText() == '函数("中文，内容",参数)'
    editor.stop_deferred_updates()
    editor.close()


def test_core_support_completion_popup_works_without_optional_pinyin(qapp, monkeypatch):
    """核心支持库未命中内置词典的中文函数也应按首拼显示候选。"""
    monkeypatch.setattr("modules.pinyin.lazy_pinyin", None)
    monkeypatch.setattr("modules.pinyin.Style", None)
    modules = ModuleLoader().discover([Path("lib")])
    registry = build_syntax_registry(modules, ("sulang-core-support",))
    editor = CodeEditor(registry, show_flow_guides=True)
    editor.resize(800, 400)
    editor.show()
    editor.setFocus()

    QTest.keyClicks(editor, "bzsc")
    qapp.processEvents()

    assert editor._completer.popup().isVisible()
    assert editor._completer.proxy_model.rowCount() > 0
    assert editor._completer.proxy_model.index(0, 0).data() == "标准输出"

    QTest.keyClick(editor, Qt.Key.Key_Return)
    qapp.processEvents()
    assert editor.toPlainText() == "标准输出 (, )"
    assert editor.textCursor().position() == len("标准输出 (")

    editor.stop_deferred_updates()
    editor.close()
    editor.deleteLater()
    qapp.processEvents()


@pytest.mark.parametrize("editor_type", [CodeEditor, TableCodeEditor])
def test_hash_opens_only_support_library_constant_completion(qapp, editor_type):
    """源码和表格正文输入井号时只能显示已启用支持库的常量。"""
    modules = ModuleLoader().discover([Path("lib")])
    registry = build_syntax_registry(modules, ("sulang-core-support",))
    editor = editor_type(registry)
    editor.resize(800, 400)
    editor.show()
    editor.setFocus()

    QTest.keyClicks(editor, "#")
    qapp.processEvents()

    assert editor._completer.popup().isVisible()
    assert editor._completer.proxy_model.rowCount() > 0
    categories = {
        editor._completer.proxy_model.index(row, 0).data(Qt.ItemDataRole.UserRole + 1)
        for row in range(editor._completer.proxy_model.rowCount())
    }
    assert categories == {"支持库常量"}

    editor.stop_deferred_updates()
    editor.close()
    editor.deleteLater()
    qapp.processEvents()


@pytest.mark.parametrize("query", ["hhf", "CoreConstant004"])
def test_hash_constant_completion_supports_initials_and_english_name(qapp, query):
    """井号常量模式支持中文首拼和头文件英文名称。"""
    modules = ModuleLoader().discover([Path("lib")])
    registry = build_syntax_registry(modules, ("sulang-core-support",))
    editor = CodeEditor(registry, show_flow_guides=True)
    editor.resize(800, 400)
    editor.show()
    editor.setFocus()

    QTest.keyClicks(editor, f"#{query}")
    qapp.processEvents()

    assert editor._completer.popup().isVisible()
    assert editor._completer.proxy_model.index(0, 0).data() == "换行符"

    editor.stop_deferred_updates()
    editor.close()
    editor.deleteLater()
    qapp.processEvents()


@pytest.mark.parametrize("query", ["换行符", "hhf", "CoreConstant004"])
def test_plain_completion_never_includes_support_library_constants(qapp, query):
    """没有井号的中文名、首拼和英文名查询都不能筛出支持库常量。"""
    modules = ModuleLoader().discover([Path("lib")])
    registry = build_syntax_registry(modules, ("sulang-core-support",))
    editor = CodeEditor(registry, show_flow_guides=True)
    editor.resize(800, 400)
    editor.show()
    editor.setFocus()

    if query.isascii():
        QTest.keyClicks(editor, query)
    else:
        # Qt 在 Windows 离屏平台不能可靠地用 keyClicks 合成中文键盘事件；
        # 直接写入文档后按真实输入路径刷新候选。
        editor.setPlainText(query)
        editor._completion_input = True
        try:
            editor._update_completion()
        finally:
            editor._completion_input = False
    qapp.processEvents()

    categories = {
        editor._completer.proxy_model.index(row, 0).data(Qt.ItemDataRole.UserRole + 1)
        for row in range(editor._completer.proxy_model.rowCount())
    }
    assert "支持库常量" not in categories

    editor.stop_deferred_updates()
    editor.close()
    editor.deleteLater()
    qapp.processEvents()


def test_hash_constant_completion_supports_initials_and_keeps_hash(qapp):
    """井号后的首拼应命中中文常量，确认后保留井号并替换查询文本。"""
    modules = ModuleLoader().discover([Path("lib")])
    registry = build_syntax_registry(modules, ("sulang-core-support",))
    editor = CodeEditor(registry, show_flow_guides=True)
    editor.resize(800, 400)
    editor.show()
    editor.setFocus()
    editor.setPlainText("输出()")
    cursor = editor.textCursor()
    cursor.setPosition(len("输出("))
    editor.setTextCursor(cursor)

    QTest.keyClicks(editor, "#hhf")
    qapp.processEvents()

    # 中间位置输入时右括号会让 Qt 的弹窗焦点在离屏平台短暂收起；
    # 直接刷新同一真实输入上下文，验证过滤和插入结果。
    editor._completion_input = True
    try:
        editor._update_completion()
    finally:
        editor._completion_input = False
    assert editor._completer.proxy_model.index(0, 0).data() == "换行符"

    editor._completer.accept_current_completion()
    qapp.processEvents()
    assert editor.toPlainText() == "输出(#换行符)"

    editor.stop_deferred_updates()
    editor.close()
    editor.deleteLater()
    qapp.processEvents()


def test_ctrl_space_without_hash_excludes_support_library_constants(qapp):
    """普通强制补全也必须排除只能由井号触发的支持库常量。"""
    modules = ModuleLoader().discover([Path("lib")])
    registry = build_syntax_registry(modules, ("sulang-core-support",))
    editor = CodeEditor(registry, show_flow_guides=True)
    editor.resize(800, 400)
    editor.show()
    editor.setFocus()

    QTest.keyClick(editor, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)
    qapp.processEvents()

    assert editor._completer.popup().isVisible()
    categories = {
        editor._completer.proxy_model.index(row, 0).data(Qt.ItemDataRole.UserRole + 1)
        for row in range(editor._completer.proxy_model.rowCount())
    }
    assert "支持库常量" not in categories
    assert "支持库函数" in categories

    editor.stop_deferred_updates()
    editor.close()
    editor.deleteLater()
    qapp.processEvents()


def test_completion_prioritizes_chinese_initials_over_english_matches(qapp):
    """输入英文首拼时，中文候选应排在英文名称前。"""
    completer = SmartCompleter()
    completer.set_completion_entries([
        ("如果", "如果", "系统语法", "条件分支", search_keys("如果", "if"), True, "流程控制", "如果", 0),
        ("return", "return", "支持库函数", "英文候选", search_keys("return"), True, "支持库", "return", 0),
    ])
    completer.setCompletionPrefix("r")

    assert completer.proxy_model.rowCount() == 2
    assert completer.proxy_model.index(0, 0).data() == "如果"

    completer.deleteLater()
    qapp.processEvents()


def test_source_flow_completion_ignores_dot_when_ranking_initials(qapp):
    """源码流程命令的前导点不能破坏中文首拼排序。"""
    completer = SmartCompleter()
    completer.set_completion_entries(build_syntax_registry().completion_entries())
    completer.setCompletionPrefix("rg")

    assert completer.proxy_model.rowCount() > 0
    assert completer.proxy_model.index(0, 0).data() == ".如果"

    completer.deleteLater()
    qapp.processEvents()


def test_completion_keeps_multiline_hover_detail(qapp):
    """候选项应保存独立的多行悬停详情，并兼容原有九字段格式。"""
    completer = SmartCompleter()
    detail = "两数相加（Add）\n参数：\n  左值: 整数型\n返回值：整数型"
    completer.set_completion_entries([
        (
            "两数相加", "两数相加", "支持库函数", "将两个整数相加",
            search_keys("两数相加", "Add"), True, "核心支持库", "两数相加（，）", -2,
            detail,
        ),
        ("整数型", "整数型", "数据类型", "32 位整数", search_keys("整数型"), True, "数据类型", "整数型", 0),
    ])

    function = completer.source_model.item(0)
    data_type = completer.source_model.item(1)
    assert function.data(COMPLETION_DETAIL_ROLE) == detail
    assert function.data(Qt.ItemDataRole.ToolTipRole) == "将两个整数相加"
    assert data_type.data(COMPLETION_DETAIL_ROLE) == "32 位整数"
    assert completer.detail_for_name("两数相加") == detail
    assert completer.detail_for_name("Add") == detail
    rich_detail = completer.detail_html_for_name("两数相加")
    assert "background-color:" not in rich_detail
    assert "border:1px" not in rich_detail
    assert "border-bottom:1px solid #5a6570" in rich_detail
    assert "color:#7fc98d" in rich_detail
    assert "color:#4ec9b0" in rich_detail
    assert "参数" in rich_detail
    assert "Add" not in rich_detail

    completer.deleteLater()
    qapp.processEvents()


def test_completion_model_is_shared_for_identical_entries(qapp):
    """同一批候选在多个编辑器中复用预处理模型和详情索引。"""
    entries = [
        (
            "两数相加", "两数相加", "支持库函数", "将两个整数相加",
            search_keys("两数相加", "Add"), True, "核心支持库", "两数相加 (, )", -2,
            "两数相加\n返回值：整数型",
        ),
        ("整数型", "整数型", "数据类型", "32 位整数", search_keys("整数型"), True, "数据类型", "整数型", 0),
    ]
    first = SmartCompleter()
    second = SmartCompleter()

    first.set_completion_entries(entries)
    second.set_completion_entries(entries)

    assert second.source_model is first.source_model
    assert second.detail_for_name("Add") == first.detail_for_name("Add")
    first.setCompletionPrefix("lsxj")
    second.setCompletionPrefix("lsxj")
    assert first.proxy_model.index(0, 0).data() == "两数相加"
    assert second.proxy_model.index(0, 0).data() == "两数相加"

    first.deleteLater()
    second.deleteLater()
    qapp.processEvents()


def test_completion_detail_card_escapes_text_and_colors_fields():
    """详情卡片应着色标题与字段，并转义支持库提供的文本。"""
    detail = format_completion_detail(
        "显示消息（ShowMessage）\n所属支持库：核心<库>\n参数：\n  内容: 文本型；用户输入",
        title="显示消息",
        category="支持库函数",
        parent="核心支持库 · 支持库函数",
    )

    assert "background-color:" not in detail
    assert "border:1px" not in detail
    assert "border-bottom:1px solid #5a6570" in detail
    assert "color:#7fc98d" in detail
    assert "color:#9cb2c8" in detail
    assert "核心&lt;库&gt;" in detail
    assert "核心<库>" not in detail
    assert "ShowMessage" not in detail


def test_completion_detail_hides_internal_english_fields():
    """详情展示过滤英文和内部稳定名称字段。"""
    detail = format_completion_detail(
        "组件方法\n稳定名称：set_text\n英文名称：SetText\n说明：设置文本",
        title="设置文本",
        category="组件方法",
    )

    assert "设置文本" in detail
    assert "set_text" not in detail
    assert "SetText" not in detail
    assert "设置文本" in detail


def test_completion_detail_colors_parameter_and_return_types():
    """参数、返回值和类型字段使用统一的数据类型颜色。"""
    detail = format_completion_detail(
        "处理\n参数：\n  内容: 文本型；用户输入\n返回值：结果 · 逻辑型\n类型：字节集数组",
        title="处理",
        category="函数",
    )

    assert detail.count("color:#4ec9b0") >= 3
    assert "文本型" in detail
    assert "逻辑型" in detail
    assert "字节集数组" in detail


def test_completion_detail_waits_and_only_restarts_after_crossing_rows(qapp):
    """候选详情等待半秒，同一候选行内移动不能重复启动计时。"""
    completer = SmartCompleter()
    completer.set_completion_entries([
        ("函数一", "函数一", "函数", "说明一"),
        ("函数二", "函数二", "函数", "说明二"),
    ])
    popup = completer.popup()
    popup.show()
    qapp.processEvents()
    first = completer.proxy_model.index(0, 0)
    second = completer.proxy_model.index(1, 0)
    completer._schedule_detail(first, QPoint(10, 10))
    assert COMPLETION_DETAIL_DELAY_MS == 500
    assert completer._detail_timer.interval() == COMPLETION_DETAIL_DELAY_MS
    assert completer._detail_timer.isActive()
    assert completer._pending_detail_index.row() == first.row()

    completer._schedule_detail(second, QPoint(10, 40))
    assert completer._detail_timer.isActive()
    assert completer._pending_detail_index.row() == second.row()

    completer._hide_detail()
    assert not completer._pending_detail_index.isValid()
    completer.deleteLater()
    qapp.processEvents()


def test_editor_symbol_hover_reuses_same_target_without_restarting_timer(qapp):
    """正文同一行移动更新提示位置，但不重新启动计时。"""
    editor = CodeEditor()
    editor.set_completion_entries([
        ("变量一", "变量一", "局部变量", "变量说明", ("变量一",), True, "当前函数", "变量一", 0),
    ])
    editor.setPlainText("变量一")
    editor.resize(360, 120)
    editor.show()
    qapp.processEvents()
    class HoverEvent:
        def __init__(self, position):
            self._position = position

        def position(self):
            return self._position

        def globalPosition(self):
            return QPointF(editor.viewport().mapToGlobal(self._position.toPoint()))

    first = editor.cursorRect(QTextCursor(editor.document().firstBlock())).center()
    event = HoverEvent(QPointF(first))
    editor._show_completion_detail_at(event)
    first_timer_id = editor._completion_hover_timer.timerId()
    first_position = QPoint(editor._completion_hover_position)
    moved_event = HoverEvent(QPointF(first + QPoint(35, 2)))
    editor._show_completion_detail_at(moved_event)

    assert editor._completion_hover_timer.interval() == COMPLETION_DETAIL_DELAY_MS
    assert editor._completion_hover_timer.isActive()
    assert editor._completion_hover_timer.timerId() == first_timer_id
    assert editor._completion_hover_position != first_position
    assert editor._completion_hover_position == (
        moved_event.globalPosition().toPoint() + QPoint(6, 10)
    )
    editor.stop_deferred_updates()
    editor.close()


def test_completion_popup_suppresses_native_instant_tooltip(qapp):
    """候选列表不能再由 Qt 原生 ToolTipRole 立即显示旧式提示。"""
    completer = SmartCompleter()
    popup = completer.popup()
    event = QEvent(QEvent.Type.ToolTip)

    assert popup.viewportEvent(event) is True
    assert event.isAccepted()

    completer.deleteLater()
    qapp.processEvents()


def test_completion_tooltip_uses_thin_dark_border(qapp):
    """候选和正文提示统一使用较暗的一像素外沿。"""
    editor = CodeEditor()
    completer = SmartCompleter()
    completer.setWidget(editor)
    completer._configure_popup()

    assert "border: 1px solid #34383d" in COMPLETION_TOOLTIP_STYLE
    assert "border: 1px solid #34373b" in completer.popup().styleSheet()
    assert COMPLETION_TOOLTIP_STYLE in completer.popup().styleSheet()

    completer.deleteLater()
    editor.stop_deferred_updates()
    editor.close()
    editor.deleteLater()
    qapp.processEvents()


def test_branch_connectors_are_short_and_folding_clears_the_block(editor, qapp):
    editor._flow_line_style = "solid"
    editor.setPlainText(".如果（）\n    内容\n否则如果（）\n    内容\n否则（）\n    内容\n如果结束（）\n后续代码")
    qapp.processEvents()
    pixels = _yellow_pixels(editor.viewport().grab().toImage())
    # 流程头保留短横向入口线。条件结束路径会从分支前一条正文开始
    # 收束，因此正文中心可以同时出现主轨道和受控的横向收束段。
    assert sum(y == _middle(editor, 0) for _, y in pixels) >= FLOW_CONNECTOR_LENGTH + 1
    for row in (1, 3, 5):
        xs = [x for x, y in pixels if y == _middle(editor, row)]
        assert xs
        assert max(xs) <= FLOW_CONNECTOR_LENGTH + 2
    # 分支以短横线加右向箭头进入假分支。
    for row in (2, 4):
        xs = [x for x, y in pixels if y == _middle(editor, row)]
        assert len(xs) > 1
        middle = _middle(editor, row)
        tip = max(xs)
        assert (tip, middle) in pixels
        # 抗锯齿边缘不是纯色像素；只检查箭头内部仍有上下实心填充。
        assert any((x, middle - 1) in pixels for x in range(tip - 8, tip))
        assert any((x, middle + 1) in pixels for x in range(tip - 8, tip))
    # 尾部不再绘制横向箭头，只保留位于横线有效段中心的向下箭头。
    tail_middle = _middle(editor, 6)
    tail_xs = [x for x, y in pixels if y == tail_middle]
    flow_offset = FLOW_LANE_OFFSET if editor._external_line_number_area else 0
    text_origin = editor.cursorRect(QTextCursor(editor.document().firstBlock())).left() + flow_offset
    lane_x = text_origin - FLOW_LANE_OFFSET
    expected_tail_x = lane_x + round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE) / 2)
    assert tail_xs == [expected_tail_x]
    assert any(
        y > tail_middle and x in range(tail_xs[0] - 5, tail_xs[0] + 6)
        for x, y in pixels
    )
    assert editor.toggle_flow_fold(0)
    qapp.processEvents()
    assert not _yellow_pixels(editor.viewport().grab().toImage())
    assert editor.toggle_flow_fold(0)
    qapp.processEvents()
    assert _yellow_pixels(editor.viewport().grab().toImage()) == pixels


def test_enter_uses_current_flow_block_indent(editor, qapp):
    editor.setPlainText(".如果（）")
    cursor = editor.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert editor.toPlainText() == ".如果（）\n    "

    editor.insertPlainText(".如果（）")
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert editor.toPlainText().endswith(".如果()\n        ")

    editor.insertPlainText("内容")
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert editor.toPlainText().endswith("内容\n        ")

    editor.insertPlainText(".如果结束（）")
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert editor.toPlainText().endswith(".如果结束()\n    ")


def test_click_and_focus_normalize_current_line_indent(editor, qapp):
    editor.setPlainText("    普通代码（）\n如果（）\n        内容\n        \n如果结束（）\n后续代码")
    editor.setTextCursor(QTextCursor(editor.document().findBlockByNumber(0)))
    first = editor.document().findBlockByNumber(0)
    QTest.mouseClick(editor.viewport(), Qt.MouseButton.LeftButton,
                     pos=editor.cursorRect(QTextCursor(first)).center())
    assert editor.document().findBlockByNumber(0).text() == "普通代码（）"

    blank = editor.document().findBlockByNumber(3)
    cursor = QTextCursor(blank)
    cursor.setPosition(blank.position() + len(blank.text()))
    editor.setTextCursor(cursor)
    QTest.mouseClick(editor.viewport(), Qt.MouseButton.LeftButton, pos=editor.cursorRect().center())
    assert blank.text() == "    "
    assert editor.textCursor().position() - blank.position() == 4


def test_flow_body_cursor_follows_visual_text_and_uses_contrast_color(editor, qapp):
    if not isinstance(editor, CodeEditor):
        pytest.skip("正文表格编辑器不使用流程线视觉光标")
    editor.setPlainText(".如果（）\n        内容\n如果结束（）")
    body = editor.document().findBlockByNumber(1)
    cursor = QTextCursor(body)
    cursor.setPosition(body.position() + len(body.text()))
    editor.setTextCursor(cursor)
    editor.setFocus()
    qapp.processEvents()

    source_rect = editor.cursorRect(cursor)
    visual_rect = editor._visual_cursor_rect()
    assert visual_rect is not None
    shift = editor._aligned_body_shift(body, editor._flow_layout.rows[1])
    assert shift > 0
    assert visual_rect.left() == source_rect.left() - round(shift)

    editor.viewport().repaint()
    image = editor.viewport().grab().toImage()
    cursor_color = QColor(_EDITOR_CURSOR_COLOR)
    assert any(image.pixelColor(x, y) == cursor_color
               for x in range(max(0, visual_rect.left() - 1), visual_rect.left() + 3)
               for y in range(visual_rect.top(), visual_rect.bottom() + 1))


def test_cursor_at_normal_code_start_is_visible_inside_viewport(editor, qapp):
    """普通代码首列的自绘光标不能贴边消失或被裁掉。"""
    if not isinstance(editor, CodeEditor):
        pytest.skip("正文表格编辑器不使用流程线视觉光标")
    editor.setPlainText("普通代码（）")
    editor.setTextCursor(QTextCursor(editor.document().firstBlock()))
    editor.setFocus()
    editor._cursor_visible = True
    qapp.processEvents()
    editor.viewport().repaint()
    image = editor.viewport().grab().toImage()
    cursor_color = QColor(_EDITOR_CURSOR_COLOR)
    rect = editor._visual_cursor_rect()
    assert rect is not None
    assert rect.left() >= 0
    left = max(0, rect.left() - 1)
    assert any(
        image.pixelColor(x, y) == cursor_color
        for x in range(left, min(image.width(), rect.left() + 3))
        for y in range(rect.top(), rect.bottom() + 1)
    )


def test_flow_cursor_keeps_source_indent_when_clicking_and_inserting(editor, qapp):
    if not isinstance(editor, CodeEditor):
        pytest.skip("正文表格编辑器不使用流程线视觉光标")
    editor.setPlainText(".如果（）\n        ABCDEF\n如果结束（）")
    body = editor.document().findBlockByNumber(1)
    source_cursor = QTextCursor(body)
    source_cursor.setPosition(body.position() + 10)
    shift = editor._aligned_body_shift(body, editor._flow_layout.rows[1])
    point = QPoint(editor.cursorRect(source_cursor).left() - round(shift) + 1,
                   editor.cursorRect(source_cursor).center().y())
    QTest.mouseClick(editor.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert body.text() == "        ABCDEF"
    assert editor.textCursor().positionInBlock() == 10

    QTest.keyClicks(editor, "X")
    assert body.text() == "        ABXCDEF"
    assert editor.textCursor().positionInBlock() == 11
    assert editor._visual_cursor_rect().left() == editor.cursorRect().left() - round(shift)


def test_nested_flow_click_maps_when_fixed_column_requires_right_shift(editor, qapp):
    """小字号下内层文字向右补齐后，点击仍应命中原始源码列。"""
    if not isinstance(editor, CodeEditor):
        pytest.skip("正文表格编辑器不使用流程线视觉光标")
    editor.setFont(QFont("Consolas", 6))
    editor.setPlainText(".如果（）\n    .如果（）\n        内容\n    .如果结束（）\n.如果结束（）")
    qapp.processEvents()

    inner = editor.document().findBlockByNumber(1)
    row = editor._flow_layout.rows[1]
    shift = editor._aligned_body_shift(inner, row)
    assert shift < 0
    cursor = QTextCursor(inner)
    cursor.setPosition(inner.position() + len(inner.text()))
    point = QPoint(
        editor.cursorRect(cursor).left() - round(shift),
        editor.cursorRect(cursor).center().y(),
    )
    QTest.mouseClick(editor.viewport(), Qt.MouseButton.LeftButton, pos=point)

    assert editor.textCursor().positionInBlock() == len(inner.text())
    assert editor._visual_cursor_rect().left() == point.x()


@pytest.mark.parametrize("text", ["ABCDEF", "中文测试", "ABC中文DEF", "ab中CD文ef"])
def test_flow_cursor_maps_chinese_and_english_glyph_boundaries(editor, qapp, text):
    """视觉正文中按 Qt 字形边界点击时，插入位置应保持字符间隙一致。"""
    if not isinstance(editor, CodeEditor):
        pytest.skip("正文表格编辑器不使用流程线视觉光标")
    editor.setPlainText(f".如果（）\n        {text}\n如果结束（）")
    qapp.processEvents()
    body = editor.document().findBlockByNumber(1)
    shift = editor._aligned_body_shift(body, editor._flow_layout.rows[1])
    source_indent = len(body.text()) - len(body.text().lstrip())

    for index in range(len(text) + 1):
        original = body.text()
        cursor = QTextCursor(body)
        cursor.setPosition(body.position() + source_indent + index)
        source_x = editor.cursorRect(cursor).left()
        point = QPoint(round(source_x - shift) + 1, editor.cursorRect(cursor).center().y())
        QTest.mouseClick(editor.viewport(), Qt.MouseButton.LeftButton, pos=point)
        assert editor.textCursor().positionInBlock() == source_indent + index

        QTest.keyClicks(editor, "X")
        expected = original[:source_indent + index] + "X" + original[source_indent + index:]
        assert body.text() == expected

        # 下一轮以未修改的原文重新计算字形边界，避免把前一次插入的字符
        # 当成测试输入位置的一部分。
        editor.setPlainText(f".如果（）\n        {text}\n如果结束（）")
        qapp.processEvents()
        body = editor.document().findBlockByNumber(1)
        shift = editor._aligned_body_shift(body, editor._flow_layout.rows[1])


def test_flow_selection_maps_both_visual_endpoints_and_cursor_blinks(editor, qapp):
    if not isinstance(editor, CodeEditor):
        pytest.skip("正文表格编辑器不使用流程线视觉光标")
    editor.setPlainText(".如果（）\n        ABCDEF\n如果结束（）")
    body = editor.document().findBlockByNumber(1)
    start = QTextCursor(body)
    start.setPosition(body.position() + 8)
    end = QTextCursor(body)
    end.setPosition(body.position() + len(body.text()))
    shift = editor._aligned_body_shift(body, editor._flow_layout.rows[1])
    start_point = QPoint(editor.cursorRect(start).left() - round(shift) + 1,
                         editor.cursorRect(start).center().y())
    end_point = QPoint(editor.cursorRect(end).left() - round(shift) + 1,
                       editor.cursorRect(end).center().y())
    QTest.mousePress(editor.viewport(), Qt.MouseButton.LeftButton, pos=start_point)
    QTest.mouseMove(editor.viewport(), end_point, delay=20)
    QTest.mouseRelease(editor.viewport(), Qt.MouseButton.LeftButton, pos=end_point)
    assert editor.textCursor().selectionStart() == body.position() + 8
    assert editor.textCursor().selectionEnd() == body.position() + len(body.text())
    assert editor.textCursor().selectedText() == "ABCDEF"

    editor.setTextCursor(QTextCursor(body))
    editor.setFocus()
    editor._cursor_visible = True
    editor._toggle_cursor_visibility()
    assert not editor._cursor_visible
    editor._toggle_cursor_visibility()
    assert editor._cursor_visible
    assert editor._cursor_blink_timer.isActive()


def test_multiline_selection_does_not_leave_marker_at_source_line_end(editor, qapp):
    if not isinstance(editor, CodeEditor):
        pytest.skip("正文表格编辑器不使用流程线视觉选区")
    editor.setPlainText(".如果（）\n        ABCDEF\n如果结束（）")
    editor.selectAll()
    editor.setFocus()
    qapp.processEvents()

    body = editor.document().findBlockByNumber(1)
    end = QTextCursor(body)
    end.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    source_end = editor.cursorRect(end)
    shift = round(editor._aligned_body_shift(body, editor._flow_layout.rows[1]))
    assert shift > 0

    image = editor.viewport().grab().toImage()
    background = editor._flow_text_background(body, editor.viewport().palette())
    y = source_end.center().y()
    # 原始源码行尾已经被视觉左移，不应继续残留一个选区换行标记。
    assert all(image.pixelColor(x, y) == background
               for x in range(source_end.left(), source_end.left() + 3))


def test_multiline_paste_rebases_indent_and_keeps_cursor_at_inserted_text(editor, qapp):
    if not isinstance(editor, CodeEditor):
        pytest.skip("正文表格编辑器不使用流程线视觉光标")
    editor.setPlainText(".如果（）\n        ABCDEF\n如果结束（）")
    body = editor.document().findBlockByNumber(1)
    cursor = QTextCursor(body)
    cursor.setPosition(body.position() + 8)
    editor.setTextCursor(cursor)

    mime = QMimeData()
    mime.setText("  A  \n    B   ")
    editor.insertFromMimeData(mime)

    assert editor.toPlainText() == ".如果（）\n        A\n          BABCDEF\n如果结束（）"
    assert editor.textCursor().blockNumber() == 2
    assert editor.textCursor().positionInBlock() == 11
    assert all(block.text().rstrip() == block.text()
               for block in (editor.document().findBlockByNumber(index)
                             for index in range(editor.blockCount())))


def test_paste_blank_rows_keep_only_flow_indent_placeholder(editor, qapp):
    if not isinstance(editor, CodeEditor):
        pytest.skip("正文表格编辑器不使用流程线视觉光标")
    editor.setPlainText(".如果（）\n    内容")
    block = editor.document().findBlockByNumber(1)
    cursor = QTextCursor(block)
    cursor.setPosition(block.position() + len(block.text()))
    editor.setTextCursor(cursor)

    mime = QMimeData()
    mime.setText("\n  下一行  \n")
    editor.insertFromMimeData(mime)

    lines = editor.toPlainText().split("\n")
    assert lines[1] == "    内容"
    assert lines[2] == "    下一行"
    assert lines[3] == "    "


def test_focus_does_not_rewrite_cpp_embed_or_comments(editor, qapp):
    editor.setPlainText("#嵌入C开始\n        if (ready) {\n        }\n#嵌入C结束\n    // 注释\n    普通代码（）")
    for row in range(6):
        block = editor.document().findBlockByNumber(row)
        editor.setTextCursor(QTextCursor(block))
        QTest.mouseClick(editor.viewport(), Qt.MouseButton.LeftButton,
                         pos=editor.cursorRect().center())
    assert editor.document().findBlockByNumber(1).text() == "        if (ready) {"
    assert editor.document().findBlockByNumber(4).text() == "    // 注释"
    assert editor.document().findBlockByNumber(5).text() == "普通代码（）"


def test_enter_normalizes_current_line_before_inserting_next_line(editor, qapp):
    editor.setPlainText("    普通代码（）")
    cursor = QTextCursor(editor.document().firstBlock())
    cursor.movePosition(QTextCursor.MoveOperation.End)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert editor.toPlainText() == "普通代码（）\n"


def test_backspace_and_delete_stop_at_flow_indent(editor, qapp):
    editor.setPlainText(".如果（）\n    如果（）\n            内容")
    block = editor.document().findBlockByNumber(2)
    cursor = QTextCursor(block)
    cursor.setPosition(block.position() + 12)
    editor.setTextCursor(cursor)
    for _ in range(4):
        QTest.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.document().findBlockByNumber(2).text().startswith("        ")
    QTest.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.document().findBlockByNumber(2).text().startswith("        ")

    cursor = QTextCursor(editor.document().findBlockByNumber(2))
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Delete)
    assert editor.document().findBlockByNumber(2).text().startswith("        ")

    editor.setPlainText("普通代码")
    cursor = editor.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.toPlainText() == "普通代"


@pytest.mark.parametrize("key", [Qt.Key.Key_Backspace, Qt.Key.Key_Delete])
def test_character_delete_reuses_flow_layout(editor, monkeypatch, key):
    lines = ["普通代码（）"] * 1200
    lines[600:604] = [".如果（）", "    真分支（）", "否则（）", "如果结束（）"]
    lines[-1] = "末尾内容"
    editor.setPlainText("\n".join(lines))
    block = editor.document().lastBlock()
    cursor = QTextCursor(block)
    if key == Qt.Key.Key_Delete:
        cursor.setPosition(block.position())
    else:
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    original = code_editor_module.build_flow_guides
    build_count = 0

    def counted_build(source_lines):
        nonlocal build_count
        build_count += 1
        return original(source_lines)

    monkeypatch.setattr(code_editor_module, "build_flow_guides", counted_build)
    QTest.keyClick(editor, key)

    assert build_count == 0


def test_enter_rebuilds_flow_layout_once(editor, monkeypatch):
    editor.setPlainText("\n".join(["普通代码（）"] * 1200))
    cursor = QTextCursor(editor.document().lastBlock())
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)
    original = code_editor_module.build_flow_guides
    build_count = 0

    def counted_build(source_lines):
        nonlocal build_count
        build_count += 1
        return original(source_lines)

    monkeypatch.setattr(code_editor_module, "build_flow_guides", counted_build)
    QTest.keyClick(editor, Qt.Key.Key_Return)

    assert build_count == 1


def test_editing_collapsed_flow_expands_hidden_rows(editor, qapp):
    editor.setPlainText(".如果（）\n    内容\n如果结束（）")
    assert editor.toggle_flow_fold(0)
    assert not editor.document().findBlockByNumber(1).isVisible()
    cursor = QTextCursor(editor.document().firstBlock())
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClicks(editor, "x")
    qapp.processEvents()

    assert not editor._collapsed_flow_starts
    assert editor.document().findBlockByNumber(1).isVisible()


def test_extra_body_indent_is_used_by_following_enter(editor):
    editor.setPlainText(".如果（）\n    内容")
    block = editor.document().findBlockByNumber(1)
    cursor = QTextCursor(block)
    cursor.setPosition(block.position())
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Tab)
    cursor = QTextCursor(editor.document().findBlockByNumber(1))
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Return)

    assert editor.document().lastBlock().text() == "        "


@pytest.mark.parametrize("source,row,column,expected", [
    ("", 0, 0, "\n"),
    (".如果（）\n    \n    ", 2, 4, ".如果（）\n    \n    \n    "),
    (".如果（）\n    内容\n否则（）", 2, 4, ".如果（）\n    内容\n否则（）\n    "),
    (".如果（）\n    内容\n否则如果（）", 2, 6, ".如果（）\n    内容\n否则如果（）\n    "),
    (".如果（）\n    如果（）\n        如果结束（）", 2, 14,
     ".如果（）\n    如果（）\n    如果结束（）\n    "),
    (".如果（）\n    如果结束（）", 1, 10, ".如果（）\n如果结束（）\n"),
    (".如果（）\n    内容", 1, 2, ".如果（）\n  \n    内容"),
    (".如果（）\n    内容", 1, 0, ".如果（）\n\n    内容"),
    (".如果（）\n    左右", 1, 5, ".如果（）\n    左\n    右"),
    (".如果（）\n\t.如果（）\n\t\t内容", 2, 4, ".如果（）\n\t.如果（）\n\t\t内容\n        "),
    ("普通代码\n  // 如果（）", 1, 9, "普通代码\n  // 如果（）\n  "),
])
def test_newline_handles_blank_branch_split_and_tab_indent(editor, source, row, column, expected):
    editor.setPlainText(source)
    block = editor.document().findBlockByNumber(row)
    cursor = QTextCursor(block)
    cursor.setPosition(block.position() + column)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert editor.toPlainText() == expected
    editor.undo()
    assert editor.toPlainText() == source


@pytest.mark.parametrize("key,modifier,column", [
    (Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier, 0),
    (Qt.Key.Key_Backspace, Qt.KeyboardModifier.ControlModifier, 8),
    (Qt.Key.Key_Delete, Qt.KeyboardModifier.ControlModifier, 0),
])
def test_empty_nested_line_keeps_its_boundary(editor, key, modifier, column):
    source = ".如果（）\n    如果（）\n        "
    editor.setPlainText(source)
    block = editor.document().findBlockByNumber(2)
    cursor = QTextCursor(block)
    cursor.setPosition(block.position() + column)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, key, modifier)
    assert editor.toPlainText() == source


@pytest.mark.parametrize("column", [0, 4])
def test_body_backspace_deletes_blank_flow_line_and_moves_to_previous_row(qapp, column):
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    editor = PlainBodyEditor(SubroutineEditor(document, routine.id))
    source = ".如果（）\n    内容\n    \n如果结束（）"
    editor.setPlainText(source)
    block = editor.document().findBlockByNumber(2)
    cursor = QTextCursor(block)
    cursor.setPosition(block.position() + column)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Backspace)

    assert editor.toPlainText() == ".如果（）\n    内容\n如果结束（）"
    assert editor.textCursor().blockNumber() == 1
    assert editor.textCursor().positionInBlock() == len("    内容")
    editor.undo()
    assert editor.toPlainText() == source
    editor.stop_deferred_updates()
    editor.close()


def test_embedded_body_blank_line_backspace_skips_hidden_branch_row(qapp):
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    editor = PlainBodyEditor(
        SubroutineEditor(document, routine.id), embedded=True
    )
    editor.setPlainText(
        ".如果（）\n    真分支（）\n.否则（）\n    \n    假分支（）\n.如果结束（）"
    )
    blank = editor.document().findBlockByNumber(3)
    cursor = QTextCursor(blank)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Backspace)

    assert editor.toPlainText().splitlines() == [
        "如果（）", "真分支（）", "否则（）", "假分支（）", "如果结束（）",
    ]
    assert editor.to_source_text().splitlines() == [
        ".如果 ()", "    真分支（）", ".否则", "    假分支（）", ".如果结束",
    ]
    # “否则”仍是物理行 2，但实际隐藏；光标应回到上一条可见真分支正文。
    assert editor.textCursor().blockNumber() == 1
    editor.stop_deferred_updates()
    editor.close()


@pytest.mark.parametrize("key", [Qt.Key.Key_Backspace, Qt.Key.Key_Delete])
def test_embedded_body_flow_head_can_edit_and_keep_valid_structure(qapp, key):
    """流程头当前行允许删除字符，离行后格式完整时保留整组结构。"""
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    editor = PlainBodyEditor(
        SubroutineEditor(document, routine.id), embedded=True
    )
    source = (
        ".如果（真）\n"
        "    真分支（）\n"
        ".否则（）\n"
        "    假分支（）\n"
        ".如果结束（）"
    )
    editor.setPlainText(source)
    head = editor.document().firstBlock()
    cursor = QTextCursor(head)
    cursor.setPosition(
        head.position() + len("如果（真")
        if key == Qt.Key.Key_Backspace
        else head.position() + len("如果（")
    )
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, key)

    assert head.text() == "如果 ()"
    assert not editor.document().findBlockByNumber(2).isVisible()
    assert not editor.document().findBlockByNumber(4).isVisible()
    editor.setTextCursor(QTextCursor(editor.document().findBlockByNumber(1)))
    qapp.processEvents()

    assert editor.to_source_text().splitlines() == [
        ".如果 ()", "    真分支（）", ".否则", "    假分支（）", ".如果结束",
    ]
    assert not editor.document().findBlockByNumber(2).isVisible()
    assert not editor.document().findBlockByNumber(4).isVisible()
    editor.stop_deferred_updates()
    editor.close()


def test_invalid_embedded_flow_head_removes_structure_after_cursor_leaves(qapp):
    """流程头格式不完整时，离开当前行才删除结构行并保留块内代码。"""
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    editor = PlainBodyEditor(
        SubroutineEditor(document, routine.id), embedded=True
    )
    source = (
        ".如果（条件）\n"
        "    真分支（）\n"
        ".否则（）\n"
        "    假分支（）\n"
        ".如果结束（）\n"
        "后续代码（）"
    )
    editor.setPlainText(source)
    head = editor.document().firstBlock()
    cursor = QTextCursor(head)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Backspace)

    # 当前行仍有光标时只编辑文本，不提前删除流程或显示隐藏结构行。
    assert head.text() == "如果 (条件"
    assert editor.blockCount() == 6
    assert not editor.document().findBlockByNumber(2).isVisible()
    assert not editor.document().findBlockByNumber(4).isVisible()

    editor.setTextCursor(QTextCursor(editor.document().findBlockByNumber(1)))
    qapp.processEvents()

    assert editor.toPlainText().splitlines() == [
        "真分支（）",
        "假分支（）",
        "后续代码（）",
    ]
    assert editor.blockCount() == 3
    editor.stop_deferred_updates()
    editor.close()


def test_invalid_outer_flow_head_keeps_nested_flow_and_body_code(qapp):
    """删除外层结构时，作为块内代码的嵌套流程必须完整保留。"""
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    editor = PlainBodyEditor(
        SubroutineEditor(document, routine.id), embedded=True
    )
    editor.setPlainText(
        ".如果（外层）\n"
        "    外层正文（）\n"
        "    .如果（内层）\n"
        "        内层正文（）\n"
        "    .否则（）\n"
        "        内层假分支（）\n"
        "    .如果结束（）\n"
        ".否则（）\n"
        "    外层假分支（）\n"
        ".如果结束（）"
    )
    head = editor.document().firstBlock()
    cursor = QTextCursor(head)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Backspace)
    editor.setTextCursor(QTextCursor(editor.document().findBlockByNumber(1)))
    qapp.processEvents()

    assert editor.toPlainText().splitlines() == [
        "外层正文（）",
        "如果（内层）",
        "内层正文（）",
        "否则（）",
        "内层假分支（）",
        "如果结束（）",
        "外层假分支（）",
    ]
    assert editor.to_source_text().splitlines() == [
        "外层正文（）",
        ".如果 (内层)",
        "    内层正文（）",
        ".否则",
        "    内层假分支（）",
        ".如果结束",
        "外层假分支（）",
    ]
    nested_start = editor.document().findBlockByNumber(1)
    nested_branch = editor.document().findBlockByNumber(3)
    nested_tail = editor.document().findBlockByNumber(5)
    assert nested_start.isVisible()
    assert not nested_branch.isVisible()
    assert not nested_tail.isVisible()
    editor.stop_deferred_updates()
    editor.close()


def test_invalid_inner_flow_head_reformats_only_inner_body(qapp):
    """内层流程失效后只提升内层正文，外层代码继续保持所属层级。"""
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    editor = PlainBodyEditor(
        SubroutineEditor(document, routine.id), embedded=True
    )
    editor.setPlainText(
        ".如果（外层）\n"
        "    .如果（内层）\n"
        "        内层正文（）\n"
        "    .否则（）\n"
        "        内层假分支（）\n"
        "    .如果结束（）\n"
        "    外层后续（）\n"
        ".如果结束（）"
    )
    inner_head = editor.document().findBlockByNumber(1)
    cursor = QTextCursor(inner_head)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Backspace)
    editor.setTextCursor(QTextCursor(editor.document().findBlockByNumber(2)))
    qapp.processEvents()

    assert editor.toPlainText().splitlines() == [
        "如果（外层）",
        "内层正文（）",
        "内层假分支（）",
        "外层后续（）",
        "如果结束（）",
    ]
    assert editor.to_source_text().splitlines() == [
        ".如果 (外层)",
        "    内层正文（）",
        "    内层假分支（）",
        "    外层后续（）",
        ".如果结束",
    ]
    assert not editor.document().findBlockByNumber(4).isVisible()
    editor.stop_deferred_updates()
    editor.close()


def test_invalid_flow_head_reformats_tab_indented_body_and_blank_line(qapp):
    """流程外壳移除后，制表符缩进和空白占位也统一提升一级。"""
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    editor = PlainBodyEditor(
        SubroutineEditor(document, routine.id), embedded=True
    )
    editor.setPlainText(
        ".如果（条件）\n"
        "\t真分支（）\n"
        "\t\n"
        ".否则（）\n"
        "\t假分支（）\n"
        ".如果结束（）"
    )
    head = editor.document().firstBlock()
    cursor = QTextCursor(head)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Backspace)
    editor.setTextCursor(QTextCursor(editor.document().findBlockByNumber(1)))
    qapp.processEvents()

    assert editor.toPlainText().splitlines() == [
        "真分支（）",
        "",
        "假分支（）",
    ]
    editor.stop_deferred_updates()
    editor.close()


def test_invalid_embedded_flow_head_is_validated_when_editor_loses_focus(qapp):
    """编辑框失焦也应提交流程头校验，不能留下破损结构。"""
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    editor = PlainBodyEditor(
        SubroutineEditor(document, routine.id), embedded=True
    )
    editor.setPlainText(
        ".如果（条件）\n"
        "    真分支（）\n"
        ".否则（）\n"
        "    假分支（）\n"
        ".如果结束（）"
    )
    editor.show()
    editor.setFocus()
    qapp.processEvents()
    assert editor.hasFocus()
    head = editor.document().firstBlock()
    cursor = QTextCursor(head)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Backspace)

    editor.clearFocus()
    qapp.processEvents()

    assert editor.toPlainText().splitlines() == [
        "真分支（）",
        "假分支（）",
    ]
    editor.stop_deferred_updates()
    editor.close()


@pytest.mark.parametrize("key", [Qt.Key.Key_Backspace, Qt.Key.Key_Delete])
def test_embedded_body_multiline_selection_can_delete_hidden_structure(qapp, key):
    """多行选区跨过隐藏结构节点时，删除键仍应执行标准选区删除。"""
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    editor = PlainBodyEditor(
        SubroutineEditor(document, routine.id), embedded=True
    )
    editor.setPlainText(
        ".如果（）\n"
        "    真分支（）\n"
        ".否则（）\n"
        "    假分支（）\n"
        ".如果结束（）\n"
        "后续代码（）"
    )
    first = editor.document().findBlockByNumber(1)
    last = editor.document().findBlockByNumber(3)
    cursor = QTextCursor(first)
    cursor.setPosition(last.position() + len(last.text()), QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, key)
    qapp.processEvents()

    assert editor.toPlainText().splitlines() == [
        "如果（）",
        "",
        "如果结束（）",
        "后续代码（）",
    ]
    editor.undo()
    qapp.processEvents()
    assert editor.toPlainText().splitlines() == [
        "如果（）",
        "真分支（）",
        "否则（）",
        "假分支（）",
        "如果结束（）",
        "后续代码（）",
    ]
    assert editor.to_source_text().splitlines() == [
        ".如果 ()",
        "    真分支（）",
        ".否则",
        "    假分支（）",
        ".如果结束",
        "后续代码（）",
    ]
    editor.stop_deferred_updates()
    editor.close()


def test_embedded_body_select_all_backspace_deletes_all_rows(qapp):
    """全选属于明确的多行编辑，结构保护不能阻止退格删除。"""
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    editor = PlainBodyEditor(
        SubroutineEditor(document, routine.id), embedded=True
    )
    editor.setPlainText(
        ".如果（）\n"
        "    真分支（）\n"
        ".否则（）\n"
        "    假分支（）\n"
        ".如果结束（）"
    )
    editor.selectAll()

    QTest.keyClick(editor, Qt.Key.Key_Backspace)

    assert editor.toPlainText() == ""
    editor.stop_deferred_updates()
    editor.close()


def test_top_level_blank_line_keeps_standard_backspace_behavior(qapp):
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    editor = PlainBodyEditor(SubroutineEditor(document, routine.id))
    editor.setPlainText("普通代码（）\n\n后续代码（）")
    editor.setTextCursor(QTextCursor(editor.document().findBlockByNumber(1)))

    QTest.keyClick(editor, Qt.Key.Key_Backspace)

    assert editor.toPlainText() == "普通代码（）\n后续代码（）"
    assert editor.textCursor().blockNumber() == 0
    editor.stop_deferred_updates()
    editor.close()


def test_generic_code_editor_does_not_enable_block_blank_line_rule(qapp):
    editor = CodeEditor(show_flow_guides=True)
    source = ".如果（）\n    内容\n    \n如果结束（）"
    editor.setPlainText(source)
    block = editor.document().findBlockByNumber(2)
    cursor = QTextCursor(block)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Backspace)

    assert editor.toPlainText() == source
    editor.stop_deferred_updates()
    editor.close()


@pytest.mark.parametrize("key,modifier", [
    (Qt.Key.Key_Backspace, Qt.KeyboardModifier.NoModifier),
    (Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier),
    (Qt.Key.Key_Backspace, Qt.KeyboardModifier.ControlModifier),
])
def test_deleting_selected_indent_keeps_block_but_can_remove_text(editor, key, modifier):
    source = ".如果（）\n    如果（）\n        内容"
    editor.setPlainText(source)
    block = editor.document().findBlockByNumber(2)
    cursor = QTextCursor(block)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, key, modifier)
    assert editor.toPlainText() == ".如果（）\n    如果（）\n        "
    editor.undo()
    assert editor.toPlainText() == source
    # 明确选中整个代码块仍可删除，避免结构保护阻断正常重构。
    editor.selectAll()
    QTest.keyClick(editor, key)
    assert editor.toPlainText() == ""


def test_delete_handles_tabs_extra_indent_and_line_joins(editor):
    editor.setPlainText(".如果（）\n\t.如果（）\n\t\t内容")
    block = editor.document().findBlockByNumber(2)
    cursor = QTextCursor(block)
    cursor.setPosition(block.position() + 2)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Backspace)
    assert block.text() == "\t\t内容"
    editor.setPlainText(".如果（）\n    如果（）\n            内容")
    block = editor.document().findBlockByNumber(2)
    cursor = QTextCursor(block)
    cursor.setPosition(block.position() + 12)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Backspace, Qt.KeyboardModifier.ControlModifier)
    assert block.text() == "        内容"
    cursor = QTextCursor(editor.document().findBlockByNumber(1))
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Delete)
    assert editor.blockCount() == 3
    editor.setPlainText("普通\n代码")
    editor.setTextCursor(QTextCursor(editor.document().findBlockByNumber(1)))
    QTest.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.toPlainText() == "普通代码"


def test_enter_replaces_selection_using_its_start_block(editor):
    editor.setPlainText(".如果（）\n    内容\n如果结束（）")
    cursor = QTextCursor(editor.document().findBlockByNumber(1))
    cursor.setPosition(cursor.position() + 4)
    cursor.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert editor.toPlainText() == ".如果（）\n    \n    "


@pytest.mark.parametrize("font_size", [10, 13])
def test_arrows_leave_clear_gap_at_deep_indents(editor, qapp, font_size):
    editor._flow_line_style = "solid"
    editor.setFont(QFont("Consolas", font_size))
    lines = ["    " * level + ".如果（）" for level in range(8)]
    lines += ["                                内容"]
    lines += ["    " * level + ".如果结束（）" for level in reversed(range(8))]
    editor.setPlainText("\n".join(lines))
    qapp.processEvents()
    pixels = _yellow_pixels(editor.viewport().grab().toImage())
    for row, line in enumerate(lines):
        block = editor.document().findBlockByNumber(row)
        cursor = QTextCursor(block)
        cursor.setPosition(block.position() + len(line) - len(line.lstrip()))
        row_layout = editor._flow_layout.rows[row]
        flow_offset = FLOW_LANE_OFFSET if editor._external_line_number_area else 0
        text_x = (
            editor.cursorRect(cursor).left()
            + flow_offset
            - round(editor._aligned_body_shift(block, row_layout))
        )
        xs = [x for x, y in pixels if y == _middle(editor, row)]
        assert xs
        assert text_x - max(xs) >= max(2, FLOW_TEXT_GAP - 2)
        if row_layout.role == "start":
            # 每层流程头都必须保留完整横向连接；父轨道和尾部纵线可能
            # 同时出现在本行，因此不能用本行最右像素反推连接区间。
            lane_level = dict(row_layout.lane_visual_levels)[row_layout.lane]
            text_origin = (
                editor.cursorRect(QTextCursor(editor.document().firstBlock())).left()
                + flow_offset
            )
            lane_x = text_origin + (lane_level - 1) * FLOW_LANE_OFFSET
            assert set(range(lane_x, lane_x + FLOW_CONNECTOR_LENGTH + 1)) <= set(xs)


def test_gutter_clicks_and_scrolling_preserve_line_mapping(editor, qapp):
    source = "\n".join([".如果（）", *["    信息框（1）" for _ in range(70)], ".如果结束（）", "后续代码"])
    editor.setPlainText(source)
    editor.set_line_number_origin(100)
    editor.resize(360, 180)
    qapp.processEvents()
    requested = []
    editor.breakpoint_requested.connect(requested.append)
    first_y = _middle(editor, 0)
    QTest.mouseClick(editor.line_number_area, Qt.MouseButton.LeftButton, pos=QPoint(10, first_y))
    assert requested == [100]
    QTest.mouseClick(editor.line_number_area, Qt.MouseButton.LeftButton,
                     pos=QPoint(editor.line_number_area.width() - 4, first_y))
    assert editor.visible_block_count() == 2
    qapp.processEvents()
    QTest.mouseClick(editor.line_number_area, Qt.MouseButton.LeftButton, pos=QPoint(10, _middle(editor, 72)))
    assert requested == [100, 172]
    editor.toggle_flow_fold(0)
    cursor = QTextCursor(editor.document().findBlockByNumber(30))
    editor.setTextCursor(cursor)
    editor.centerCursor()
    qapp.processEvents()
    assert editor.firstVisibleBlock().blockNumber() > 0
    row = editor.firstVisibleBlock().blockNumber() + 1
    QTest.mouseClick(editor.line_number_area, Qt.MouseButton.LeftButton, pos=QPoint(10, _middle(editor, row)))
    assert requested[-1] == 100 + row
    pixels = _yellow_pixels(editor.viewport().grab().toImage())
    assert pixels
    # 部分刷新和全量刷新必须使用同一坐标系，滚动不能留下旧线或断线。
    editor.viewport().repaint(QRect(0, 30, editor.viewport().width(), 40))
    assert _yellow_pixels(editor.viewport().grab().toImage()) == pixels


def test_end_if_connector_has_centered_vertical_stem(editor, qapp):
    """如果结束横线中心应在当前行内绘制向下纵线和箭头。"""
    editor._flow_line_style = "solid"
    editor.setPlainText(".如果（）\n    内容\n.如果结束（）")
    qapp.processEvents()
    pixels = _yellow_pixels(editor.viewport().grab().toImage())

    tail = editor.document().findBlockByNumber(2)
    tail_top = round(
        editor.blockBoundingGeometry(tail).translated(editor.contentOffset()).top()
    )
    tail_middle = tail_top + editor.fontMetrics().height() // 2
    flow_offset = FLOW_LANE_OFFSET if editor._external_line_number_area else 0
    text_origin = editor.cursorRect(QTextCursor(editor.document().firstBlock())).left() + flow_offset
    lane_x = text_origin - FLOW_LANE_OFFSET
    stem_x = lane_x + round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE) / 2)

    tail_bottom = tail_top + round(editor.blockBoundingRect(tail).height())
    assert any((stem_x, y) in pixels for y in range(tail_middle, tail_bottom))
    assert any((stem_x, y) in pixels for y in range(tail_bottom - 2, tail_bottom))
    assert any(
        (stem_x, y) in pixels
        for y in range(tail_bottom, min(tail_bottom + 3, editor.height()))
    )
    assert all(
        (stem_x, y) not in pixels
        for y in range(tail_bottom + 3, min(tail_bottom + 5, editor.height()))
    )
    assert (stem_x, tail_middle - 2) not in pixels
    assert (stem_x - 1, tail_middle + 2) not in pixels
    assert (stem_x + 1, tail_middle + 2) not in pixels


def test_flow_head_vertical_line_starts_at_horizontal_connector(editor, qapp):
    """如果头部竖线从横线中心开始，不能向头部上方冒出线头。"""
    editor._flow_line_style = "solid"
    editor.setPlainText(".如果（）\n    内容\n.如果结束（）")
    qapp.processEvents()
    pixels = _yellow_pixels(editor.viewport().grab().toImage())
    head_middle = _middle(editor, 0)
    flow_offset = FLOW_LANE_OFFSET if editor._external_line_number_area else 0
    text_origin = editor.cursorRect(QTextCursor(editor.document().firstBlock())).left() + flow_offset
    lane_x = text_origin - FLOW_LANE_OFFSET

    assert (lane_x, head_middle - 1) not in pixels
    assert (lane_x, head_middle) in pixels
    assert (lane_x, head_middle + 1) in pixels


def test_large_document_repaint_only_reads_visible_visual_indents(qapp, monkeypatch):
    """验证滚动绘制不会为可见行递归回溯整份大型文档。"""
    editor = CodeEditor(show_flow_guides=True)
    editor.resize(600, 300)
    source = "\n".join(
        ".如果（）" if index % 20 == 0 else "如果结束（）" if index % 20 == 19 else "    内容"
        for index in range(5000)
    )
    editor.setPlainText(source)
    editor.show()
    qapp.processEvents()
    calls = 0
    original = editor._flow_visual_indent

    def counted(block_number, row):
        nonlocal calls
        calls += 1
        return original(block_number, row)

    monkeypatch.setattr(editor, "_flow_visual_indent", counted)
    scrollbar = editor.verticalScrollBar()
    scrollbar.setValue(scrollbar.maximum() // 2)
    editor.viewport().repaint()
    qapp.processEvents()

    # 300px 视口仅显示约 20 行，允许少量重叠刷新，但不能与 5,000 行总量相关。
    assert calls < 100
    editor.close()
    editor.deleteLater()
    qapp.processEvents()


def test_scrolled_else_branch_keeps_cached_closing_stem(qapp):
    """滚动到假分支中部时，右侧收束线不能依赖视口上方的“否则”行。"""
    editor = CodeEditor(show_flow_guides=True)
    editor._flow_line_style = "solid"
    editor.resize(520, 180)
    lines = [".如果（）"]
    lines.extend(f"    真分支{index}（）" for index in range(80))
    lines.append(".否则（）")
    lines.extend(f"    假分支{index}（）" for index in range(80))
    lines.extend([".如果结束（）", "后续代码（）"])
    editor.setPlainText("\n".join(lines))
    editor.show()
    qapp.processEvents()

    probe_row = 121
    editor.setTextCursor(QTextCursor(editor.document().findBlockByNumber(probe_row)))
    editor.centerCursor()
    qapp.processEvents()
    assert editor.firstVisibleBlock().blockNumber() > 81
    assert editor._flow_layout.rows[probe_row].closing_lanes_before == (0,)

    image = editor.viewport().grab().toImage()
    yellow = QColor("#ffb000")
    text_origin = editor.cursorRect(QTextCursor(editor.document().firstBlock())).left()
    lane_x = text_origin - FLOW_LANE_OFFSET
    stem_x = lane_x + round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE) / 2)
    colored_stem_rows = sum(
        image.pixelColor(stem_x, y) == yellow
        for y in range(1, image.height() - 1)
    )
    colored_old_lane_rows = sum(
        image.pixelColor(lane_x, y) == yellow
        for y in range(1, image.height() - 1)
    )
    assert colored_stem_rows >= image.height() - editor.fontMetrics().height() - 4
    assert colored_old_lane_rows == 0

    editor.close()
    editor.deleteLater()
    qapp.processEvents()


def test_end_if_vertical_stem_keeps_configured_dot_style(qapp, monkeypatch):
    """如果结束的纵线不能在尾部临时切换为实线。"""
    editor = CodeEditor(show_flow_guides=True)
    editor._flow_line_style = "dot"
    editor.resize(420, 180)
    editor.setPlainText(".如果（）\n    内容\n.如果结束（）")
    editor.show()
    qapp.processEvents()

    observed_styles = []
    original = __import__("ui.code_editor", fromlist=["paint_flow_connector"]).paint_flow_connector

    def capture_style(painter, geometry, color, *, draw_shaft=True, draw_stem=True):
        if geometry.stem is not None and geometry.down_arrow:
            observed_styles.append(painter.pen().style())
        return original(
            painter,
            geometry,
            color,
            draw_shaft=draw_shaft,
            draw_stem=draw_stem,
        )

    monkeypatch.setattr("ui.code_editor.paint_flow_connector", capture_style)
    editor.viewport().repaint()
    qapp.processEvents()

    assert observed_styles
    assert set(observed_styles) == {Qt.PenStyle.DotLine}
    editor.close()
    editor.deleteLater()
    qapp.processEvents()

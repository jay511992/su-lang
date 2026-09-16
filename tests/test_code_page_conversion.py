import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from state.document import ProjectDocument
from ui.code_page import CodePage


def test_source_and_table_modes_round_trip_flow_commands():
    """源码解析到表格后，表格修改仍能完整转换回源码。"""
    app = QApplication.instance() or QApplication([])
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    page = CodePage(document, routine.id)
    try:
        assert page.set_mode("source")
        source = page.source_editor.toPlainText()
        original_body = page.structured.blocks[routine.id].body.toPlainText()
        source_with_flow = source.replace(
            original_body,
            ".如果（）\n    a\n.否则（）\n    b\n.如果结束（）",
            1,
        )
        page.source_editor.setPlainText(source_with_flow)
        assert page.set_mode("table")

        body = page.structured.blocks[routine.id].body
        assert body.toPlainText().splitlines() == [
            ".如果（）", "    a", ".否则（）", "    b", ".如果结束（）",
        ]
        # 表格编辑器内部允许使用结构化命令名，不要求用户手工输入前导点。
        body.setPlainText("如果（）\n    c\n否则\n    d\n如果结束")
        assert page.set_mode("source")
        converted = page.source_editor.toPlainText()
        assert ".如果（）" in converted
        assert ".否则" in converted
        assert ".如果结束" in converted

        assert page.set_mode("table")
        assert page.structured.blocks[routine.id].body.toPlainText().splitlines() == [
            ".如果（）", "    c", ".否则", "    d", ".如果结束",
        ]

        assert page.set_mode("cpp_source")
        assert page.cpp_source_editor.toPlainText().startswith("// SuLang source v1")
        assert page.set_mode("e_source")
        assert page.source_editor.toPlainText().startswith(".版本 2")
    finally:
        page.close()
        app.processEvents()

import pytest
from PySide6.QtWidgets import QApplication

from modules.code_formatter import (
    FormatOptions,
    format_code,
    normalize_line_indent,
    trim_nonblank_line_ends,
)
from ui.code_editor import CodeEditor
from ui.structured_body import InlineBodyEditor


class _Commands:
    def __init__(self, text):
        self.text = text

    def read_body(self):
        return self.text

    def replace_body(self, text):
        changed = self.text != text
        self.text = text
        return changed


def test_formatter_removes_leading_whitespace_from_command_lines():
    source = "    如果（）  \n        信息框（“提示”）\n    如果结束（）\n    普通变量 = 1\n"

    assert format_code(source) == "如果（）\n信息框（“提示”）\n如果结束（）\n    普通变量 = 1\n"


def test_formatter_preserves_blank_lines_and_comment_indentation():
    source = "\n  // 注释  \n\t\n    打印输出（1）  \n\n"

    assert format_code(source) == "\n  // 注释\n\n打印输出（1）\n\n"


def test_formatter_does_not_touch_cpp_embed_content():
    source = "  #嵌入C开始  \n    if (ready) {  \n        call();  \n    }  \n  #嵌入C结束  \n    信息框（）  \n"

    assert format_code(source) == "#嵌入C开始\n    if (ready) {\n        call();\n    }\n#嵌入C结束\n信息框（）\n"


def test_formatter_can_disable_command_indent_stripping():
    source = "    信息框（）  \n"

    assert format_code(source, FormatOptions(strip_command_leading_whitespace=False)) == "    信息框（）\n"


def test_normalize_line_indent_removes_extra_leading_whitespace():
    assert normalize_line_indent("\t    普通代码（）  ", 4) == "    普通代码（）  "
    assert normalize_line_indent("    普通代码（）", 0) == "普通代码（）"
    assert normalize_line_indent("\t  ", 4) == "    "


def test_trim_nonblank_line_ends_preserves_only_blank_line_indent():
    source = "如果（）  \n    正文\t\n    \n\t\n如果结束（） "

    assert trim_nonblank_line_ends(source) == "如果（）\n    正文\n    \n\t\n如果结束（）"


def test_code_editor_load_removes_nonblank_trailing_whitespace(qapp):
    editor = CodeEditor(show_flow_guides=True)
    editor.setPlainText("如果（）  \n    正文\t\n    \n如果结束（） ")

    assert editor.toPlainText() == "如果（）\n    正文\n    \n如果结束（）"
    editor.close()


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def test_code_editor_formats_text_as_one_undoable_edit(qapp):
    editor = CodeEditor()
    editor.setPlainText("    信息框（）\n")
    assert editor.format_code()
    assert editor.toPlainText() == "信息框（）\n"
    editor.undo()
    assert editor.toPlainText() == "    信息框（）\n"
    editor.close()


def test_table_body_formatter_updates_shared_document_and_model():
    editor = InlineBodyEditor(_Commands("    信息框（）\n"))
    assert editor.format_code()
    assert editor.toPlainText() == "信息框（）\n"
    assert editor.model.rows == ["信息框（）", ""]
    editor.close()

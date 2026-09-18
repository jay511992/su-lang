from __future__ import annotations

from collections.abc import Iterable

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)


def menu_items_from_lines(lines: Iterable[str]) -> list[dict[str, object]]:
    """把“文件/打开”形式的路径列表转换为可持久化菜单树。"""
    roots: list[dict[str, object]] = []
    for raw_line in lines:
        parts = [part.strip() for part in str(raw_line).split("/") if part.strip()]
        if not parts:
            continue
        children = roots
        for title in parts:
            node = next((item for item in children if item.get("title") == title), None)
            if node is None:
                node = {"title": title, "children": []}
                children.append(node)
            nested = node.get("children")
            if not isinstance(nested, list):
                nested = []
                node["children"] = nested
            children = nested
    return roots


def menu_item_lines(items: object, prefix: tuple[str, ...] = ()) -> list[str]:
    """把菜单树展开为编辑器使用的路径文本。"""
    if not isinstance(items, list):
        return []
    result: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title", "")).strip()
        if not title:
            continue
        path = (*prefix, title)
        children = item.get("children", [])
        child_lines = menu_item_lines(children, path)
        if child_lines:
            result.extend(child_lines)
        else:
            result.append("/".join(path))
    return result


class FormMenuEditorDialog(QDialog):
    """编辑窗体菜单层级，每行使用斜杠分隔父菜单和子菜单。"""

    def __init__(
        self,
        menu_items: object,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("窗体菜单编辑器")
        self.resize(520, 380)

        hint = QLabel(
            "每行一个菜单路径，使用 / 分隔层级。\n"
            "例如：文件/打开、文件/退出、帮助/关于"
        )
        hint.setWordWrap(True)
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("文件/打开\n文件/退出\n帮助/关于")
        self.editor.setPlainText("\n".join(menu_item_lines(menu_items)))

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self.editor, 1)
        layout.addWidget(buttons)

    def menu_items(self) -> list[dict[str, object]]:
        """返回规范化菜单树。"""
        return menu_items_from_lines(self.editor.toPlainText().splitlines())

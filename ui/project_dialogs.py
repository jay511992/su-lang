from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

from model.ast import ModuleReference
from model.reference_kinds import (
    SUPPORTED_REFERENCE_KINDS,
    category_label,
    reference_category,
    reference_kind_label,
)
from modules.header_parser import HeaderParser


class ModuleManifestEditorDialog(QDialog):
    """直接编辑模块清单 JSON，保存前由调用方做结构校验。"""

    def __init__(self, manifest_path: Path, text: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"编辑模块清单 - {manifest_path.name}")
        self.resize(760, 560)
        self.editor = QTextEdit()
        self.editor.setAcceptRichText(False)
        self.editor.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        self.editor.setPlainText(text)
        font = self.editor.font()
        font.setFamily("Consolas")
        self.editor.setFont(font)
        self.path_label = QLabel(str(manifest_path))
        self.path_label.setObjectName("MutedLabel")
        self.path_label.setWordWrap(True)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.path_label)
        layout.addWidget(self.editor, 1)
        layout.addWidget(buttons)

    def text(self) -> str:
        return self.editor.toPlainText()


class ModuleReferenceDialog(QDialog):
    def __init__(
        self,
        reference: ModuleReference,
        parent=None,
        *,
        allowed_kinds: tuple[str, ...] | None = None,
    ):
        super().__init__(parent)
        category = reference_category(reference.kind, reference.module_id)
        self.setWindowTitle(f"配置{category_label(category)}")
        self.setMinimumWidth(520)
        self.reference = reference
        self.name_edit = QLineEdit(reference.name)
        self.kind_edit = QComboBox()
        kinds = allowed_kinds or tuple(sorted(SUPPORTED_REFERENCE_KINDS))
        if reference.kind and reference.kind not in kinds:
            kinds = (*kinds, reference.kind)
        for kind in kinds:
            self.kind_edit.addItem(reference_kind_label(kind, category), kind)
        index = self.kind_edit.findData(reference.kind)
        self.kind_edit.setCurrentIndex(max(0, index))
        self.path_edit = QLineEdit(reference.path)
        self.includes_edit = QLineEdit(";".join(reference.include_dirs))
        self.library_dirs_edit = QLineEdit(";".join(reference.library_dirs))
        self.libraries_edit = QLineEdit(";".join(reference.libraries))
        self.definitions_edit = QLineEdit(";".join(reference.compile_definitions))
        self.sources_edit = QLineEdit(";".join(reference.sources))
        self.runtime_files_edit = QLineEdit(";".join(reference.runtime_files))
        self.remark_edit = QLineEdit(reference.remark)
        form = QFormLayout()
        form.addRow("名称", self.name_edit)
        form.addRow("类型", self.kind_edit)
        form.addRow("路径", self.path_edit)
        form.addRow("头文件目录", self.includes_edit)
        form.addRow("库目录", self.library_dirs_edit)
        form.addRow("链接库", self.libraries_edit)
        form.addRow("编译定义", self.definitions_edit)
        form.addRow("源码文件", self.sources_edit)
        form.addRow("运行时文件", self.runtime_files_edit)
        form.addRow("备注", self.remark_edit)

        # 头文件导入区
        header_label = QLabel("头文件（导入后可解析符号用于补全）")
        self.header_list = QListWidget()
        self.header_list.addItems(getattr(reference, "headers", []))
        header_buttons = QHBoxLayout()
        add_header_btn = QPushButton("添加头文件…")
        add_header_btn.clicked.connect(self._add_header)
        remove_header_btn = QPushButton("移除")
        remove_header_btn.clicked.connect(self._remove_header)
        parse_btn = QPushButton("解析符号")
        parse_btn.clicked.connect(self._parse_symbols)
        header_buttons.addWidget(add_header_btn)
        header_buttons.addWidget(remove_header_btn)
        header_buttons.addWidget(parse_btn)
        header_buttons.addStretch(1)

        self.symbol_preview = QTextEdit()
        self.symbol_preview.setReadOnly(True)
        self.symbol_preview.setPlaceholderText("点击“解析符号”查看从选中头文件提取的函数与类型…")
        self.symbol_preview.setMaximumHeight(140)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept_values)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(header_label)
        layout.addWidget(self.header_list)
        layout.addLayout(header_buttons)
        layout.addWidget(self.symbol_preview)
        layout.addWidget(buttons)

    def _add_header(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "选择头文件", "", "C/C++ 头文件 (*.h *.hpp);;所有文件 (*)")
        for path in paths:
            if path:
                self.header_list.addItem(path)

    def _remove_header(self) -> None:
        for item in self.header_list.selectedItems():
            self.header_list.takeItem(self.header_list.row(item))

    def _parse_symbols(self) -> None:
        parser = HeaderParser()
        lines: list[str] = []
        for index in range(self.header_list.count()):
            header_path = Path(self.header_list.item(index).text())
            if not header_path.is_file():
                lines.append(f"[跳过] 头文件不存在：{header_path}")
                continue
            symbols = parser.parse_file(header_path)
            lines.append(f"=== {header_path.name} ===")
            if symbols.functions:
                lines.append(f"函数（{len(symbols.functions)}）：")
                for func in symbols.functions:
                    desc = f" — {func.description}" if func.description else ""
                    lines.append(f"  {func.display_signature()}{desc}")
            if symbols.types:
                lines.append(f"类型（{len(symbols.types)}）：")
                for typ in symbols.types:
                    lines.append(f"  {typ.kind} {typ.name}")
            if not symbols.functions and not symbols.types:
                lines.append("  （未提取到符号）")
            lines.append("")
        self.symbol_preview.setPlainText("\n".join(lines))

    def _accept_values(self) -> None:
        """在关闭对话框前验证必填字段，避免无效输入丢失编辑现场。"""
        if not self.name_edit.text().strip():
            QMessageBox.warning(self, "依赖配置无效", "名称不能为空。")
            self.name_edit.setFocus()
            return
        self.accept()

    def values(self) -> dict[str, object]:
        split = lambda text: [item.strip() for item in text.split(";") if item.strip()]
        headers = [self.header_list.item(i).text() for i in range(self.header_list.count())]
        return {
            "name": self.name_edit.text().strip(),
            "kind": str(self.kind_edit.currentData() or self.kind_edit.currentText()),
            "path": self.path_edit.text().strip(),
            "include_dirs": split(self.includes_edit.text()),
            "library_dirs": split(self.library_dirs_edit.text()),
            "libraries": split(self.libraries_edit.text()),
            "compile_definitions": split(self.definitions_edit.text()),
            "headers": headers,
            "sources": split(self.sources_edit.text()),
            "runtime_files": split(self.runtime_files_edit.text()),
            "remark": self.remark_edit.text().strip(),
        }

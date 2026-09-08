from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from state.document import ProjectDocument
from ui.code_editor import CodeEditor


class CodePage(QWidget):
    navigate_requested = Signal(str)

    def __init__(self, document: ProjectDocument, subroutine_id: str):
        super().__init__()
        self.document = document
        self.subroutine_id = subroutine_id
        self.setObjectName("CodePage")
        self.editor = CodeEditor()
        self.object_combo = QComboBox()
        self.object_combo.setAccessibleName("程序集导航")
        self.object_combo.setMinimumWidth(120)
        self.member_combo = QComboBox()
        self.member_combo.setAccessibleName("子程序导航")
        self.member_combo.setMinimumWidth(120)
        for combo in (self.object_combo, self.member_combo):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(8)

        header = QWidget()
        header.setObjectName("CodeNavigation")
        navigation = QHBoxLayout(header)
        navigation.setContentsMargins(10, 6, 10, 6)
        navigation.setSpacing(8)
        navigation.addWidget(QLabel("程序集"))
        navigation.addWidget(self.object_combo, 1)
        navigation.addWidget(QLabel("子程序"))
        navigation.addWidget(self.member_combo, 1)
        source_label = QLabel("源码")
        source_label.setObjectName("MutedLabel")
        navigation.addWidget(source_label)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(header)
        layout.addWidget(self.editor, 1)
        self.object_combo.activated.connect(self._navigate_assembly)
        self.member_combo.activated.connect(self._navigate_subroutine)
        self.write_source(document.read_subroutine_source(subroutine_id))

    @property
    def page_name(self) -> str:
        found = self.document.program.find_subroutine(self.subroutine_id)
        return found[1].name if found else "已删除子程序"

    def refresh_navigation(self) -> None:
        found = self.document.program.find_subroutine(self.subroutine_id)
        with QSignalBlocker(self.object_combo), QSignalBlocker(self.member_combo):
            self.object_combo.clear()
            self.member_combo.clear()
            for assembly in self.document.program.assemblies:
                self.object_combo.addItem(assembly.name, assembly.id)
            if found:
                assembly, subroutine = found
                self.object_combo.setCurrentIndex(self.object_combo.findData(assembly.id))
                for member in assembly.subroutines:
                    self.member_combo.addItem(member.name, member.id)
                self.member_combo.setCurrentIndex(self.member_combo.findData(subroutine.id))
                self.object_combo.setToolTip(assembly.name)
                self.member_combo.setToolTip(subroutine.name)

    def _navigate_assembly(self, index: int) -> None:
        assembly_id = self.object_combo.itemData(index)
        assembly = next(
            (item for item in self.document.program.assemblies if item.id == assembly_id), None
        )
        if assembly and assembly.subroutines:
            self.navigate_requested.emit(assembly.subroutines[0].id)
        self.refresh_navigation()

    def _navigate_subroutine(self, index: int) -> None:
        subroutine_id = self.member_combo.itemData(index)
        if subroutine_id:
            self.navigate_requested.emit(subroutine_id)
        self.refresh_navigation()

    def read_source(self) -> str:
        return self.editor.toPlainText()

    def write_source(self, source: str) -> None:
        self.editor.setPlainText(source)
        self.editor.document().setModified(False)
        self.refresh_navigation()

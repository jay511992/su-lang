"""大型声明页的轻量占位与可见范围调度。"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QWidget


class TypeBlockViewport(QObject):
    """保留块布局，视口外回收表格；活动编辑和跨块选择保持存活。"""

    THRESHOLD = 32

    def __init__(self, page, *, scroll=None):
        super().__init__(page)
        self.page = page
        self.placeholders: dict[tuple, QWidget] = {}
        self.forced: set[str] = set()
        self.all_selected = False
        self.enabled = False
        self.updating = False
        self._member_counts: dict[str, int] = {}
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.refresh)
        self.scroll = scroll if scroll is not None else page.content_scroll
        self.scroll.verticalScrollBar().valueChanged.connect(self.schedule)
        self.scroll.viewport().installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() in {QEvent.Type.Resize, QEvent.Type.Show}:
            self.schedule()
        return False

    def schedule(self, *_args):
        if self.enabled and not self.updating:
            self.timer.start(0)

    def refresh(self):
        if not self.enabled or self.updating:
            return
        self.updating = True
        try:
            self._refresh_visible()
        finally:
            self.updating = False

    def _refresh_visible(self):
        self.page._reconcile_tables(set(self.page.code_file.assembly_ids), refresh_tables=False)

    def wanted(self, desired, existing) -> set[tuple]:
        self.enabled = self.page.file_kind == "types" and len(desired) > self.THRESHOLD
        if self.enabled:
            self._member_counts = {
                definition.id: len(definition.members)
                for assembly in self.page.document.program.assemblies
                if assembly.id in self.page.code_file.assembly_ids
                for definition in assembly.type_definitions
            }
        return self._wanted_keys(desired, existing)

    def _wanted_keys(self, desired, existing) -> set[tuple]:
        """使用当前布局坐标计算预加载区，并固定编辑/选区所属块。"""
        valid = {key for key, _members in desired}
        for key in list(self.placeholders):
            if key not in valid:
                obsolete = self.placeholders.pop(key)
                self.page.content_layout.removeWidget(obsolete)
                obsolete.deleteLater()
        if not self.enabled or self.all_selected:
            return valid
        scroll = self.scroll.verticalScrollBar().value()
        height = max(500, self.scroll.viewport().height())
        wanted = set()
        estimated_top = 8
        for key, _members in desired:
            group = existing.get(key, [])
            widget = group[0].parentWidget() if group and key[2] else self.placeholders.get(key)
            top = widget.y() if widget is not None else estimated_top
            block_height = widget.height() if group and widget is not None else self.estimate_height(key)
            pinned = key[1] in self.forced or any(
                table is self.page._active_table or table.cell_delegate.pending
                or table.cell_delegate.active_editor is not None or table.selectionModel().hasSelection()
                for table in group
            )
            # 已创建的表格在视口附近保留，未创建的块只在真正进入视口时构建。
            # 新建引起的滚动位置微调因此不会顺手创建屏外一批表格。
            buffer = height if group else 0
            if pinned or top + block_height >= scroll - buffer and top <= scroll + height + buffer:
                wanted.add(key)
            estimated_top = top + block_height + 8
        return wanted

    def estimate_height(self, key) -> int:
        sample = next(iter(self.page.tables), None)
        row_height = sample.verticalHeader().defaultSectionSize() if sample else 26
        count = self._member_counts.get(key[1], 0)
        frame = 2 * sample.frameWidth() if sample else 0
        return row_height * (2 + (count + 1 if count else 0)) + frame * (2 if count else 1)

    def placeholder(self, key, height=None, width=None):
        widget = self.placeholders.get(key)
        if widget is None:
            widget = QWidget(self.page.content)
            widget.setObjectName("TypeDefinitionPlaceholder")
            self.placeholders[key] = widget
        target_height = height if height is not None else self.estimate_height(key)
        if widget.minimumHeight() != target_height:
            widget.setFixedHeight(target_height)
        if width is not None:
            widget.setMinimumWidth(width)
        widget.show()
        return widget

    def remove_placeholder(self, key):
        widget = self.placeholders.pop(key, None)
        if widget is not None:
            self.page.content_layout.removeWidget(widget)
            widget.hide()
            widget.deleteLater()

    def ensure_node(self, node_id):
        if not self.enabled:
            return
        for assembly in self.page.document.program.assemblies:
            for definition in assembly.type_definitions:
                if definition.id == node_id or any(member.id == node_id for member in definition.members):
                    self.forced.add(definition.id)
                    self.refresh()
                    return

    def ensure_range(self, anchor, target):
        """跨块选择只补建锚点之间的块，避免复制/删除遗漏屏外声明。"""
        ids = [definition.id for assembly in self.page.document.program.assemblies
               if assembly.id in self.page.code_file.assembly_ids for definition in assembly.type_definitions]
        endpoints = [table.model().commands.node_id for table in (anchor, target)]
        self._ensure_range(ids, endpoints)

    def _ensure_range(self, ids, endpoints):
        if not self.enabled:
            return
        if all(node in ids for node in endpoints):
            first, last = sorted(ids.index(node) for node in endpoints)
            self.forced.update(ids[first:last + 1])
            self.refresh()

    def clear_selection(self):
        self.all_selected = False
        self.forced.clear()
        self.schedule()


class DllBlockViewport(TypeBlockViewport):
    """使用工程命令顺序和参数行数估算屏外声明高度。"""

    def _refresh_visible(self):
        self.page.reconcile_blocks()

    def wanted(self, desired, existing) -> set[tuple]:
        self.enabled = len(desired) > self.THRESHOLD
        self._member_counts = {key[1]: count for key, count in desired}
        return self._wanted_keys(desired, existing)

    def ensure_range(self, anchor, target):
        self._ensure_range(list(self.page.display_index), [t.model().commands.command_id for t in (anchor, target)])

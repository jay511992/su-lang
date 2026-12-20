"""原生设计宿主与 Qt 画布之间的异步桥接。"""

from __future__ import annotations

import logging
import mmap
import sys
from typing import TYPE_CHECKING
from uuid import uuid4

from PySide6.QtCore import QEvent, QObject, QProcess, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QImage, QRegion
from PySide6.QtWidgets import QWidget

from compiler.designer_scene import HOST_NAME, encode_layout, encode_scene, native_components, physical_form
from compiler.environment import ide_tools_root
from model.window_form import WindowForm
from state.form_editor import FormEditor

if TYPE_CHECKING:
    from ui.form_designer import FormCanvas

HOST = ide_tools_root() / HOST_NAME
logger = logging.getLogger(__name__)


class DuiDesigner(QObject):
    """每个可见画布最多一个宿主、一个在途画面和一次待处理刷新。"""

    exit_preview = Signal()

    def __init__(self, canvas: FormCanvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.image = QImage()
        self.size = canvas.size()
        self.surface: QWidget | None = None
        self.process: QProcess | None = None
        self.bounds: dict[str, QRect] = {}
        self.grid_region = QRegion()
        self._preview_scene: tuple[float, bytes] | None = None
        self._sent_bounds: list[QRect] = []
        self.mapping: mmap.mmap | None = None
        self.capacity = 0
        self.tag = ""
        self.expected = 0
        self.pending = False
        self.full_refresh = True
        self.failed = False
        self.native_ids: set[str] = set()
        self._sent_ids: set[str] = set()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._send)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self._fail)
        canvas.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Hide:
            self.stop()
            self.failed = False
        elif event.type() in (QEvent.Type.Show, QEvent.Type.Resize, QEvent.Type.DevicePixelRatioChange):
            self.schedule()
        return False

    def schedule(self, bounds: dict[str, QRect] | None = None) -> None:
        self.bounds = bounds or {}
        if not bounds:
            self.full_refresh = True
        if not self.canvas.isVisible() or self.failed:
            return
        if self.process and (self.surface is not None) != self.canvas.preview_mode:
            self.stop()
        self.pending = True
        if not self.expected and not self.timer.isActive():
            self.timer.start(8 if bounds else 12)

    def _send(self) -> None:
        canvas = self.canvas
        self.pending = False
        if not canvas.isVisible() or not canvas.items or not HOST.is_file():
            self.stop()
            return
        if canvas.preview_mode and QGuiApplication.platformName() != "windows":
            # 离屏平台没有可嵌入的 HWND。
            self.stop()
            return
        form = WindowForm(width=canvas.width(), height=canvas.height(), properties=canvas.form_properties,
                          components=[item.component for item in canvas.items.values()])
        scale = canvas.devicePixelRatioF() if canvas.preview_mode else 1.0
        try:
            if self.bounds:
                moves = {key: {"x": rect.x(), "y": rect.y(), "width": rect.width(), "height": rect.height()}
                         for key, rect in self.bounds.items()}
                changed = FormEditor.preview_geometries(form, moves)
                form.components = [changed.get(item.id, item) for item in form.components]
            ids = native_components(form.components)
            if not ids:
                self.stop()
                return
            self._sent_bounds = [QRect(c.x, c.y, c.width, c.height) for c in form.components
                                 if not canvas.items[c.id].isHidden()]
            form.components = [item for item in form.components if item.id in ids]
            form = physical_form(form, scale)
            size = form.width * form.height * 4
            if not canvas.preview_mode and self.capacity < size <= 64 * 1024 * 1024:
                if self.mapping is not None:
                    self.mapping.close()
                self.tag = f"SuDui_{uuid4().hex}"
                self.mapping = mmap.mmap(-1, size, tagname=self.tag)
                self.capacity = size
            if (canvas.preview_mode or self.full_refresh or self.process is None
                    or ids != self.native_ids or self.size != canvas.size()):
                data = encode_scene(form, canvas.project_root, mapping=self.tag, interactive=canvas.preview_mode)
            else:
                data = encode_layout(form, self.tag)
            self.full_refresh = False
        except (KeyError, ValueError, TypeError, OSError, OverflowError, RecursionError, MemoryError) as error:
            logger.debug("保留 Qt 设计预览：%s", error)
            self.stop()
            return
        if canvas.preview_mode:
            region = self._preview_region(ids)
            if region.isEmpty():
                self.stop()
                return
            # 混合窗体仅修改 Qt 控件时，更新遮罩并保留原生子窗口。
            if self.surface is not None and self._preview_scene == (scale, data):
                self._apply_mask(region)
                self._show_controls(False)
                self.surface.raise_()
                return
            if self.surface is not None:
                self.stop()
            self._preview_scene = (scale, data)
        self.size = canvas.size()
        self._sent_ids = ids
        self.expected = 1
        if self.process is None:
            args: list[str] = []
            if canvas.preview_mode:
                self.surface = QWidget(canvas)
                self.surface.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
                self.surface.setGeometry(canvas.rect())
                self._apply_mask(region)
                args.extend((str(int(self.surface.winId())), str(round(scale * 96))))
            process = self.process = QProcess(self)
            process.readyReadStandardOutput.connect(self._receive)
            process.errorOccurred.connect(self._fail)
            process.finished.connect(self._fail)
            process.start(str(HOST), args)
        self.timeout.start(5000)
        if self.process is not None and self.process.write(data) < 0:
            self._fail()

    def _preview_region(self, ids: set[str]) -> QRegion:
        """只为 Qt 实际显示的区域留空，避免被容器裁剪的部分挡住原生控件。"""
        region = QRegion(self.canvas.rect())
        for key, item in self.canvas.items.items():
            if key in ids or item.isHidden() or not item.component.properties.get("visible", True):
                continue
            mask = item.mask()
            region -= QRegion(item.geometry()) if mask.isEmpty() else mask.translated(item.pos())
        return region

    def _apply_mask(self, region: QRegion) -> None:
        if self.surface is None:
            return
        if region == QRegion(self.canvas.rect()):
            self.surface.clearMask()
        elif self.surface.mask() != region:
            self.surface.setMask(region)

    def _receive(self) -> None:
        if self.process is None or self.sender() is not self.process:
            return
        reply = self.process.readAllStandardOutput().data()
        if self.surface is not None and reply.endswith(b"\x02"):
            self.exit_preview.emit()
            return
        if reply != b"\x01" or not self.expected:
            self._fail()
            return
        self.timeout.stop()
        self.expected = 0
        if self.surface is not None:
            self.surface.show()
            self.surface.raise_()
        elif self.mapping is not None and self.canvas.size() == self.size:
            # 下一帧允许立即复用共享内存，Qt 只保留已完成画面的副本。
            # 仅在新帧到达时计算网格裁剪范围，局部重绘直接复用。
            self.grid_region = QRegion(self.canvas.rect())
            for rect in self._sent_bounds:
                self.grid_region -= QRegion(rect)
            self.image = QImage(memoryview(self.mapping), self.size.width(), self.size.height(),
                                QImage.Format.Format_RGB32).copy()
        self.native_ids = self._sent_ids
        self._show_controls(self.surface is None and self.image.isNull())
        if self.pending:
            self.timer.start(0)

    def _show_controls(self, qt: bool) -> None:
        for item in self.canvas.items.values():
            visible = not self.canvas.preview_mode or bool(item.component.properties.get("visible", True))
            item.preview.setVisible(visible and (qt or item.component_id not in self.native_ids))
        self.canvas.update()

    def _fail(self, *_args) -> None:
        if self.process is None or self.sender() not in (None, self.process, self.timeout, self.timer):
            return
        message = bytes(self.process.readAllStandardError()).decode("utf-8", "replace").strip()
        logger.warning("DUI 设计宿主无响应或已退出，恢复 Qt 预览。%s", message)
        self.failed = True
        self.stop()

    def stop(self) -> None:
        self.timer.stop()
        self.timeout.stop()
        self.pending = False
        self.expected = 0
        if self.mapping is not None:
            self.mapping.close()
            self.mapping = None
            self.capacity = 0
        process, self.process = self.process, None
        if process is not None:
            process.kill()
            process.waitForFinished(300)
            process.deleteLater()
        if self.surface is not None:
            self.surface.hide()
            self.surface.deleteLater()
            self.surface = None
        self.native_ids = set()
        self.image = QImage()
        self.grid_region = QRegion()
        self._preview_scene = None
        self._show_controls(True)


def attach_designer(canvas: FormCanvas) -> DuiDesigner | None:
    if sys.platform == "win32" and HOST.is_file():
        return DuiDesigner(canvas)
    return None

"""代码编辑器共用的轻量绘制辅助。"""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPolygonF

from ui.editor_geometry import FlowConnectorGeometry


def paint_flow_arrows(
    painter: QPainter,
    arrows: tuple[tuple[tuple[float, float], ...], ...],
    color: QColor,
) -> None:
    """按流程线颜色绘制一组抗锯齿实心箭头。"""
    if not arrows:
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    for arrow in arrows:
        painter.drawPolygon(QPolygonF([QPointF(*point) for point in arrow]))
    painter.restore()


def paint_flow_connector(
    painter: QPainter,
    geometry: FlowConnectorGeometry,
    arrow_color: QColor,
    *,
    draw_shaft: bool = True,
    draw_stem: bool = True,
) -> None:
    """绘制横向流程连接及与其衔接的抗锯齿实心箭头。"""
    if draw_stem and geometry.stem is not None:
        painter.drawLine(*geometry.stem)
    if draw_shaft:
        painter.drawLine(*geometry.shaft)
    if not geometry.arrow and not geometry.down_arrow:
        return

    paint_flow_arrows(
        painter,
        tuple(arrow for arrow in (geometry.arrow, geometry.down_arrow) if arrow),
        arrow_color,
    )

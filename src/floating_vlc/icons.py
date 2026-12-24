"""Crisp high-DPI vector icons drawn with QPainter (no clunky OS emojis)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF


def _canvas(size: int = 20) -> tuple[QPixmap, QPainter]:
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    return pm, p


def icon_play(color: str = "#ffffff", size: int = 18) -> QIcon:
    pm, p = _canvas(size)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(color)))
    m = size * 0.24
    p.drawPolygon(
        QPolygonF(
            [
                QPointF(m + 1, m - 1),
                QPointF(size - m + 1, size / 2),
                QPointF(m + 1, size - m + 1),
            ]
        )
    )
    p.end()
    return QIcon(pm)


def icon_pause(color: str = "#ffffff", size: int = 18) -> QIcon:
    pm, p = _canvas(size)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(color)))
    p.drawRoundedRect(QRectF(size * 0.26, size * 0.22, size * 0.17, size * 0.56), 1.5, 1.5)
    p.drawRoundedRect(QRectF(size * 0.57, size * 0.22, size * 0.17, size * 0.56), 1.5, 1.5)
    p.end()
    return QIcon(pm)


def icon_stop(color: str = "#dcdce4", size: int = 18) -> QIcon:
    pm, p = _canvas(size)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(color)))
    p.drawRoundedRect(QRectF(size * 0.27, size * 0.27, size * 0.46, size * 0.46), 2.0, 2.0)
    p.end()
    return QIcon(pm)


def icon_prev(color: str = "#dcdce4", size: int = 18) -> QIcon:
    pm, p = _canvas(size)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(color)))
    p.drawRoundedRect(QRectF(size * 0.20, size * 0.26, 2.2, size * 0.48), 1, 1)
    p.drawPolygon(
        QPolygonF(
            [
                QPointF(size * 0.78, size * 0.25),
                QPointF(size * 0.38, size * 0.50),
                QPointF(size * 0.78, size * 0.75),
            ]
        )
    )
    p.end()
    return QIcon(pm)


def icon_next(color: str = "#dcdce4", size: int = 18) -> QIcon:
    pm, p = _canvas(size)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(color)))
    p.drawPolygon(
        QPolygonF(
            [
                QPointF(size * 0.22, size * 0.25),
                QPointF(size * 0.62, size * 0.50),
                QPointF(size * 0.22, size * 0.75),
            ]
        )
    )
    p.drawRoundedRect(QRectF(size * 0.70, size * 0.26, 2.2, size * 0.48), 1, 1)
    p.end()
    return QIcon(pm)


def icon_fullscreen(color: str = "#dcdce4", size: int = 18) -> QIcon:
    pm, p = _canvas(size)
    pen = QPen(QColor(color), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    a, b, c = size * 0.20, size * 0.38, size * 0.80
    d = size * 0.62
    p.drawPolyline(QPolygonF([QPointF(a, b), QPointF(a, a), QPointF(b, a)]))
    p.drawPolyline(QPolygonF([QPointF(d, a), QPointF(c, a), QPointF(c, b)]))
    p.drawPolyline(QPolygonF([QPointF(a, d), QPointF(a, c), QPointF(b, c)]))
    p.drawPolyline(QPolygonF([QPointF(d, c), QPointF(c, c), QPointF(c, d)]))
    p.end()
    return QIcon(pm)


def icon_equalizer(color: str = "#dcdce4", size: int = 18) -> QIcon:
    pm, p = _canvas(size)
    pen = QPen(QColor(color), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(size * 0.25, size * 0.75), QPointF(size * 0.25, size * 0.40))
    p.drawLine(QPointF(size * 0.50, size * 0.75), QPointF(size * 0.50, size * 0.22))
    p.drawLine(QPointF(size * 0.75, size * 0.75), QPointF(size * 0.75, size * 0.48))
    p.end()
    return QIcon(pm)


def icon_playlist(color: str = "#dcdce4", size: int = 18) -> QIcon:
    pm, p = _canvas(size)
    pen = QPen(QColor(color), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    for y in (0.30, 0.50, 0.70):
        p.drawLine(QPointF(size * 0.20, size * y), QPointF(size * 0.80, size * y))
    p.end()
    return QIcon(pm)


def icon_pip(color: str = "#ff9a4d", size: int = 18) -> QIcon:
    pm, p = _canvas(size)
    pen = QPen(QColor(color), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(size * 0.14, size * 0.20, size * 0.72, size * 0.60), 2.5, 2.5)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(color)))
    p.drawRoundedRect(QRectF(size * 0.48, size * 0.48, size * 0.30, size * 0.24), 1.5, 1.5)
    p.end()
    return QIcon(pm)


def icon_volume(muted: bool = False, color: str = "#dcdce4", size: int = 18) -> QIcon:
    pm, p = _canvas(size)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor("#ef4444" if muted else color)))
    p.drawPolygon(
        QPolygonF(
            [
                QPointF(size * 0.18, size * 0.38),
                QPointF(size * 0.36, size * 0.38),
                QPointF(size * 0.56, size * 0.22),
                QPointF(size * 0.56, size * 0.78),
                QPointF(size * 0.36, size * 0.62),
                QPointF(size * 0.18, size * 0.62),
            ]
        )
    )
    pen = QPen(QColor("#ef4444" if muted else color), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    if muted:
        p.drawLine(QPointF(size * 0.66, size * 0.36), QPointF(size * 0.86, size * 0.64))
        p.drawLine(QPointF(size * 0.86, size * 0.36), QPointF(size * 0.66, size * 0.64))
    else:
        p.drawArc(QRectF(size * 0.50, size * 0.34, size * 0.26, size * 0.32), -55 * 16, 110 * 16)
        p.drawArc(QRectF(size * 0.54, size * 0.22, size * 0.34, size * 0.56), -55 * 16, 110 * 16)
    p.end()
    return QIcon(pm)


def icon_snapshot(color: str = "#dcdce4", size: int = 18) -> QIcon:
    pm, p = _canvas(size)
    pen = QPen(QColor(color), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(size * 0.14, size * 0.30, size * 0.72, size * 0.50), 2.5, 2.5)
    p.drawPolyline(
        QPolygonF(
            [
                QPointF(size * 0.34, size * 0.30),
                QPointF(size * 0.40, size * 0.20),
                QPointF(size * 0.60, size * 0.20),
                QPointF(size * 0.66, size * 0.30),
            ]
        )
    )
    p.drawEllipse(QPointF(size * 0.50, size * 0.55), size * 0.14, size * 0.14)
    p.end()
    return QIcon(pm)


def icon_record(active: bool = False, size: int = 16) -> QIcon:
    pm, p = _canvas(size)
    color = "#ef4444" if active else "#f87171"
    p.setPen(QPen(QColor(color), 1.5))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(size / 2, size / 2), size * 0.34, size * 0.34)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(color)))
    p.drawEllipse(QPointF(size / 2, size / 2), size * 0.18, size * 0.18)
    p.end()
    return QIcon(pm)


def icon_ab_loop(color: str = "#dcdce4", size: int = 16) -> QIcon:
    pm, p = _canvas(size)
    pen = QPen(QColor(color), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawArc(QRectF(size * 0.18, size * 0.24, size * 0.64, size * 0.52), 20 * 16, 150 * 16)
    p.drawArc(QRectF(size * 0.18, size * 0.24, size * 0.64, size * 0.52), 200 * 16, 150 * 16)
    p.end()
    return QIcon(pm)


def icon_frame_step(color: str = "#dcdce4", size: int = 16) -> QIcon:
    pm, p = _canvas(size)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(color)))
    p.drawPolygon(
        QPolygonF(
            [
                QPointF(size * 0.24, size * 0.26),
                QPointF(size * 0.58, size * 0.50),
                QPointF(size * 0.24, size * 0.74),
            ]
        )
    )
    p.drawRoundedRect(QRectF(size * 0.68, size * 0.26, 2.2, size * 0.48), 1, 1)
    p.end()
    return QIcon(pm)


def icon_close(color: str = "#dcdce4", size: int = 16) -> QIcon:
    pm, p = _canvas(size)
    pen = QPen(QColor(color), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    m = size * 0.26
    n = size * 0.74
    p.drawLine(QPointF(m, m), QPointF(n, n))
    p.drawLine(QPointF(n, m), QPointF(m, n))
    p.end()
    return QIcon(pm)


def icon_video_king(size: int = 64) -> QIcon:
    """Video King brand icon: sleek golden crown + play emblem."""
    pm, p = _canvas(size)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor("#1a1a22")))
    p.drawRoundedRect(QRectF(2, 2, size - 4, size - 4), size * 0.22, size * 0.22)

    p.setBrush(QBrush(QColor("#f59e0b")))
    s = float(size)
    crown = QPolygonF(
        [
            QPointF(s * 0.18, s * 0.68),
            QPointF(s * 0.14, s * 0.34),
            QPointF(s * 0.34, s * 0.48),
            QPointF(s * 0.50, s * 0.22),
            QPointF(s * 0.66, s * 0.48),
            QPointF(s * 0.86, s * 0.34),
            QPointF(s * 0.82, s * 0.68),
        ]
    )
    p.drawPolygon(crown)
    p.drawRoundedRect(QRectF(s * 0.18, s * 0.72, s * 0.64, s * 0.08), 2.5, 2.5)

    p.setBrush(QBrush(QColor("#141418")))
    p.drawPolygon(
        QPolygonF(
            [
                QPointF(s * 0.44, s * 0.44),
                QPointF(s * 0.60, s * 0.54),
                QPointF(s * 0.44, s * 0.64),
            ]
        )
    )
    p.end()
    return QIcon(pm)

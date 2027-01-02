"""Main desktop window styled closely after VLC Media Player."""

from __future__ import annotations

import math
import os
import random
import sys
import time
import urllib.parse
import webbrowser
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, QStandardPaths, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QCursor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QKeySequence,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QToolTip,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from .icons import (
    icon_ab_loop,
    icon_equalizer,
    icon_frame_step,
    icon_fullscreen,
    icon_next,
    icon_pause,
    icon_pip,
    icon_play,
    icon_playlist,
    icon_prev,
    icon_record,
    icon_snapshot,
    icon_stop,
    icon_video_king,
    icon_volume,
)
from . import __version__
from .cineking_service import is_web_embed_url
from .pip_window import (
    FullscreenOverlay,
    PiPWindow,
    VideoOSD,
    VideoSurface,
    format_time_ms,
)
from .subtitle_service import SUBTITLE_EXTENSIONS, load_config, save_config
from .updater import (
    UpdateDialog,
    WelcomeDialog,
    get_auto_download_updates,
    get_update_manager,
    set_auto_download_updates,
)
from .vlc_engine import VLCEngine

VIDEO_RATIO_PRESETS: list[tuple[str, Optional[str]]] = [
    ("Default", None),
    ("16:9", "16:9"),
    ("4:3", "4:3"),
    ("1:1", "1:1"),
    ("16:10", "16:10"),
    ("2.21:1", "221:100"),
    ("2.35:1", "235:100"),
    ("2.39:1", "239:100"),
    ("5:4", "5:4"),
]
VIDEO_FILTER = (
    "Media & Playlists (*.mp4 *.mkv *.avi *.mov *.wmv *.flv *.webm *.m4v *.ts *.mp3 *.flac *.wav *.xspf *.m3u *.m3u8 *.pls);;"
    "All Files (*.*)"
)
SUBTITLE_FILTER = "Subtitle Files (*.srt *.ass *.ssa *.vtt *.sub);;All Files (*.*)"


class _SeekTooltip(QWidget):
    """VLC-style speech-bubble time tooltip with a downward pointer arrow."""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._text = "00:00"
        self.resize(52, 26)

    def show_time(self, global_x: int, global_top_y: int, text: str) -> None:
        self._text = text
        fm = self.fontMetrics()
        w = max(44, fm.horizontalAdvance(text) + 14)
        h = 26
        self.resize(w, h)
        self.move(global_x - w // 2, global_top_y - h - 2)
        self.show()
        self.raise_()
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        body_h = h - 5
        cx = w / 2.0

        path = QPainterPath()
        path.addRoundedRect(QRectF(0.5, 0.5, w - 1, body_h - 1), 4, 4)
        arrow = QPolygonF(
            [
                QPointF(cx - 4, body_h - 1),
                QPointF(cx + 4, body_h - 1),
                QPointF(cx, h - 0.5),
            ]
        )
        p.setPen(QPen(QColor("#d0d0d8"), 1))
        p.setBrush(QBrush(QColor("#f4f4f6")))
        p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(arrow)

        p.setPen(QPen(QColor("#141418")))
        p.drawText(QRectF(0, 0, w, body_h), Qt.AlignmentFlag.AlignCenter, self._text)


class _SeekSlider(QSlider):
    """VLC-style seek slider: click-to-jump and speech-bubble time tooltip on hover/drag."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tooltip = _SeekTooltip()

    def _value_at_x(self, x: float) -> int:
        w = max(1.0, float(self.width()))
        ratio = max(0.0, min(1.0, x / w))
        return int(round(self.minimum() + ratio * (self.maximum() - self.minimum())))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.maximum() > 0:
            val = self._value_at_x(event.position().x())
            self.setValue(val)
            self.sliderPressed.emit()
            self.sliderMoved.emit(val)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self.maximum() > 0:
            x = max(0, min(self.width(), int(event.position().x())))
            val = self._value_at_x(x)
            gp = self.mapToGlobal(QPoint(x, 0))
            self._tooltip.show_time(gp.x(), gp.y(), format_time_ms(val))
            if event.buttons() & Qt.MouseButton.LeftButton:
                self.setValue(val)
                self.sliderMoved.emit(val)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._tooltip.hide()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.maximum() > 0:
            self.sliderReleased.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class _IdleBrandCanvas(QWidget):
    """VideoKing centered golden crown + play emblem on a black canvas when idle."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setStyleSheet("background-color: #000000;")

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#000000"))

        cx = self.width() / 2
        cy = self.height() / 2 - 12

        # Royal golden crown
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor("#f59e0b")))
        crown = QPolygonF(
            [
                QPointF(cx - 42, cy + 20),
                QPointF(cx - 48, cy - 22),
                QPointF(cx - 22, cy - 4),
                QPointF(cx, cy - 36),
                QPointF(cx + 22, cy - 4),
                QPointF(cx + 48, cy - 22),
                QPointF(cx + 42, cy + 20),
            ]
        )
        painter.drawPolygon(crown)
        painter.drawRoundedRect(QRectF(cx - 42, cy + 26, 84, 10), 4, 4)

        # Play triangle inside crown
        painter.setBrush(QBrush(QColor("#000000")))
        painter.drawPolygon(
            QPolygonF(
                [
                    QPointF(cx - 8, cy - 10),
                    QPointF(cx + 14, cy + 4),
                    QPointF(cx - 8, cy + 18),
                ]
            )
        )

        # Brand title + subtle hint
        painter.setPen(QPen(QColor("#e8e8f0")))
        font = painter.font()
        font.setPointSize(13)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(
            int(cx - 150),
            int(cy + 46),
            300,
            26,
            Qt.AlignmentFlag.AlignCenter,
            "VideoKing",
        )

        font.setPointSize(9)
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QPen(QColor("#666672")))
        painter.drawText(
            int(cx - 150),
            int(cy + 72),
            300,
            22,
            Qt.AlignmentFlag.AlignCenter,
            "Drop media here or press Ctrl+O",
        )


class _AudioCoverCanvas(QWidget):
    """Clean audio playback screen with album art (or icon) and built-in visualizations."""

    double_clicked = Signal()
    wheel_scrolled = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setStyleSheet("background-color: #000000;")
        self._title = ""
        self._subtitle = ""
        self._art_url = ""
        self._art_pixmap = None
        self._vis_mode: Optional[str] = None
        self._is_playing = False
        self._phase = 0.0
        self._bars = [0.15] * 40
        self._peaks = [0.15] * 40
        self._vis_timer = QTimer(self)
        self._vis_timer.setInterval(33)
        self._vis_timer.timeout.connect(self._step_vis)

    def set_visualization(self, vis_key: Optional[str]) -> None:
        self._vis_mode = vis_key
        if vis_key:
            if not self._vis_timer.isActive():
                self._vis_timer.start()
        else:
            self._vis_timer.stop()
        self.update()

    def set_playing(self, playing: bool) -> None:
        self._is_playing = playing

    def _step_vis(self) -> None:
        if self._is_playing:
            self._phase += 0.14
            for i in range(len(self._bars)):
                target = 0.22 + 0.72 * abs(
                    math.sin(self._phase * 1.3 + i * 0.37)
                    * math.cos(self._phase * 0.7 - i * 0.19)
                )
                self._bars[i] = self._bars[i] * 0.55 + target * 0.45
                if self._bars[i] >= self._peaks[i]:
                    self._peaks[i] = self._bars[i]
                else:
                    self._peaks[i] = max(0.05, self._peaks[i] - 0.018)
        else:
            for i in range(len(self._bars)):
                self._bars[i] = max(0.04, self._bars[i] * 0.85)
                self._peaks[i] = max(0.04, self._peaks[i] * 0.90)
        if self.isVisible():
            self.update()

    def set_metadata(self, title: str, subtitle: str = "", artwork_url: str = "") -> None:
        if title == self._title and subtitle == self._subtitle and artwork_url == self._art_url:
            return
        self._title = title
        self._subtitle = subtitle
        if artwork_url != self._art_url:
            self._art_url = artwork_url
            self._art_pixmap = None
            if artwork_url.startswith("file://"):
                parsed = urllib.parse.urlparse(artwork_url)
                local_path = urllib.parse.unquote(parsed.path)
                if sys.platform == "win32" and len(local_path) >= 3 and local_path[0] == "/" and local_path[2] == ":":
                    local_path = local_path[1:]
                if Path(local_path).is_file():
                    from PySide6.QtGui import QPixmap

                    pix = QPixmap(local_path)
                    if not pix.isNull():
                        self._art_pixmap = pix
        self.update()

    def mouseDoubleClickEvent(self, event) -> None:
        self.double_clicked.emit()
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if delta != 0:
            if getattr(event, "inverted", lambda: False)():
                delta = -delta
            self.wheel_scrolled.emit(int(delta))
            event.accept()
            return
        super().wheelEvent(event)

    def _paint_visualizer(self, painter: QPainter) -> None:
        w, h = float(self.width()), float(self.height())
        mode = self._vis_mode or "spectrum"
        if mode in ("spectrum", "spectrometer", "glspectrum"):
            n = len(self._bars)
            margin_x = max(24.0, w * 0.08)
            usable_w = max(40.0, w - margin_x * 2)
            slot = usable_w / n
            bar_w = max(3.0, slot * 0.68)
            base_y = h * (0.62 if mode == "glspectrum" else 0.78)
            max_h = h * (0.42 if mode == "glspectrum" else 0.56)
            for i, val in enumerate(self._bars):
                bh = max(4.0, val * max_h)
                x = margin_x + i * slot + (slot - bar_w) / 2.0
                grad = QLinearGradient(x, base_y - bh, x, base_y)
                grad.setColorAt(0.0, QColor("#fbbf24"))
                grad.setColorAt(1.0, QColor("#ea580c"))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(grad))
                painter.drawRoundedRect(QRectF(x, base_y - bh, bar_w, bh), 2.0, 2.0)
                if mode == "glspectrum":
                    rgrad = QLinearGradient(x, base_y + 4, x, base_y + 4 + bh * 0.35)
                    rgrad.setColorAt(0.0, QColor(234, 88, 12, 85))
                    rgrad.setColorAt(1.0, QColor(0, 0, 0, 0))
                    painter.setBrush(QBrush(rgrad))
                    painter.drawRoundedRect(QRectF(x, base_y + 4, bar_w, bh * 0.35), 2.0, 2.0)
                else:
                    py = base_y - self._peaks[i] * max_h - 4.0
                    painter.setBrush(QColor("#fef3c7"))
                    painter.drawRect(QRectF(x, py, bar_w, 2.5))
        elif mode == "scope":
            mid_y = h * 0.5
            amp = h * 0.24 if self._is_playing else 4.0
            for trace, color in ((0.0, QColor("#f59e0b")), (1.4, QColor(234, 88, 12, 130))):
                path = QPainterPath()
                steps = 120
                for s in range(steps + 1):
                    t = s / steps
                    x = t * w
                    y = mid_y + amp * math.sin(t * 14.0 + self._phase * 2.1 + trace) * math.cos(t * 5.0 - self._phase)
                    if s == 0:
                        path.moveTo(x, y)
                    else:
                        path.lineTo(x, y)
                painter.setPen(QPen(color, 2.4))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)
        elif mode == "vuMeter":
            segs = 24
            bar_h = 26.0
            total_w = min(560.0, w * 0.72)
            start_x = (w - total_w) / 2.0
            seg_w = (total_w - (segs - 1) * 4.0) / segs
            for ch, offset in (("L", -24.0), ("R", 16.0)):
                lvl = self._bars[2 if ch == "L" else 9]
                lit = int(round(lvl * segs))
                y = h * 0.48 + offset
                painter.setPen(QColor("#9ca3af"))
                painter.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
                painter.drawText(QRectF(start_x - 24, y, 18, bar_h), Qt.AlignmentFlag.AlignCenter, ch)
                for s in range(segs):
                    sx = start_x + s * (seg_w + 4.0)
                    col = QColor("#22c55e") if s < 15 else (QColor("#f59e0b") if s < 20 else QColor("#ef4444"))
                    if s >= lit:
                        col.setAlpha(40)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(col)
                    painter.drawRoundedRect(QRectF(sx, y, seg_w, bar_h), 3.0, 3.0)
        else:  # goom / projectm aurora waves
            for idx, (col, speed) in enumerate(
                ((QColor(245, 158, 11, 180), 1.0), (QColor(234, 88, 12, 150), 1.4), (QColor(251, 191, 36, 120), 0.7))
            ):
                path = QPainterPath()
                steps = 90
                for s in range(steps + 1):
                    t = s / steps
                    x = t * w
                    y = h * 0.52 + h * 0.20 * math.sin(t * 7.0 + self._phase * speed + idx * 1.3) * math.sin(t * math.pi)
                    if s == 0:
                        path.moveTo(x, y)
                    else:
                        path.lineTo(x, y)
                painter.setPen(QPen(col, 3.2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)

        # Subtle track label in bottom-left
        painter.setPen(QColor(236, 236, 241, 175))
        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        label = f"{self._title}  —  {self._subtitle}" if self._subtitle else (self._title or "Audio")
        painter.drawText(QRectF(20, h - 36, w - 40, 24), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.rect(), QColor("#000000"))

        if self._vis_mode:
            self._paint_visualizer(painter)
            return

        cx = self.width() / 2.0
        cy = self.height() / 2.0 - 24.0
        if self._art_pixmap is not None:
            size = 192.0
            card_rect = QRectF(cx - size / 2.0, cy - size / 2.0, size, size)
            clip = QPainterPath()
            clip.addRoundedRect(card_rect, 10.0, 10.0)
            painter.save()
            painter.setClipPath(clip)
            scaled = self._art_pixmap.scaled(
                int(size),
                int(size),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            sx = (scaled.width() - int(size)) // 2
            sy = (scaled.height() - int(size)) // 2
            painter.drawPixmap(card_rect.toRect(), scaled, QRect(sx, sy, int(size), int(size)))
            painter.restore()
            painter.setPen(QPen(QColor(255, 255, 255, 36), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(card_rect, 10.0, 10.0)
            text_y = card_rect.bottom() + 20.0
        else:
            pix = icon_video_king(112).pixmap(112, 112)
            painter.drawPixmap(int(cx - 56), int(cy - 56), pix)
            text_y = cy + 68.0

        painter.setPen(QColor("#ececf1"))
        painter.setFont(QFont("Segoe UI", 13, QFont.Weight.DemiBold))
        painter.drawText(
            QRectF(24, text_y, self.width() - 48, 26),
            Qt.AlignmentFlag.AlignCenter,
            self._title or "Audio Track",
        )
        if self._subtitle:
            painter.setPen(QColor("#9ca3af"))
            painter.setFont(QFont("Segoe UI", 10))
            painter.drawText(
                QRectF(24, text_y + 26, self.width() - 48, 22),
                Qt.AlignmentFlag.AlignCenter,
                self._subtitle,
            )


class _VlcVolumeRamp(QWidget):
    """Modernized VLC-style diagonal wedge volume slider with percentage."""

    volume_changed = Signal(int)

    def __init__(self, initial: int = 80, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._volume = initial
        self._muted = False
        self._dragging = False
        self.setFixedSize(104, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_volume(self, value: int) -> None:
        self._volume = max(0, min(200, int(value)))
        self.update()

    def set_muted(self, muted: bool) -> None:
        self._muted = muted
        self.update()

    def _set_from_x(self, x: float) -> None:
        pad = 6.0
        usable = max(1.0, self.width() - pad * 2)
        ratio = max(0.0, min(1.0, (x - pad) / usable))
        new_vol = int(round(ratio * 125))
        if new_vol != self._volume:
            self._volume = new_vol
            self.volume_changed.emit(new_vol)
            self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._set_from_x(event.position().x())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            self._set_from_x(event.position().x())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._dragging = False

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        pad_x = 6.0
        w = self.width() - pad_x * 2
        base_y = self.height() - 3.0
        top_y = 5.0

        # Background wedge triangle (sleek VLC-style ramp)
        wedge = QPolygonF(
            [
                QPointF(pad_x, base_y),
                QPointF(pad_x + w, base_y),
                QPointF(pad_x + w, top_y),
            ]
        )
        painter.setPen(
            QPen(
                QColor("#383846"),
                1.0,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        painter.setBrush(QBrush(QColor("#1c1c24")))
        painter.drawPolygon(wedge)

        # Filled active portion clipped to the wedge
        if not self._muted and self._volume > 0:
            ratio = min(125, self._volume) / 125.0
            fill_w = w * ratio
            clip_path = QPainterPath()
            clip_path.addPolygon(wedge)
            painter.save()
            painter.setClipPath(clip_path)

            grad = QLinearGradient(pad_x, 0, pad_x + w, 0)
            grad.setColorAt(0.0, QColor("#f59e0b"))
            grad.setColorAt(0.78, QColor("#ff7a1a"))
            grad.setColorAt(1.0, QColor("#ef4444"))
            painter.fillRect(QRectF(pad_x, 0, fill_w, self.height()), QBrush(grad))

            # Crisp edge indicator at current volume
            edge_x = pad_x + fill_w
            painter.setPen(QPen(QColor("#ffffff"), 1.5))
            painter.drawLine(QPointF(edge_x, top_y), QPointF(edge_x, base_y))
            painter.restore()

        # Compact percentage text in top-left of ramp
        font = painter.font()
        font.setPointSizeF(7.2)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QPen(QColor("#ef4444" if self._muted else "#c4c4d0")))
        text = "Mute" if self._muted else f"{self._volume}%"
        painter.drawText(
            QRectF(pad_x, 0, w - 2, 12),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            text,
        )


class _SpeedComboBox(QComboBox):
    """QComboBox with a crisp QPainter downward chevron instead of QSS border-hack."""

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor("#d0d0dc"), 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx = self.width() - 7.5
        cy = self.height() / 2.0 + 0.5
        painter.drawPolyline([QPointF(cx - 3.0, cy - 1.5), QPointF(cx, cy + 1.5), QPointF(cx + 3.0, cy - 1.5)])


class MainWindow(QMainWindow):
    """Primary VLC-style window hosting menus, video canvas, playlist, and transport bar."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("VideoKing")
        self.setWindowIcon(icon_video_king(64))
        self.resize(1020, 620)
        self.setAcceptDrops(True)

        self.engine = VLCEngine()
        self.video_surface = VideoSurface()
        self.video_surface.double_clicked.connect(self.toggle_fullscreen)
        self.video_surface.wheel_scrolled.connect(self._on_video_wheel)
        self._wheel_accum = 0
        self._invert_wheel_volume = False

        self.pip_window = PiPWindow()
        self.osd = VideoOSD()
        self.fs_overlay = FullscreenOverlay(self)
        self.fs_overlay.play_pause_clicked.connect(self.toggle_play)
        self.fs_overlay.prev_clicked.connect(self.play_previous)
        self.fs_overlay.stop_clicked.connect(self.stop_playback)
        self.fs_overlay.next_clicked.connect(self.play_next)
        self.fs_overlay.exit_fullscreen_clicked.connect(self.toggle_fullscreen)
        self.fs_overlay.subtitle_clicked.connect(self.cycle_subtitle_or_download)
        self.fs_overlay.pip_clicked.connect(self.enter_pip)
        self.fs_overlay.mute_clicked.connect(self.toggle_mute)
        self.fs_overlay.seek_requested.connect(self.engine.seek_ms)
        self.fs_overlay.volume_changed.connect(self._on_volume_changed)

        self._fs_last_cursor = QCursor.pos()
        self._fs_idle_ticks = 0
        self._fs_hover_timer = QTimer(self)
        self._fs_hover_timer.setInterval(120)
        self._fs_hover_timer.timeout.connect(self._check_fullscreen_hover)

        self._cursor_last_pos = QCursor.pos()
        self._cursor_idle_ticks = 0
        self._cursor_timer = QTimer(self)
        self._cursor_timer.setInterval(150)
        self._cursor_timer.timeout.connect(self._check_main_cursor)
        self._cursor_timer.start()

        self._is_recording = False
        self._rec_elapsed_sec = 0
        self._rec_timer = QTimer(self)
        self._rec_timer.setInterval(1000)
        self._rec_timer.timeout.connect(self._tick_recording_timer)

        self.pip_window.exited.connect(self.exit_pip)
        self.pip_window.closed_silently.connect(self.close_pip_silently)
        self.pip_window.overlay.play_pause_clicked.connect(self.toggle_play)
        self.pip_window.overlay.seek_requested.connect(self.engine.seek_ms)
        self.pip_window.overlay.skip_requested.connect(self.engine.seek_relative_ms)
        self.pip_window.overlay.mute_clicked.connect(self.toggle_mute)
        self.pip_window.overlay.volume_changed.connect(self._on_pip_volume_changed)
        self.pip_window.overlay.subtitle_cycle_clicked.connect(self.cycle_subtitle_or_download)

        self._is_pip = False
        self._was_maximized_before_fs = False
        self._is_seeking = False
        self._last_scrub_ts = 0.0
        self._show_remaining_time = True
        self._minimal_mode = False
        self._docked_playlist = True
        self._playlist_view_mode = "List"
        self._deint_state = "auto"
        self._deint_mode: Optional[str] = "yadif"
        self._log_lines: list[str] = []
        self._quit_at_end = False
        self._repeat_mode = "off"  # "off" | "one" | "all"
        self._shuffle = False
        self._ab_start_ms: Optional[int] = None
        self._ab_end_ms: Optional[int] = None
        self._aspect_idx = 0
        self._crop_idx = 0
        self._zoom_idx = 4
        cfg = load_config()
        self._recent_media: list[str] = list(cfg.get("recent_media", []))
        self._saved_positions: dict[str, int] = dict(cfg.get("playback_positions", {}))
        self._pending_resume_ms: Optional[int] = None
        self._active_srt_path: Optional[str] = None
        self._autosync_worker: Optional[QThread] = None
        self._bg_update_worker: Optional[_CheckWorker] = None
        self._subtitle_dlg = None
        self._bookmarks: list[tuple[str, int]] = []
        self._playlist: list[str] = []
        self._playlist_index: int = -1

        self._restoring_settings = False
        self._build_ui()
        self._build_menus()
        self._build_shortcuts()
        self._restore_settings(cfg)

        self.engine.bind_hwnd(int(self.video_surface.winId()))
        if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            QTimer.singleShot(600, self._maybe_show_welcome)
            QTimer.singleShot(4000, self._background_update_check)
            self._bg_update_timer = QTimer(self)
            self._bg_update_timer.setInterval(20 * 60 * 1000)
            self._bg_update_timer.timeout.connect(self._background_update_check)
            self._bg_update_timer.start()

        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(200)
        self._ui_timer.timeout.connect(self._sync_ui)
        self._ui_timer.start()
        self._last_tick_mono = time.monotonic()
        self._woke_from_sleep = False

    # --- UI Construction (VLC Layout) ---

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # Sleek VideoKing Resume Playback Banner
        self.resume_banner = QWidget()
        self.resume_banner.setObjectName("resumeBanner")
        res_row = QHBoxLayout(self.resume_banner)
        res_row.setContentsMargins(16, 6, 14, 6)
        res_row.setSpacing(10)
        self.resume_label = QLabel("Do you want to restart the playback where left off?")
        self.resume_label.setObjectName("resumeLabel")
        self.resume_continue_btn = QPushButton("Continue")
        self.resume_continue_btn.setObjectName("resumeContinueBtn")
        self.resume_continue_btn.setFixedHeight(26)
        self.resume_continue_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.resume_continue_btn.clicked.connect(self._continue_playback)
        self.resume_close_btn = QPushButton("✕")
        self.resume_close_btn.setObjectName("resumeCloseBtn")
        self.resume_close_btn.setFixedSize(26, 26)
        self.resume_close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.resume_close_btn.clicked.connect(self.resume_banner.hide)
        res_row.addWidget(self.resume_label, 1)
        res_row.addWidget(self.resume_continue_btn)
        res_row.addWidget(self.resume_close_btn)
        self.resume_banner.hide()
        root_layout.addWidget(self.resume_banner)

        self._resume_hide_timer = QTimer(self)
        self._resume_hide_timer.setSingleShot(True)
        self._resume_hide_timer.timeout.connect(self.resume_banner.hide)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        root_layout.addWidget(self.splitter, 1)

        # Left: Collapsible Playlist & Media Library Panel (with My Videos / Music / Pictures + Search)
        self.playlist_panel = QWidget()
        self.playlist_panel.setMinimumWidth(210)
        pl_layout = QVBoxLayout(self.playlist_panel)
        pl_layout.setContentsMargins(16, 8, 8, 8)
        pl_layout.setSpacing(6)

        pl_top = QHBoxLayout()
        pl_header = QLabel("Playlist")
        pl_header.setStyleSheet("font-weight: 700; font-size: 12px;")
        self.playlist_search = QLineEdit()
        self.playlist_search.setPlaceholderText("Search...")
        self.playlist_search.textChanged.connect(self._filter_playlist)
        pl_top.addWidget(pl_header)
        pl_top.addWidget(self.playlist_search, 1)
        pl_layout.addLayout(pl_top)

        quick_row = QHBoxLayout()
        quick_row.setSpacing(4)
        for label, folder_name in (("Videos", "Videos"), ("Music", "Music"), ("Pictures", "Pictures")):
            btn = QPushButton(label)
            btn.setObjectName("iconBtn")
            btn.setFixedHeight(24)
            btn.clicked.connect(lambda _=False, fn=folder_name: self._load_user_folder(fn))
            quick_row.addWidget(btn)
        pl_layout.addLayout(quick_row)

        self.playlist_widget = QListWidget()
        self.playlist_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.playlist_widget.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.playlist_widget.setStyleSheet("QListWidget { font-size: 11px; } QListWidget::item { padding: 3px 6px; }")
        self.playlist_widget.itemDoubleClicked.connect(self._on_playlist_double_click)
        pl_layout.addWidget(self.playlist_widget, 1)
        self.splitter.addWidget(self.playlist_panel)
        self.playlist_panel.hide()

        # Center/Right video stack: Page 0 = VideoKing idle screen, Page 1 = LibVLC VideoSurface
        self.video_stack = QStackedWidget()
        self.idle_canvas = _IdleBrandCanvas()
        self.video_container = QWidget()
        self.video_container_layout = QVBoxLayout(self.video_container)
        self.video_container_layout.setContentsMargins(0, 0, 0, 0)
        self.video_container_layout.addWidget(self.video_surface)

        self.video_stack.addWidget(self.idle_canvas)
        self.video_stack.addWidget(self.video_container)

        # Page 2: Clean placeholder shown in MainWindow while video plays in PiP
        self.pip_placeholder = QWidget()
        self.pip_placeholder.setStyleSheet("background-color: #0b0b0e;")
        pip_ph_layout = QVBoxLayout(self.pip_placeholder)
        pip_ph_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pip_ph_layout.setSpacing(10)
        pip_ph_icon = QLabel()
        pip_ph_icon.setPixmap(icon_pip("#ff9a4d", 48).pixmap(48, 48))
        pip_ph_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pip_ph_title = QLabel("Playing in Picture-in-Picture")
        pip_ph_title.setStyleSheet("color: #d8d8e2; font-size: 14px; font-weight: 600;")
        pip_ph_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pip_ph_btn = QPushButton("Return to Player")
        pip_ph_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        pip_ph_btn.setStyleSheet(
            "QPushButton { background-color: #262632; color: #f4f4f6; border: 1px solid #3c3c4c; "
            "border-radius: 6px; padding: 6px 14px; font-size: 12px; font-weight: 600; }"
            "QPushButton:hover { background-color: #343444; border-color: #ff7a1a; }"
        )
        pip_ph_btn.clicked.connect(self.exit_pip)
        pip_ph_layout.addWidget(pip_ph_icon)
        pip_ph_layout.addWidget(pip_ph_title)
        pip_ph_layout.addWidget(pip_ph_btn, 0, Qt.AlignmentFlag.AlignCenter)
        self.video_stack.addWidget(self.pip_placeholder)

        self.audio_canvas = _AudioCoverCanvas()
        self.audio_canvas.double_clicked.connect(self.toggle_fullscreen)
        self.audio_canvas.wheel_scrolled.connect(self._on_video_wheel)
        self.video_stack.addWidget(self.audio_canvas)

        # Page 3: Embedded Web Player for CineKing HTML/iframe streams (lazy QWebEngineView)
        self.web_player_container = QWidget()
        self.web_player_container.setStyleSheet("background-color: #0b0b0e;")
        web_layout = QVBoxLayout(self.web_player_container)
        web_layout.setContentsMargins(0, 0, 0, 0)
        web_layout.setSpacing(0)

        self._web_view = None
        self._current_web_url: Optional[str] = None
        self._web_view_host = web_layout
        self.video_stack.addWidget(self.web_player_container)

        self.video_stack.setCurrentIndex(0)
        self.splitter.addWidget(self.video_stack)
        self.splitter.setSizes([240, 780])

        # Bottom Control Bar matching VLC's exact 52px physical height (42 logical px at 1.25 DPR)
        self.controls_bar = QWidget()
        self.controls_bar.setObjectName("vlcControlsBar")
        self.controls_bar.setMaximumHeight(46)
        ctrl_layout = QVBoxLayout(self.controls_bar)
        ctrl_layout.setContentsMargins(16, 2, 16, 5)
        ctrl_layout.setSpacing(1)

        # Optional VLC Advanced Controls row (toggled via View -> Advanced Controls)
        self.advanced_bar = QWidget()
        adv_row = QHBoxLayout(self.advanced_bar)
        adv_row.setContentsMargins(0, 0, 0, 2)
        adv_row.setSpacing(6)
        adv_rec = QPushButton(" Rec")
        adv_rec.setIcon(icon_record())
        adv_rec.setToolTip(f"Record / Stop Recording (Shift+R) — saves to {Path.home() / 'Videos'}")
        self._adv_rec_btn = adv_rec
        adv_snap = QPushButton(" Snapshot")
        adv_snap.setIcon(icon_snapshot())
        adv_snap.setToolTip("Take Snapshot (Shift+S)")
        adv_ab = QPushButton(" A-B")
        adv_ab.setIcon(icon_ab_loop())
        adv_ab.setToolTip("Toggle A-B Loop (Shift+A)")
        adv_frame = QPushButton(" Step")
        adv_frame.setIcon(icon_frame_step())
        adv_frame.setToolTip("Frame Step (E)")
        for b in (adv_rec, adv_snap, adv_ab, adv_frame):
            b.setObjectName("iconBtn")
            b.setIconSize(QSize(15, 15))
            b.setFixedHeight(26)
            b.setStyleSheet("padding: 0 8px;")
        adv_rec.clicked.connect(self.toggle_record)
        adv_snap.clicked.connect(self.take_snapshot)
        adv_ab.clicked.connect(self.toggle_ab_loop)
        adv_frame.clicked.connect(self.frame_step)
        for b in (adv_rec, adv_snap, adv_ab, adv_frame):
            adv_row.addWidget(b)
        adv_row.addStretch(1)
        self.advanced_bar.hide()
        ctrl_layout.addWidget(self.advanced_bar)

        # Row 1: Timestamp + Seek Slider + Remaining/Total Time (click to toggle)
        seek_row = QHBoxLayout()
        seek_row.setContentsMargins(0, 0, 0, 0)
        seek_row.setSpacing(6)
        self.time_current = QLabel("00:00")
        self.time_current.setObjectName("timeLabel")
        self.seek_slider = _SeekSlider()
        self.seek_slider.setFixedHeight(12)
        self.seek_slider.setRange(0, 0)
        self.seek_slider.sliderPressed.connect(self._on_seek_start)
        self.seek_slider.sliderMoved.connect(self._on_seek_dragging)
        self.seek_slider.sliderReleased.connect(self._on_seek_end)
        self.time_total = QPushButton("--:--")
        self.time_total.setObjectName("timeToggleBtn")
        self.time_total.setFlat(True)
        self.time_total.setCursor(Qt.CursorShape.PointingHandCursor)
        self.time_total.setToolTip("Click to toggle Remaining / Total time")
        self.time_total.clicked.connect(self._toggle_remaining_time)
        seek_row.addWidget(self.time_current)
        seek_row.addWidget(self.seek_slider, 1)
        seek_row.addWidget(self.time_total)
        ctrl_layout.addLayout(seek_row)

        # Row 2: Sleek Modern Transport Controls (Left) + Volume (Right)
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 1, 0, 2)
        btn_row.setSpacing(2)

        self._ic_play = icon_play()
        self._ic_pause = icon_pause()
        self._ic_vol_on = icon_volume(False)
        self._ic_vol_mute = icon_volume(True)

        self.play_btn = QPushButton()
        self.play_btn.setObjectName("playBtn")
        self.play_btn.setIcon(self._ic_play)
        self.play_btn.setIconSize(QSize(12, 12))
        self.play_btn.setFixedSize(22, 19)
        self.play_btn.setToolTip("Play / Pause (Space)")

        self.prev_btn = QPushButton()
        self.prev_btn.setIcon(icon_prev())
        self.stop_btn = QPushButton()
        self.stop_btn.setIcon(icon_stop())
        self.next_btn = QPushButton()
        self.next_btn.setIcon(icon_next())
        self.full_btn = QPushButton()
        self.full_btn.setIcon(icon_fullscreen())
        self.eq_btn = QPushButton()
        self.eq_btn.setIcon(icon_equalizer())
        self.playlist_btn = QPushButton()
        self.playlist_btn.setIcon(icon_playlist())
        self.sub_dl_btn = QPushButton("CC")
        self.sub_dl_btn.setObjectName("ccBtn")
        self.pip_btn = QPushButton(" PiP")
        self.pip_btn.setObjectName("pipBtn")
        self.pip_btn.setIcon(icon_pip())
        self.pip_btn.setIconSize(QSize(12, 12))

        for b in (
            self.prev_btn,
            self.stop_btn,
            self.next_btn,
            self.full_btn,
            self.eq_btn,
            self.playlist_btn,
        ):
            b.setObjectName("iconBtn")
            b.setIconSize(QSize(12, 12))
            b.setFixedSize(20, 18)

        self.sub_dl_btn.setFixedSize(22, 18)
        self.pip_btn.setFixedHeight(18)
        self.prev_btn.setToolTip("Previous in Playlist")
        self.stop_btn.setToolTip("Stop")
        self.next_btn.setToolTip("Next in Playlist")
        self.full_btn.setToolTip("Fullscreen (F)")
        self.eq_btn.setToolTip("Adjustments and Effects (Ctrl+E)")
        self.playlist_btn.setToolTip("Toggle Playlist (L)")
        self.sub_dl_btn.setToolTip("Subtitles: Load file, switch track, or download (S / V)")
        self.pip_btn.setToolTip("Always-on-top Picture-in-Picture with Subtitles (Shift+P)")

        self.play_btn.clicked.connect(self.toggle_play)
        self.prev_btn.clicked.connect(self.play_previous)
        self.stop_btn.clicked.connect(self.stop_playback)
        self.next_btn.clicked.connect(self.play_next)
        self.full_btn.clicked.connect(self.toggle_fullscreen)
        self.eq_btn.clicked.connect(self.open_effects_dialog)
        self.playlist_btn.clicked.connect(self.toggle_playlist)
        self.sub_dl_btn.clicked.connect(self._show_cc_menu)
        self.pip_btn.clicked.connect(self.enter_pip)

        self.speed_label = QLabel("Speed:")
        self.speed_label.setObjectName("speedLabel")
        self.speed_combo = _SpeedComboBox()
        self.speed_combo.setObjectName("speedCombo")
        self.speed_combo.setToolTip("Playback Speed ([ slower, ] faster, = 1.00x)")
        for rate in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
            self.speed_combo.addItem(f"{rate:.2f}x", rate)
        self.speed_combo.setCurrentIndex(2)
        self.speed_combo.setFixedHeight(19)
        self.speed_combo.currentIndexChanged.connect(self._on_speed_changed)

        self.mute_btn = QPushButton()
        self.mute_btn.setObjectName("iconBtn")
        self.mute_btn.setIcon(self._ic_vol_on)
        self.mute_btn.setIconSize(QSize(14, 14))
        self.mute_btn.setFixedSize(24, 22)
        self.mute_btn.setToolTip("Mute / Unmute (M)")
        self.mute_btn.clicked.connect(self.toggle_mute)

        self.volume_ramp = _VlcVolumeRamp(self.engine.get_volume())
        self.volume_ramp.volume_changed.connect(self._on_volume_changed)

        for w in (
            self.play_btn,
            self.prev_btn,
            self.stop_btn,
            self.next_btn,
            self.full_btn,
            self.eq_btn,
            self.playlist_btn,
            self.sub_dl_btn,
            self.pip_btn,
        ):
            btn_row.addWidget(w)

        self._rec_badge = QLabel("● REC 00:00")
        self._rec_badge.setStyleSheet("color: #ef4444; font-weight: 700; font-size: 11px; padding: 0 6px;")
        self._rec_badge.setToolTip(f"Recording to {Path.home() / 'Videos'} (Shift+R to stop)")
        self._rec_badge.hide()

        btn_row.addWidget(self._rec_badge)
        btn_row.addStretch(1)
        btn_row.addWidget(self.speed_label)
        btn_row.addWidget(self.speed_combo)
        btn_row.addWidget(self.mute_btn)
        btn_row.addWidget(self.volume_ramp)

        ctrl_layout.addLayout(btn_row)
        root_layout.addWidget(self.controls_bar)

        # Status Bar (checked & visible by default; toggle in View -> Status Bar)
        self.status_speed = QLabel("1.00x")
        self.status_time = QLabel("00:00/00:00")
        self.statusBar().addPermanentWidget(self.status_speed)
        self.statusBar().addPermanentWidget(self.status_time)
        self.statusBar().showMessage("Ready")
        self.statusBar().setVisible(True)

    def _build_menus(self) -> None:
        menu_bar = self.menuBar()

        # Media
        media_menu = menu_bar.addMenu("&Media")
        media_menu.addAction("Open File...", self.open_file_dialog, QKeySequence("Ctrl+O"))
        media_menu.addAction("Open Multiple Files...", lambda: self.open_media_panel(0), QKeySequence("Ctrl+Shift+O"))
        media_menu.addAction("Open Folder...", self.open_folder_dialog, QKeySequence("Ctrl+F"))
        media_menu.addAction("Open Disc...", lambda: self.open_media_panel(1), QKeySequence("Ctrl+D"))
        media_menu.addAction("Open Network Stream...", lambda: self.open_media_panel(2), QKeySequence("Ctrl+N"))
        media_menu.addAction("Open Capture Device...", lambda: self.open_media_panel(3), QKeySequence("Ctrl+C"))
        media_menu.addAction("Open Online Streams...", lambda: self.open_media_panel(4), QKeySequence("Ctrl+K"))
        media_menu.addAction("Open Location from clipboard", self.open_from_clipboard, QKeySequence("Ctrl+V"))
        self.recent_menu = media_menu.addMenu("Open Recent Media")
        self.recent_menu.aboutToShow.connect(self._populate_recent_menu)
        media_menu.addSeparator()
        media_menu.addAction("Save Playlist to File...", self.save_playlist_dialog, QKeySequence("Ctrl+Y"))
        media_menu.addAction("Convert / Save...", self.convert_media_dialog, QKeySequence("Ctrl+R"))
        media_menu.addAction("Clear Playlist", self.clear_playlist)
        media_menu.addSeparator()
        quit_end_act = QAction("Quit at the end of playlist", self, checkable=True)
        quit_end_act.toggled.connect(lambda v: setattr(self, "_quit_at_end", v))
        media_menu.addAction(quit_end_act)
        media_menu.addAction("Quit", self.close, QKeySequence("Ctrl+Q"))

        # Playback
        play_menu = menu_bar.addMenu("&Playback")
        self.chapter_menu = play_menu.addMenu("Chapter")
        self.chapter_menu.aboutToShow.connect(self._populate_chapter_menu)
        self.bookmarks_menu = play_menu.addMenu("Custom Bookmarks")
        self.bookmarks_menu.aboutToShow.connect(self._populate_bookmarks_menu)
        play_menu.addSeparator()
        speed_menu = play_menu.addMenu("Speed")
        speed_menu.addAction("Faster\t]", lambda: self._step_speed(1))
        speed_menu.addAction("Normal Speed\t=", lambda: self.speed_combo.setCurrentIndex(2))
        speed_menu.addAction("Slower\t[", lambda: self._step_speed(-1))
        speed_menu.addSeparator()
        for idx, rate in enumerate((0.5, 0.75, 1.0, 1.25, 1.5, 2.0)):
            speed_menu.addAction(
                f"{rate:.2f}x",
                lambda _=False, i=idx: self.speed_combo.setCurrentIndex(i),
            )
        play_menu.addSeparator()
        play_menu.addAction("Jump Forward 10s", lambda: self.engine.seek_relative_ms(10_000))
        play_menu.addAction("Jump Backward 10s", lambda: self.engine.seek_relative_ms(-10_000))
        play_menu.addAction("Jump to Specific Time...", self.jump_to_time_dialog, QKeySequence("Ctrl+T"))
        play_menu.addSeparator()
        play_menu.addAction("Frame-by-Frame Step (E)", self.frame_step)
        play_menu.addAction("A-B Loop (Set A / Set B / Clear)", self.toggle_ab_loop)
        repeat_menu = play_menu.addMenu("Repeat / Shuffle")
        for label, mode in (("Repeat Off", "off"), ("Repeat One", "one"), ("Repeat All", "all")):
            repeat_menu.addAction(label, lambda _=False, m=mode: self._set_repeat_mode(m))
        shuffle_act = QAction("Shuffle", self, checkable=True)
        shuffle_act.toggled.connect(self._set_shuffle)
        repeat_menu.addAction(shuffle_act)
        play_menu.addSeparator()
        play_menu.addAction("Play / Pause (Space)", self.toggle_play)
        play_menu.addAction("Stop", self.stop_playback)
        play_menu.addAction("Previous", self.play_previous)
        play_menu.addAction("Next", self.play_next)
        play_menu.addAction("Record", self.toggle_record)

        # Audio
        self.audio_menu = menu_bar.addMenu("&Audio")
        self.audio_menu.aboutToShow.connect(self._populate_audio_menu)

        # Video
        video_menu = menu_bar.addMenu("&Video")
        self.video_track_menu = video_menu.addMenu("Video Track")
        self.video_track_menu.aboutToShow.connect(self._populate_video_track_menu)
        video_menu.addSeparator()
        video_menu.addAction("Fullscreen (F)", self.toggle_fullscreen)
        video_menu.addAction("Floating Picture-in-Picture (Shift+P)", self.toggle_pip)
        fit_act = QAction("Always Fit Window", self, checkable=True, checked=True)
        fit_act.toggled.connect(lambda on: self.engine.set_video_scale(0.0 if on else 1.0))
        video_menu.addAction(fit_act)
        self._always_on_top_act = QAction("Always on Top", self, checkable=True)
        self._always_on_top_act.toggled.connect(self.set_always_on_top)
        video_menu.addAction(self._always_on_top_act)
        video_menu.addSeparator()
        zoom_menu = video_menu.addMenu("Zoom")
        for label, scale in (("1:4 Quarter", 0.25), ("1:2 Half", 0.5), ("1:1 Original", 1.0), ("2:1 Double", 2.0)):
            zoom_menu.addAction(label, lambda _=False, s=scale, lb=label: self._set_zoom(s, lb))
        aspect_menu = video_menu.addMenu("Aspect Ratio")
        for label, ratio in VIDEO_RATIO_PRESETS:
            aspect_menu.addAction(label, lambda _=False, r=ratio, lb=label: self._set_aspect_ratio(r, lb))
        crop_menu = video_menu.addMenu("Crop")
        for label, crop in VIDEO_RATIO_PRESETS:
            crop_menu.addAction(label, lambda _=False, c=crop, lb=label: self._set_crop(c, lb))
        video_menu.addSeparator()
        deint_menu = video_menu.addMenu("Deinterlace")
        for label, state in (("Off", "off"), ("Automatic", "auto"), ("On", "on")):
            act = QAction(label, self, checkable=True, checked=(self._deint_state == state))
            act.triggered.connect(lambda _=False, s=state, lb=label: self._set_deinterlace_state(s, lb))
            deint_menu.addAction(act)
        deint_mode_menu = video_menu.addMenu("Deinterlace mode")
        for label, mode in (
            ("Discard", "discard"),
            ("Blend", "blend"),
            ("Mean", "mean"),
            ("Bob", "bob"),
            ("Linear", "linear"),
            ("X", "x"),
            ("Yadif", "yadif"),
            ("Yadif (2x)", "yadif2x"),
            ("Phosphor", "phosphor"),
            ("Film NTSC (IVTC)", "ivtc"),
        ):
            act = QAction(label, self, checkable=True, checked=(self._deint_mode == mode))
            act.triggered.connect(lambda _=False, m=mode, lb=label: self._set_deinterlace(m, lb))
            deint_mode_menu.addAction(act)
        rot_menu = video_menu.addMenu("Rotate / Flip")
        for label, rot in (("Normal", None), ("Rotate 90°", "90"), ("Rotate 180°", "180"), ("Rotate 270°", "270"), ("Flip Horizontal", "hflip"), ("Flip Vertical", "vflip")):
            rot_menu.addAction(label, lambda _=False, r=rot, lb=label: self._set_rotation(r, lb))
        video_menu.addSeparator()
        video_menu.addAction("Take Snapshot", self.take_snapshot, QKeySequence("Shift+S"))
        video_menu.addAction("Resync Video Frame (Shift+V)", self.resync_video)

        # Subtitle
        self.sub_menu = menu_bar.addMenu("S&ubtitle")
        self.sub_menu.aboutToShow.connect(self._populate_subtitle_menu)

        # Tools
        tools_menu = menu_bar.addMenu("&Tools")
        tools_menu.addAction("Effects and Filters...", lambda: self.open_effects_dialog(0), QKeySequence("Ctrl+E"))
        tools_menu.addAction("Track Synchronization", lambda: self.open_effects_dialog(2))
        tools_menu.addSeparator()
        tools_menu.addAction("Media Information...", self.show_media_info, QKeySequence("Ctrl+I"))
        tools_menu.addAction("Codec Information...", self.show_media_info, QKeySequence("Ctrl+J"))
        tools_menu.addAction("Messages...", self.show_messages_dialog, QKeySequence("Ctrl+M"))
        tools_menu.addSeparator()
        tools_menu.addAction("Preferences...", self.show_preferences_dialog, QKeySequence("Ctrl+P"))

        # View
        self.view_menu = menu_bar.addMenu("&View")
        self._restart_update_act = QAction("● Restart to Update", self)
        self._restart_update_act.setVisible(False)
        self._restart_update_act.triggered.connect(lambda: get_update_manager().launch_installer_and_quit())
        self.view_menu.addAction(self._restart_update_act)
        self.view_menu.addAction("Playlist", self.toggle_playlist, QKeySequence("Ctrl+L"))
        self._docked_act = QAction("Docked Playlist", self, checkable=True, checked=True)
        self._docked_act.toggled.connect(self.set_docked_playlist)
        self.view_menu.addAction(self._docked_act)
        pl_mode_menu = self.view_menu.addMenu("Playlist View Mode")
        for mode_label in ("Icons", "Detailed List", "List", "PictureFlow"):
            act = QAction(mode_label, self, checkable=True, checked=(self._playlist_view_mode == mode_label))
            act.triggered.connect(lambda _=False, m=mode_label: self.set_playlist_view_mode(m))
            pl_mode_menu.addAction(act)
        self.view_menu.addAction("Floating PiP (Shift+P)", self.toggle_pip)
        self.view_menu.addSeparator()
        self.view_menu.addAction(self._always_on_top_act)
        self.view_menu.addSeparator()
        self._minimal_act = QAction("Minimal Interface", self, checkable=True)
        self._minimal_act.setShortcut(QKeySequence("Ctrl+H"))
        self._minimal_act.toggled.connect(self.set_minimal_interface)
        self.view_menu.addAction(self._minimal_act)
        self.view_menu.addAction("Fullscreen Interface", self.toggle_fullscreen, QKeySequence("F11"))
        self._adv_ctrl_act = QAction("Advanced Controls", self, checkable=True)
        self._adv_ctrl_act.toggled.connect(self._toggle_advanced_controls)
        self.view_menu.addAction(self._adv_ctrl_act)
        self._status_bar_act = QAction("Status Bar", self, checkable=True, checked=True)
        self._status_bar_act.toggled.connect(self._on_status_bar_toggled)
        self.view_menu.addAction(self._status_bar_act)

        # Help
        help_menu = menu_bar.addMenu("&Help")
        help_menu.addAction("Keyboard & Control Shortcuts...", self._show_shortcuts_dialog, QKeySequence("F1"))
        help_menu.addSeparator()
        help_menu.addAction("Check for Updates...", self.check_for_updates)
        self._auto_dl_act = QAction("Automatically Download Updates", self, checkable=True)
        self._auto_dl_act.setChecked(get_auto_download_updates())
        self._auto_dl_act.toggled.connect(set_auto_download_updates)
        help_menu.addAction(self._auto_dl_act)
        help_menu.addSeparator()
        help_menu.addAction("About VideoKing", self._show_about)

    def _bind_shortcut(self, key: str, callback) -> None:
        QShortcut(QKeySequence(key), self, callback, context=Qt.ShortcutContext.WindowShortcut)
        QShortcut(QKeySequence(key), self.pip_window, callback, context=Qt.ShortcutContext.WindowShortcut)
        QShortcut(QKeySequence(key), self.pip_window.overlay, callback, context=Qt.ShortcutContext.WindowShortcut)

    def _build_shortcuts(self) -> None:
        self._bind_shortcut("Space", self.toggle_play)
        self._bind_shortcut("Left", lambda: self._seek_with_osd(-5_000))
        self._bind_shortcut("Right", lambda: self._seek_with_osd(5_000))
        self._bind_shortcut("Shift+Left", lambda: self._seek_with_osd(-3_000))
        self._bind_shortcut("Shift+Right", lambda: self._seek_with_osd(3_000))
        self._bind_shortcut("Alt+Left", lambda: self._seek_with_osd(-10_000))
        self._bind_shortcut("Alt+Right", lambda: self._seek_with_osd(10_000))
        self._bind_shortcut("Ctrl+Left", lambda: self._seek_with_osd(-60_000))
        self._bind_shortcut("Ctrl+Right", lambda: self._seek_with_osd(60_000))
        self._bind_shortcut("Ctrl+Alt+Left", lambda: self._seek_with_osd(-300_000))
        self._bind_shortcut("Ctrl+Alt+Right", lambda: self._seek_with_osd(300_000))
        self._bind_shortcut("Up", lambda: self._adjust_volume(5))
        self._bind_shortcut("Down", lambda: self._adjust_volume(-5))
        self._bind_shortcut("Ctrl+Up", lambda: self._adjust_volume(5))
        self._bind_shortcut("Ctrl+Down", lambda: self._adjust_volume(-5))
        self._bind_shortcut("M", self.toggle_mute)
        self._bind_shortcut("F", self.toggle_fullscreen)
        self._bind_shortcut("Shift+P", self.toggle_pip)
        self._bind_shortcut("N", self.play_next)
        self._bind_shortcut("P", self.play_previous)
        self._bind_shortcut("T", self._show_time_osd)
        self._bind_shortcut("R", self._toggle_shuffle)
        self._bind_shortcut("Shift+L", self._cycle_repeat_mode)
        self._bind_shortcut("S", self.open_subtitle_dialog)
        self._bind_shortcut("V", self.cycle_subtitle_track)
        self._bind_shortcut("Shift+V", self.resync_video)
        self._bind_shortcut("B", self.cycle_audio_track)
        self._bind_shortcut("A", self.cycle_aspect_ratio)
        self._bind_shortcut("C", self.cycle_crop)
        self._bind_shortcut("Z", self.cycle_zoom)
        self._bind_shortcut("G", lambda: self._adjust_sub_delay(-50))
        self._bind_shortcut("H", lambda: self._adjust_sub_delay(50))
        self._bind_shortcut("Shift+G", self.auto_sync_subtitles)
        self._bind_shortcut("J", lambda: self._adjust_audio_delay(-50))
        self._bind_shortcut("K", lambda: self._adjust_audio_delay(50))
        self._bind_shortcut("E", self.frame_step)
        self._bind_shortcut("Shift+R", self.toggle_record)
        self._bind_shortcut("Shift+S", self.take_snapshot)
        self._bind_shortcut("Shift+A", self.toggle_ab_loop)
        self._bind_shortcut("[", lambda: self._step_speed(-1))
        self._bind_shortcut("]", lambda: self._step_speed(1))
        self._bind_shortcut("-", lambda: self._step_speed(-1))
        self._bind_shortcut("+", lambda: self._step_speed(1))
        self._bind_shortcut("=", lambda: self.speed_combo.setCurrentIndex(2))
        self._bind_shortcut("L", self.toggle_playlist)
        self._bind_shortcut("Escape", self._exit_fullscreen_or_pip)
        for idx in range(1, 10):
            QShortcut(
                QKeySequence(f"Ctrl+{idx}"),
                self,
                lambda i=idx - 1: self._open_recent_index(i),
            )

    # --- Dynamic Menus ---

    def _populate_audio_menu(self) -> None:
        self.audio_menu.clear()
        tracks = self.engine.get_audio_tracks()
        current = self.engine.get_current_audio_track()
        track_menu = self.audio_menu.addMenu("Audio Track")
        if not tracks:
            act = track_menu.addAction("No audio tracks")
            act.setEnabled(False)
        else:
            for tid, name in tracks:
                act = QAction(name, self, checkable=True, checked=(tid == current))
                act.triggered.connect(lambda _=False, t=tid: self.engine.set_audio_track(t))
                track_menu.addAction(act)
        self.audio_menu.addSeparator()
        dev_menu = self.audio_menu.addMenu("Audio Device")
        devices = self.engine.get_audio_devices()
        if not devices:
            act = dev_menu.addAction("Default")
            act.setEnabled(False)
        else:
            for dev_id, desc in devices:
                dev_menu.addAction(desc, lambda _=False, d=dev_id, lb=desc: (self.engine.set_audio_device(d), self.show_osd(f"Audio Device: {lb}")))
        stereo_menu = self.audio_menu.addMenu("Stereo Mode")
        for label, ch in (("Stereo", 1), ("Reverse Stereo", 2), ("Left", 3), ("Right", 4), ("Dolby Surround", 5)):
            stereo_menu.addAction(label, lambda _=False, c=ch: self.engine.set_stereo_mode(c))
        vis_menu = self.audio_menu.addMenu("Visualizations")
        cur_vis = self.engine._visualization
        for label, vkey in (
            ("Disable", None),
            ("Spectrometer", "spectrometer"),
            ("Scope", "scope"),
            ("Spectrum", "spectrum"),
            ("VU meter", "vuMeter"),
            ("Goom", "goom"),
            ("projectM", "projectm"),
            ("3D spectrum", "glspectrum"),
        ):
            act = QAction(label, self, checkable=True, checked=(cur_vis == vkey))
            act.triggered.connect(lambda _=False, vk=vkey, lb=label: self._set_visualization(vk, lb))
            vis_menu.addAction(act)
        self.audio_menu.addSeparator()
        self.audio_menu.addAction("Increase Volume", lambda: self._adjust_volume(5))
        self.audio_menu.addAction("Decrease Volume", lambda: self._adjust_volume(-5))
        self.audio_menu.addAction("Mute (M)", self.toggle_mute)
        self._invert_wheel_act = QAction("Invert Scroll Volume", self, checkable=True)
        self._invert_wheel_act.setChecked(self._invert_wheel_volume)
        self._invert_wheel_act.toggled.connect(self._on_invert_wheel_toggled)
        self.audio_menu.addAction(self._invert_wheel_act)

    def _set_visualization(self, vis_key: Optional[str], label: str) -> None:
        self.engine.set_visualization(vis_key)
        self.audio_canvas.set_visualization(vis_key)
        self.show_osd(f"Visualization: {label}")

    def _populate_recent_menu(self) -> None:
        self.recent_menu.clear()
        if not self._recent_media:
            act = self.recent_menu.addAction("Empty")
            act.setEnabled(False)
            return
        for i, path in enumerate(self._recent_media[:10]):
            label = f"{i + 1}: {Path(path).name if '://' not in path else path}"
            act = QAction(label, self)
            if i < 9:
                act.setShortcut(QKeySequence(f"Ctrl+{i + 1}"))
            act.triggered.connect(lambda _=False, p=path: self._open_single(p))
            self.recent_menu.addAction(act)
        self.recent_menu.addSeparator()
        self.recent_menu.addAction("Clear", self._clear_recent_media)

    def _open_recent_index(self, idx: int) -> None:
        if 0 <= idx < len(self._recent_media):
            self._open_single(self._recent_media[idx])

    def _clear_recent_media(self) -> None:
        self._recent_media.clear()
        self.statusBar().showMessage("Recent media cleared", 2500)

    def _populate_chapter_menu(self) -> None:
        self.chapter_menu.clear()
        count = self.engine.get_chapter_count()
        current = self.engine.get_chapter()
        if count <= 0:
            act = self.chapter_menu.addAction("No chapters")
            act.setEnabled(False)
            return
        for i in range(count):
            act = QAction(f"Chapter {i + 1}", self, checkable=True, checked=(i == current))
            act.triggered.connect(lambda _=False, ch=i: self.engine.set_chapter(ch))
            self.chapter_menu.addAction(act)

    def _populate_bookmarks_menu(self) -> None:
        self.bookmarks_menu.clear()
        self.bookmarks_menu.addAction("Add Bookmark at Current Time", self._add_bookmark)
        self.bookmarks_menu.addAction("Clear Bookmarks", lambda: self._bookmarks.clear())
        if self._bookmarks:
            self.bookmarks_menu.addSeparator()
            for label, ms in self._bookmarks:
                self.bookmarks_menu.addAction(label, lambda _=False, t=ms: self.engine.seek_ms(t))

    def _populate_video_track_menu(self) -> None:
        self.video_track_menu.clear()
        tracks = self.engine.get_video_tracks()
        current = self.engine.get_current_video_track()
        if not tracks:
            act = self.video_track_menu.addAction("No video tracks")
            act.setEnabled(False)
            return
        for tid, name in tracks:
            act = QAction(name, self, checkable=True, checked=(tid == current))
            act.triggered.connect(lambda _=False, t=tid: self.engine.set_video_track(t))
            self.video_track_menu.addAction(act)

    def _populate_subtitle_menu(self) -> None:
        self.sub_menu.clear()
        self.sub_menu.addAction("Add Subtitle File...", self.open_subtitle_file_dialog)
        self.sub_menu.addAction("Download Subtitles... (S)", self.open_subtitle_dialog)
        self.sub_menu.addSeparator()

        tracks = self.engine.get_subtitle_tracks()
        current = self.engine.get_current_subtitle_track()
        track_menu = self.sub_menu.addMenu("Sub Track")
        if not tracks:
            act = track_menu.addAction("No subtitle tracks")
            act.setEnabled(False)
        else:
            for tid, name in tracks:
                act = QAction(name, self, checkable=True, checked=(tid == current))
                act.triggered.connect(lambda _=False, t=tid: self.engine.set_subtitle_track(t))
                track_menu.addAction(act)

        self.sub_menu.addSeparator()
        self.sub_menu.addAction("Auto-Sync Subtitles", self.auto_sync_subtitles, QKeySequence("Shift+G"))
        self.sub_menu.addAction("Delay -0.5s", lambda: self._adjust_sub_delay(-500))
        self.sub_menu.addAction("Delay +0.5s", lambda: self._adjust_sub_delay(500))
        self.sub_menu.addAction("Reset Delay (0ms)", lambda: self._adjust_sub_delay(0, reset=True))
        self.sub_menu.addSeparator()
        self.sub_menu.addAction("Subtitle Font / Size / Position...", self.open_subtitle_style_dialog)

    # --- Media & Playlist Actions ---

    def open_file_dialog(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Select one or more files to open", "", VIDEO_FILTER)
        if not files:
            return
        for f in files:
            self._add_to_playlist(f)
        self._play_playlist_index(len(self._playlist) - len(files))

    def open_media_panel(self, initial_tab: int = 0) -> None:
        from .open_media_dialog import OpenMediaDialog

        dlg = OpenMediaDialog(initial_tab=initial_tab, parent=self)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_sources:
            start_idx = len(self._playlist)
            for src in dlg.selected_sources:
                self._add_to_playlist(src)
            self._play_playlist_index(start_idx)
            if dlg.selected_subtitle:
                self._load_subtitle_file(dlg.selected_subtitle)

    def open_url_dialog(self) -> None:
        url, ok = QInputDialog.getText(
            self, "Open Network Stream", "Please enter a network URL:"
        )
        if ok and url.strip():
            self._add_to_playlist(url.strip())
            self._play_playlist_index(len(self._playlist) - 1)

    def open_folder_dialog(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Open Media Folder")
        if not folder:
            return
        exts = {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v", ".ts", ".mp3", ".flac", ".wav"}
        added = [str(p) for p in sorted(Path(folder).iterdir()) if p.is_file() and p.suffix.lower() in exts]
        if not added:
            self.statusBar().showMessage("No media files found in folder.", 3000)
            return
        start_idx = len(self._playlist)
        for f in added:
            self._add_to_playlist(f)
        self._play_playlist_index(start_idx)

    def clear_playlist(self) -> None:
        self.stop_playback()
        self._playlist.clear()
        self._playlist_index = -1
        self.playlist_widget.clear()

    def jump_to_time_dialog(self) -> None:
        text, ok = QInputDialog.getText(self, "Jump to Time", "Enter time (MM:SS or HH:MM:SS):")
        if not ok or not text.strip():
            return
        parts = [p for p in text.strip().split(":") if p.isdigit()]
        if len(parts) == 2:
            secs = int(parts[0]) * 60 + int(parts[1])
        elif len(parts) == 3:
            secs = int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
        else:
            return
        self.engine.seek_ms(secs * 1000)

    def set_always_on_top(self, enabled: bool) -> None:
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        self.show()
        self.engine.bind_hwnd(int(self.video_surface.winId()))

    def take_snapshot(self) -> None:
        pics_dir = Path.home() / "Pictures"
        pics_dir.mkdir(parents=True, exist_ok=True)
        ok = self.engine.take_snapshot(str(pics_dir))
        msg = f"Snapshot saved to {pics_dir.name}" if ok else "Snapshot failed (no video playing)"
        self.show_osd("Snapshot saved" if ok else "No video playing")
        self.statusBar().showMessage(msg, 3500)

    def show_media_info(self) -> None:
        src = self.engine.current_source or "None"
        length = format_time_ms(self.engine.get_length_ms())
        audio_cnt = len(self.engine.get_audio_tracks())
        sub_cnt = max(0, len(self.engine.get_subtitle_tracks()) - 1)
        QMessageBox.information(
            self,
            "Media Information",
            f"Source: {src}\nDuration: {length}\nAudio tracks: {audio_cnt}\nSubtitle tracks: {sub_cnt}",
        )

    @staticmethod
    def _parse_playlist_file(path: Path) -> list[tuple[str, str]]:
        """Parse .xspf, .m3u/.m3u8, or .pls into [(source, display_title), ...]."""
        ext = path.suffix.lower()
        base_dir = path.parent
        items: list[tuple[str, str]] = []

        def _resolve_loc(loc: str) -> str:
            loc = loc.strip()
            if loc.startswith("file://"):
                parsed = urllib.parse.urlparse(loc)
                p = urllib.parse.unquote(parsed.path)
                if sys.platform == "win32" and len(p) >= 3 and p[0] == "/" and p[2] == ":":
                    p = p[1:]
                return p
            if "://" in loc:
                return loc
            candidate = Path(loc)
            if not candidate.is_absolute():
                candidate = base_dir / candidate
            return str(candidate)

        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            return items

        if ext == ".xspf":
            try:
                root = ET.fromstring(text)
                for track in root.iter():
                    if track.tag.rsplit("}", 1)[-1] != "track":
                        continue
                    loc = ""
                    title = ""
                    for child in track:
                        tag = child.tag.rsplit("}", 1)[-1]
                        if tag == "location" and child.text:
                            loc = child.text.strip()
                        elif tag == "title" and child.text:
                            title = child.text.strip()
                    if loc:
                        resolved = _resolve_loc(loc)
                        items.append((resolved, title or (Path(resolved).name if "://" not in resolved else resolved)))
            except Exception:
                pass
        elif ext in (".m3u", ".m3u8"):
            pending_title = ""
            for raw in text.splitlines():
                line = raw.strip()
                if not line:
                    continue
                if line.startswith("#EXTINF:"):
                    if "," in line:
                        pending_title = line.split(",", 1)[1].strip()
                    continue
                if line.startswith("#"):
                    continue
                resolved = _resolve_loc(line)
                items.append((resolved, pending_title or (Path(resolved).name if "://" not in resolved else resolved)))
                pending_title = ""
        elif ext == ".pls":
            entries: dict[str, str] = {}
            titles: dict[str, str] = {}
            for raw in text.splitlines():
                line = raw.strip()
                if "=" not in line:
                    continue
                k, v = line.split("=", 1)
                kl = k.strip().lower()
                if kl.startswith("file"):
                    entries[kl[4:]] = v.strip()
                elif kl.startswith("title"):
                    titles[kl[5:]] = v.strip()
            for key in sorted(entries, key=lambda s: int(s) if s.isdigit() else 9999):
                resolved = _resolve_loc(entries[key])
                t = titles.get(key, "")
                items.append((resolved, t or (Path(resolved).name if "://" not in resolved else resolved)))
        return items

    def _add_to_playlist(self, source: str) -> None:
        if "://" not in source:
            p = Path(source)
            if p.is_file() and p.suffix.lower() in (".xspf", ".m3u", ".m3u8", ".pls"):
                parsed = self._parse_playlist_file(p)
                if parsed:
                    for item_src, item_label in parsed:
                        self._playlist.append(item_src)
                        it = QListWidgetItem(item_label)
                        it.setToolTip(item_label)
                        self.playlist_widget.addItem(it)
                    return
        self._playlist.append(source)
        label = Path(source).name if "://" not in source else source
        it = QListWidgetItem(label)
        it.setToolTip(label)
        self.playlist_widget.addItem(it)

    def _play_playlist_index(self, idx: int) -> None:
        if 0 <= idx < len(self._playlist):
            self._save_current_position()
            self._playlist_index = idx
            self.playlist_widget.setCurrentRow(idx)
            source = self._playlist[idx]
            if source in self._recent_media:
                self._recent_media.remove(source)
            self._recent_media.insert(0, source)
            self._recent_media = self._recent_media[:15]
            self._persist_history()

            if is_web_embed_url(source):
                if self._is_pip:
                    self.exit_pip()
                self.engine.stop()
                self._load_web_embed(source)
                self.setWindowTitle("Online Stream - VideoKing")
                self.statusBar().showMessage(f"Playing stream: {source}")
                return

            self._stop_web_embed()
            audio_exts = {".mp3", ".flac", ".wav", ".aac", ".ogg", ".opus", ".m4a", ".wma"}
            is_audio_hint = "://" not in source and Path(source).suffix.lower() in audio_exts
            name = Path(source).name if "://" not in source else source
            stem = Path(source).stem if "://" not in source else source
            if is_audio_hint:
                self.audio_canvas.set_metadata(stem)
                self.video_stack.setCurrentIndex(3)
            else:
                self.video_stack.setCurrentIndex(1)
            self.engine.bind_hwnd(int(self.video_surface.winId()))
            self.engine.load_media(source, auto_play=True)
            self.setWindowTitle(f"{name} - VideoKing")
            self.statusBar().showMessage(name)

            saved_ms = self._saved_positions.get(source, 0)
            if saved_ms > 5000:
                self._pending_resume_ms = saved_ms
                self.resume_label.setText(
                    f"Do you want to restart the playback where left off? ({format_time_ms(saved_ms)})"
                )
                self.resume_banner.show()
                self._resume_hide_timer.start(9000)
            else:
                self._pending_resume_ms = None
                self.resume_banner.hide()

    def _continue_playback(self) -> None:
        self.resume_banner.hide()
        if self._pending_resume_ms is not None:
            self.engine.seek_ms(self._pending_resume_ms)
            self.show_osd(f"Resumed at {format_time_ms(self._pending_resume_ms)}")

    def _save_current_position(self) -> None:
        src = self.engine.current_source
        if not src:
            return
        pos = self.engine.get_time_ms()
        length = self.engine.get_length_ms()
        if pos > 5000 and (length == 0 or pos < length - 5000):
            self._saved_positions[src] = pos
        elif src in self._saved_positions and length > 0 and pos >= length - 5000:
            self._saved_positions.pop(src, None)
        self._persist_history()

    def _persist_history(self) -> None:
        cfg = load_config()
        cfg["recent_media"] = self._recent_media[:15]
        cfg["playback_positions"] = self._saved_positions
        save_config(cfg)

    def _on_status_bar_toggled(self, _on: bool) -> None:
        self._sync_chrome_visibility()
        self._save_settings()

    def _save_settings(self) -> None:
        if getattr(self, "_restoring_settings", False):
            return
        cfg = load_config()
        cfg["settings"] = {
            "volume": self.engine.get_volume(),
            "muted": self.engine.is_muted(),
            "status_bar": self._status_bar_act.isChecked(),
            "always_on_top": self._always_on_top_act.isChecked(),
            "minimal_mode": self._minimal_act.isChecked(),
            "advanced_controls": self._adv_ctrl_act.isChecked(),
            "docked_playlist": self._docked_act.isChecked(),
            "playlist_visible": self.playlist_panel.isVisible(),
            "playlist_view_mode": self._playlist_view_mode,
            "show_remaining_time": self._show_remaining_time,
            "repeat_mode": self._repeat_mode,
            "shuffle": self._shuffle,
            "invert_wheel_volume": self._invert_wheel_volume,
            "playback_rate": float(self.speed_combo.currentData() or 1.0),
            "window_width": self.width(),
            "window_height": self.height(),
            "window_maximized": self.isMaximized(),
        }
        save_config(cfg)

    def _restore_settings(self, cfg: dict) -> None:
        s = cfg.get("settings")
        if not isinstance(s, dict):
            return
        self._restoring_settings = True
        try:
            if "window_width" in s and "window_height" in s:
                self.resize(max(480, int(s["window_width"])), max(320, int(s["window_height"])))
            if "volume" in s:
                vol = max(0, min(125, int(s["volume"])))
                self.engine.set_volume(vol)
                self.volume_ramp.set_volume(vol)
            if s.get("muted"):
                self.engine.set_mute(True)
                self.volume_ramp.set_muted(True)
                self.mute_btn.setIcon(self._ic_vol_mute)
            if "show_remaining_time" in s:
                self._show_remaining_time = bool(s["show_remaining_time"])
            if s.get("repeat_mode") in ("off", "one", "all"):
                self._repeat_mode = s["repeat_mode"]
            if "shuffle" in s:
                self._shuffle = bool(s["shuffle"])
            if "invert_wheel_volume" in s:
                self._invert_wheel_volume = bool(s["invert_wheel_volume"])
            if "playback_rate" in s:
                target_rate = float(s["playback_rate"])
                for i in range(self.speed_combo.count()):
                    if abs(float(self.speed_combo.itemData(i)) - target_rate) < 0.01:
                        self.speed_combo.setCurrentIndex(i)
                        break
            if "docked_playlist" in s:
                self._docked_act.setChecked(bool(s["docked_playlist"]))
            if s.get("playlist_view_mode") in ("List", "Icons"):
                self._playlist_view_mode = s["playlist_view_mode"]
            if "playlist_visible" in s:
                self.playlist_panel.setVisible(bool(s["playlist_visible"]))
            if "advanced_controls" in s:
                self._adv_ctrl_act.setChecked(bool(s["advanced_controls"]))
            if "always_on_top" in s:
                aot = bool(s["always_on_top"])
                self._always_on_top_act.blockSignals(True)
                self._always_on_top_act.setChecked(aot)
                self._always_on_top_act.blockSignals(False)
                if aot:
                    self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            if "minimal_mode" in s:
                mm = bool(s["minimal_mode"])
                self._minimal_mode = mm
                self._minimal_act.blockSignals(True)
                self._minimal_act.setChecked(mm)
                self._minimal_act.blockSignals(False)
            if "status_bar" in s:
                sb = bool(s["status_bar"])
                self._status_bar_act.blockSignals(True)
                self._status_bar_act.setChecked(sb)
                self._status_bar_act.blockSignals(False)
            self._sync_chrome_visibility()
        finally:
            self._restoring_settings = False

    def play_previous(self) -> None:
        if self._playlist_index > 0:
            self._play_playlist_index(self._playlist_index - 1)

    def play_next(self) -> None:
        if self._playlist_index + 1 < len(self._playlist):
            self._play_playlist_index(self._playlist_index + 1)

    def _load_web_embed(self, url: str) -> None:
        self._current_web_url = url
        if self._web_view is None:
            try:
                from PySide6.QtWebEngineWidgets import QWebEngineView

                self._web_view = QWebEngineView(self.web_player_container)
                self._web_view_host.addWidget(self._web_view, 1)
            except Exception as exc:
                self.statusBar().showMessage(f"Web player unavailable ({exc}); opening in browser", 5000)
                webbrowser.open(url)
                return
        self.video_stack.setCurrentIndex(3)
        self._web_view.setUrl(QUrl(url))

    def _stop_web_embed(self) -> None:
        self._current_web_url = None
        if self._web_view is not None:
            self._web_view.setUrl(QUrl("about:blank"))

    def _open_web_in_browser(self) -> None:
        if self._current_web_url:
            webbrowser.open(self._current_web_url)

    def stop_playback(self) -> None:
        self._stop_web_embed()
        self.engine.stop()
        if not self._is_pip:
            self.video_stack.setCurrentIndex(0)
        self.statusBar().showMessage("Stopped")

    def _on_playlist_double_click(self, item: QListWidgetItem) -> None:
        self._play_playlist_index(self.playlist_widget.row(item))

    def toggle_playlist(self) -> None:
        self.playlist_panel.setVisible(not self.playlist_panel.isVisible())

    # --- Playback & Sync ---

    def toggle_play(self) -> None:
        if self.engine.current_source is None and self._playlist:
            self._play_playlist_index(0)
            return
        if self._woke_from_sleep and self.engine.current_source and not self.engine.is_playing():
            self._woke_from_sleep = False
            self.engine.reload_at_ms(self.engine.get_time_ms(), auto_play=True)
            return
        self._woke_from_sleep = False
        was_playing = self.engine.is_playing()
        self.engine.toggle_play()
        if not was_playing:
            resync_ms = self.engine.consume_paused_seek_resync()
            if resync_ms is not None:
                QTimer.singleShot(90, lambda ms=resync_ms: self._resync_after_paused_seek(ms))

    def _resync_after_paused_seek(self, target_ms: int) -> None:
        if self.engine.is_playing():
            self.engine.seek_ms(target_ms)

    def resync_video(self) -> None:
        if not self.engine.current_source:
            return
        self.engine.reload_at_ms(self.engine.get_time_ms(), auto_play=True)
        self.show_osd("Resyncing video...")

    def show_osd(self, text: str) -> None:
        anchor = self.pip_window if self._is_pip else self.centralWidget()
        self.osd.show_message(text, anchor)

    def toggle_mute(self) -> None:
        muted = self.engine.toggle_mute()
        self.mute_btn.setIcon(self._ic_vol_mute if muted else self._ic_vol_on)
        self.volume_ramp.set_muted(muted)
        self.show_osd("Audio: Muted" if muted else f"Volume: {self.engine.get_volume()}%")

    def _on_volume_changed(self, value: int) -> None:
        self.engine.set_volume(value)
        self.show_osd(f"Volume: {value}%")

    def _on_pip_volume_changed(self, value: int) -> None:
        self.engine.set_volume(value)
        self.volume_ramp.set_volume(value)
        self.show_osd(f"Volume: {value}%")

    def _show_time_osd(self) -> None:
        pos = self.engine.get_time_ms()
        length = self.engine.get_length_ms()
        if length > 0:
            self.show_osd(f"{format_time_ms(pos)} / {format_time_ms(length)}")
        else:
            self.show_osd(format_time_ms(pos))

    def _toggle_shuffle(self) -> None:
        self._shuffle = not self._shuffle
        self._save_settings()
        self.show_osd(f"Shuffle: {'On' if self._shuffle else 'Off'}")

    def _cycle_repeat_mode(self) -> None:
        order = ("off", "one", "all")
        nxt = order[(order.index(self._repeat_mode) + 1) % len(order)]
        self._set_repeat_mode(nxt)
        self._save_settings()
        self.show_osd(f"Repeat: {nxt.title()}")

    def _on_invert_wheel_toggled(self, enabled: bool) -> None:
        self._invert_wheel_volume = enabled
        self._save_settings()

    def _on_video_wheel(self, delta: int) -> None:
        if self._invert_wheel_volume:
            delta = -delta
        self._wheel_accum += delta
        step_threshold = 60
        while abs(self._wheel_accum) >= step_threshold:
            if self._wheel_accum > 0:
                self._adjust_volume(5)
                self._wheel_accum -= step_threshold
            else:
                self._adjust_volume(-5)
                self._wheel_accum += step_threshold

    def _adjust_volume(self, delta: int) -> None:
        new_vol = max(0, min(200, self.engine.get_volume() + delta))
        self.engine.set_volume(new_vol)
        self.volume_ramp.set_volume(new_vol)
        self.show_osd(f"Volume: {new_vol}%")

    def _step_speed(self, delta: int) -> None:
        idx = max(0, min(self.speed_combo.count() - 1, self.speed_combo.currentIndex() + delta))
        self.speed_combo.setCurrentIndex(idx)

    def _set_aspect_ratio(self, ratio: Optional[str], label: str) -> None:
        self.engine.set_aspect_ratio(ratio)
        self.show_osd(f"Aspect Ratio: {label}")

    def _set_crop(self, crop: Optional[str], label: str) -> None:
        self.engine.set_crop(crop)
        self.show_osd(f"Crop: {label}")

    def cycle_aspect_ratio(self) -> None:
        self._aspect_idx = (self._aspect_idx + 1) % len(VIDEO_RATIO_PRESETS)
        label, ratio = VIDEO_RATIO_PRESETS[self._aspect_idx]
        self._set_aspect_ratio(ratio, label)

    def cycle_crop(self) -> None:
        self._crop_idx = (self._crop_idx + 1) % len(VIDEO_RATIO_PRESETS)
        label, crop = VIDEO_RATIO_PRESETS[self._crop_idx]
        self._set_crop(crop, label)

    def cycle_zoom(self) -> None:
        presets = (
            ("1:4 Quarter", 0.25),
            ("1:2 Half", 0.5),
            ("1:1 Original", 1.0),
            ("2:1 Double", 2.0),
            ("Fit Window", 0.0),
        )
        self._zoom_idx = (self._zoom_idx + 1) % len(presets)
        label, scale = presets[self._zoom_idx]
        self._set_zoom(scale, label)

    def cycle_audio_track(self) -> None:
        chosen = self.engine.cycle_audio_track()
        if chosen:
            self.show_osd(f"Audio Track: {chosen}")
            self.statusBar().showMessage(f"Audio Track: {chosen}", 2500)

    def _get_subtitle_badge(self) -> tuple[bool, str]:
        tracks = self.engine.get_subtitle_tracks()
        active_ids = [tid for tid, _ in tracks if tid != -1]
        cur = self.engine.get_current_subtitle_track()
        if cur == -1 or cur not in active_ids:
            return False, "CC"
        if len(active_ids) > 1:
            idx = active_ids.index(cur) + 1
            return True, f"CC {idx}"
        return True, "CC"

    def _update_cc_button(self) -> tuple[bool, str]:
        sub_active, sub_label = self._get_subtitle_badge()
        if (
            self.sub_dl_btn.text() != sub_label
            or self.sub_dl_btn.property("subActive") != sub_active
        ):
            self.sub_dl_btn.setText(sub_label)
            self.sub_dl_btn.setFixedSize(34 if len(sub_label) > 2 else 24, 20)
            self.sub_dl_btn.setProperty("subActive", sub_active)
            self.sub_dl_btn.style().unpolish(self.sub_dl_btn)
            self.sub_dl_btn.style().polish(self.sub_dl_btn)
        return sub_active, sub_label

    def cycle_subtitle_track(self) -> None:
        chosen = self.engine.cycle_subtitle_track()
        self._update_cc_button()
        if chosen:
            self.show_osd(f"Subtitle: {chosen}")
            self.statusBar().showMessage(f"Subtitle: {chosen}", 2500)
        else:
            self.show_osd("No subtitle tracks")

    def _seek_with_osd(self, delta_ms: int) -> None:
        self.engine.seek_relative_ms(delta_ms)
        secs = abs(delta_ms) // 1000
        sign = "+" if delta_ms >= 0 else "-"
        if secs >= 60 and secs % 60 == 0:
            self.show_osd(f"{sign}{secs // 60} min")
        else:
            self.show_osd(f"{sign}{secs}s")

    def _toggle_remaining_time(self) -> None:
        self._show_remaining_time = not self._show_remaining_time

    def _on_speed_changed(self) -> None:
        rate = float(self.speed_combo.currentData())
        self.engine.set_rate(rate)
        self.status_speed.setText(f"{rate:.2f}x")
        self.show_osd(f"Speed: {rate:.2f}x")

    def _on_seek_start(self) -> None:
        self._is_seeking = True

    def _on_seek_dragging(self, pos_ms: int) -> None:
        import time as _time

        length = self.engine.get_length_ms()
        self.time_current.setText(format_time_ms(pos_ms))
        if length > 0:
            right_str = f"-{format_time_ms(max(0, length - pos_ms))}" if self._show_remaining_time else format_time_ms(length)
            self.time_total.setText(right_str)
        now = _time.monotonic()
        interval = 0.08 if self.engine.is_playing() else 0.18
        if now - self._last_scrub_ts >= interval:
            self._last_scrub_ts = now
            self.engine.seek_ms(pos_ms)

    def _on_seek_end(self) -> None:
        self._is_seeking = False
        self.engine.seek_ms(self.seek_slider.value())

    def _sync_ui(self) -> None:
        now_mono = time.monotonic()
        if now_mono - self._last_tick_mono > 15.0 and self.engine.current_source:
            self._woke_from_sleep = True
        self._last_tick_mono = now_mono

        pos = self.engine.get_time_ms()
        length = self.engine.get_length_ms()
        playing = self.engine.is_playing()
        muted = self.engine.is_muted()

        self.play_btn.setIcon(self._ic_pause if playing else self._ic_play)
        self.mute_btn.setIcon(self._ic_vol_mute if muted else self._ic_vol_on)
        self.volume_ramp.set_muted(muted)

        cur_str = format_time_ms(pos)
        if length > 0:
            tot_str = format_time_ms(length)
            right_str = f"-{format_time_ms(max(0, length - pos))}" if self._show_remaining_time else tot_str
        else:
            tot_str = "--:--"
            right_str = "--:--"
        self.time_current.setText(cur_str)
        self.time_total.setText(right_str)
        self.status_time.setText(f"{cur_str}/{tot_str}")

        if not self._is_seeking:
            self.seek_slider.setRange(0, max(0, length))
            self.seek_slider.setValue(max(0, pos))

        if not self._is_pip and self.engine._current_source and self.video_stack.currentIndex() in (1, 3):
            has_video = self.engine.get_video_track_count() > 0
            if has_video:
                if self.video_stack.currentIndex() != 1:
                    self.video_stack.setCurrentIndex(1)
            elif length > 0 or playing:
                meta = self.engine.get_media_metadata()
                src = self.engine._current_source or ""
                fallback_title = Path(src).stem if "://" not in src else src
                title = meta.get("title") or fallback_title
                parts = [p for p in (meta.get("artist", ""), meta.get("album", "")) if p]
                self.audio_canvas.set_metadata(title, " — ".join(parts), meta.get("artwork_url", ""))
                self.audio_canvas.set_playing(playing)
                if self.video_stack.currentIndex() != 3:
                    self.video_stack.setCurrentIndex(3)

        sub_active, sub_label = self._update_cc_button()
        if self._is_pip:
            self.pip_window.overlay.sync_state(
                pos,
                length,
                playing,
                muted,
                volume=self.engine.get_volume(),
                sub_active=sub_active,
                sub_label=sub_label,
            )
        if self.isFullScreen():
            self.fs_overlay.sync_state(
                pos,
                length,
                playing,
                muted,
                self.engine.get_volume(),
                sub_active=sub_active,
                sub_label=sub_label,
            )

        # A-B Loop check
        if self._ab_start_ms is not None and self._ab_end_ms is not None and pos >= self._ab_end_ms:
            self.engine.seek_ms(self._ab_start_ms)

        # End-of-track Repeat / Shuffle / Quit handling
        if self.engine.get_state().value == 6 and self._playlist:  # vlc.State.Ended == 6
            if self._repeat_mode == "one":
                self._play_playlist_index(self._playlist_index)
            elif self._shuffle and len(self._playlist) > 1:
                choices = [i for i in range(len(self._playlist)) if i != self._playlist_index]
                self._play_playlist_index(random.choice(choices))
            elif self._playlist_index + 1 < len(self._playlist):
                self.play_next()
            elif self._repeat_mode == "all":
                self._play_playlist_index(0)
            elif self._quit_at_end:
                self.close()

    # --- Dialogs & Subtitles ---

    def _open_single(self, source: str) -> None:
        self._add_to_playlist(source)
        self._play_playlist_index(len(self._playlist) - 1)

    def open_from_clipboard(self) -> None:
        text = QApplication.clipboard().text().strip()
        if text:
            self._open_single(text)

    def save_playlist_dialog(self) -> None:
        if not self._playlist:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save Playlist", "playlist.m3u", "M3U Playlist (*.m3u)")
        if path:
            Path(path).write_text("\n".join(self._playlist), encoding="utf-8")
            self.statusBar().showMessage(f"Saved playlist to {Path(path).name}", 3000)

    def _add_bookmark(self) -> None:
        ms = self.engine.get_time_ms()
        self._bookmarks.append((f"Bookmark {len(self._bookmarks) + 1} ({format_time_ms(ms)})", ms))
        self.show_osd(f"Bookmarked {format_time_ms(ms)}")

    def _set_zoom(self, scale: float, label: str) -> None:
        self.engine.set_video_scale(scale)
        self.show_osd(f"Zoom: {label}")

    def _set_deinterlace_state(self, state: str, label: str) -> None:
        self._deint_state = state
        if state == "off":
            self.engine.set_deinterlace(None)
        else:
            self.engine.set_deinterlace(self._deint_mode)
        self.show_osd(f"Deinterlace: {label}")

    def _set_deinterlace(self, mode: Optional[str], label: str) -> None:
        self._deint_mode = mode
        if self._deint_state != "off":
            self.engine.set_deinterlace(mode)
        self.show_osd(f"Deinterlace mode: {label}")

    def _filter_playlist(self, text: str) -> None:
        q = text.strip().lower()
        for row in range(self.playlist_widget.count()):
            item = self.playlist_widget.item(row)
            item.setHidden(bool(q) and q not in item.text().lower())

    def _load_user_folder(self, folder_name: str) -> None:
        std_map = {
            "Videos": QStandardPaths.StandardLocation.MoviesLocation,
            "Music": QStandardPaths.StandardLocation.MusicLocation,
            "Pictures": QStandardPaths.StandardLocation.PicturesLocation,
        }
        loc = std_map.get(folder_name)
        resolved = QStandardPaths.writableLocation(loc) if loc is not None else ""
        folder = Path(resolved) if resolved and Path(resolved).is_dir() else (Path.home() / folder_name)
        if not folder.is_dir():
            msg = f"{folder_name} folder not found"
            self.show_osd(msg)
            self.statusBar().showMessage(msg, 3000)
            return
        exts = {
            ".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v", ".ts",
            ".mp3", ".flac", ".wav", ".aac", ".ogg", ".opus", ".m4a", ".wma",
        }
        if folder_name == "Pictures":
            exts |= {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
        files: list[str] = []
        for p in sorted(folder.rglob("*")):
            if p.is_file() and p.suffix.lower() in exts:
                files.append(str(p))
                if len(files) >= 500:
                    break
        if not files:
            msg = f"No media files in {folder.name}"
            self.show_osd(msg)
            self.statusBar().showMessage(msg, 3000)
            return
        start_idx = len(self._playlist)
        for f in files:
            self._add_to_playlist(f)
        msg = f"Added {len(files)} items from {folder.name}"
        self.show_osd(msg)
        self.statusBar().showMessage(msg, 3500)
        if self._playlist_index == -1 and not self.engine.is_playing():
            self._play_playlist_index(start_idx)

    def _toggle_advanced_controls(self, on: bool) -> None:
        self.advanced_bar.setVisible(on)
        self.controls_bar.setMaximumHeight(76 if on else 46)

    def _sync_chrome_visibility(self) -> None:
        if self.isFullScreen():
            self.menuBar().hide()
            self.controls_bar.hide()
            self.statusBar().hide()
            return
        self.menuBar().setVisible(not self._minimal_mode)
        self.controls_bar.show()
        show_sb = not self._minimal_mode and self._status_bar_act.isChecked()
        self.statusBar().setVisible(show_sb)

    def set_minimal_interface(self, enabled: bool) -> None:
        self._minimal_mode = enabled
        self._sync_chrome_visibility()

    def set_docked_playlist(self, docked: bool) -> None:
        self._docked_playlist = docked
        if docked:
            self.playlist_panel.setParent(self.splitter)
            self.splitter.insertWidget(0, self.playlist_panel)
            self.playlist_panel.setWindowFlags(Qt.WindowType.Widget)
        else:
            self.playlist_panel.setParent(None)
            self.playlist_panel.setWindowFlags(Qt.WindowType.Window)
            self.playlist_panel.setWindowTitle("Playlist — VideoKing")
            self.playlist_panel.resize(340, 460)
        self.playlist_panel.show()

    def set_playlist_view_mode(self, mode: str) -> None:
        self._playlist_view_mode = mode
        if mode in ("Icons", "PictureFlow"):
            self.playlist_widget.setViewMode(QListWidget.ViewMode.IconMode)
            self.playlist_widget.setSpacing(8)
        else:
            self.playlist_widget.setViewMode(QListWidget.ViewMode.ListMode)
            self.playlist_widget.setSpacing(2)

    def show_messages_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Messages")
        dlg.resize(520, 320)
        layout = QVBoxLayout(dlg)
        log = QPlainTextEdit()
        log.setReadOnly(True)
        log.setPlainText("\n".join(self._log_lines) if self._log_lines else "No log messages recorded.")
        layout.addWidget(log)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.exec()

    def show_preferences_dialog(self) -> None:
        from .subtitle_service import load_api_key, save_api_key

        dlg = QDialog(self)
        dlg.setWindowTitle("Simple Preferences")
        dlg.resize(440, 200)
        layout = QFormLayout(dlg)
        api_edit = QLineEdit(load_api_key())
        api_edit.setPlaceholderText("OpenSubtitles API key (optional)")
        sub_size = QSpinBox()
        sub_size.setRange(0, 96)
        sub_size.setSpecialValueText("Default")
        sub_size.setValue(self.engine._sub_font_size)
        save_btn = QPushButton("Save")
        save_btn.clicked.connect(
            lambda: (
                save_api_key(api_edit.text()),
                self.engine.set_subtitle_style(sub_size.value(), self.engine._sub_margin, self.engine._sub_color),
                self.statusBar().showMessage("Preferences saved", 2500),
                dlg.accept(),
            )
        )
        layout.addRow("OpenSubtitles API Key:", api_edit)
        layout.addRow("Subtitle Font Size:", sub_size)
        layout.addRow(save_btn)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.exec()

    def _set_rotation(self, rotate_type: Optional[str], label: str) -> None:
        self.engine.set_rotation(rotate_type)
        self.show_osd(f"Video: {label}")

    def _tick_recording_timer(self) -> None:
        if not self._is_recording:
            return
        self._rec_elapsed_sec += 1
        mins, secs = divmod(self._rec_elapsed_sec, 60)
        hrs, mins = divmod(mins, 60)
        stamp = f"{hrs:02d}:{mins:02d}:{secs:02d}" if hrs else f"{mins:02d}:{secs:02d}"
        text = f"● REC {stamp}"
        self._rec_badge.setText(text)
        self._adv_rec_btn.setText(f" {text}")

    def toggle_record(self) -> None:
        vids = Path.home() / "Videos"
        vids.mkdir(parents=True, exist_ok=True)
        recording, path = self.engine.toggle_recording(str(vids))
        if path is None:
            self.show_osd("No media to record")
            return
        self._is_recording = recording
        if recording:
            self._rec_elapsed_sec = 0
            self._rec_badge.setText("● REC 00:00")
            self._rec_badge.show()
            self._adv_rec_btn.setText(" ● REC 00:00")
            self._adv_rec_btn.setStyleSheet("padding: 0 8px; color: #ef4444; font-weight: 700;")
            self._rec_timer.start()
            msg = f"Recording -> {vids}"
        else:
            self._rec_timer.stop()
            self._rec_badge.hide()
            self._adv_rec_btn.setText(" Rec")
            self._adv_rec_btn.setStyleSheet("padding: 0 8px;")
            msg = f"Saved recording: {Path(path).name} (in {vids})"
        self.show_osd(msg)
        self.statusBar().showMessage(msg, 6000)

    def convert_media_dialog(self) -> None:
        src, _ = QFileDialog.getOpenFileName(self, "Select Media to Convert", "", VIDEO_FILTER)
        if not src:
            return
        default_out = str(Path(src).with_suffix(".converted.mp4"))
        dest, _ = QFileDialog.getSaveFileName(self, "Save Converted MP4", default_out, "MP4 Video (*.mp4)")
        if not dest:
            return
        self._converter_player = self.engine.start_convert(src, dest)
        self.show_osd("Converting in background...")
        self.statusBar().showMessage(f"Converting {Path(src).name} -> {Path(dest).name}", 5000)

    def open_subtitle_style_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Subtitle Appearance")
        layout = QFormLayout(dlg)

        size_spin = QSpinBox()
        size_spin.setRange(0, 96)
        size_spin.setSpecialValueText("Default")
        size_spin.setValue(self.engine._sub_font_size)

        margin_spin = QSpinBox()
        margin_spin.setRange(0, 200)
        margin_spin.setSuffix(" px")
        margin_spin.setValue(self.engine._sub_margin)

        color_combo = QComboBox()
        for label, val in (("White", 0xFFFFFF), ("Yellow", 0xFFFF00), ("Cyan", 0x00FFFF), ("Green", 0x00FF00)):
            color_combo.addItem(label, val)
        idx = color_combo.findData(self.engine._sub_color)
        if idx >= 0:
            color_combo.setCurrentIndex(idx)

        apply_btn = QPushButton("Apply")
        apply_btn.clicked.connect(
            lambda: (
                self.engine.set_subtitle_style(size_spin.value(), margin_spin.value(), int(color_combo.currentData())),
                self.show_osd("Subtitle style updated"),
                dlg.accept(),
            )
        )
        layout.addRow("Font Size (px):", size_spin)
        layout.addRow("Bottom Position Margin:", margin_spin)
        layout.addRow("Font Color:", color_combo)
        layout.addRow(apply_btn)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.exec()

    def _adjust_audio_delay(self, delta_ms: int) -> None:
        new_delay = self.engine.get_audio_delay_ms() + delta_ms
        self.engine.set_audio_delay_ms(new_delay)
        msg = f"Audio delay: {new_delay} ms"
        self.show_osd(msg)
        self.statusBar().showMessage(msg, 2500)

    def frame_step(self) -> None:
        self.engine.next_frame()
        self.show_osd("Next frame")

    def toggle_ab_loop(self) -> None:
        pos = self.engine.get_time_ms()
        if self._ab_start_ms is None:
            self._ab_start_ms = pos
            self._ab_end_ms = None
            self.show_osd(f"A-B Loop: A = {format_time_ms(pos)}")
        elif self._ab_end_ms is None:
            if pos > self._ab_start_ms:
                self._ab_end_ms = pos
                self.show_osd(f"A-B Loop: {format_time_ms(self._ab_start_ms)} -> {format_time_ms(pos)}")
            else:
                self._ab_start_ms = pos
        else:
            self._ab_start_ms = None
            self._ab_end_ms = None
            self.show_osd("A-B Loop: Cleared")

    def _set_repeat_mode(self, mode: str) -> None:
        self._repeat_mode = mode
        self.show_osd(f"Repeat: {mode.title()}")

    def _set_shuffle(self, enabled: bool) -> None:
        self._shuffle = enabled
        self.show_osd("Shuffle: On" if enabled else "Shuffle: Off")

    def open_effects_dialog(self, initial_tab: int = 0) -> None:
        from .effects_dialog import EffectsDialog

        dlg = EffectsDialog(self.engine, initial_tab=initial_tab, parent=self)
        dlg.show()

    def open_subtitle_file_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Load Subtitle File", "", SUBTITLE_FILTER)
        if path:
            self._load_subtitle_file(path)

    def _show_cc_menu(self) -> None:
        """Popup menu on CC button: Download, Load local file, switch track, or sync."""
        menu = QMenu(self)
        menu.addAction("Download Subtitles... (S)", self.open_subtitle_dialog)
        menu.addAction("Load Subtitle File...", self.open_subtitle_file_dialog)
        menu.addSeparator()

        tracks = self.engine.get_subtitle_tracks()
        current = self.engine.get_current_subtitle_track()
        if not tracks:
            act = menu.addAction("No subtitle tracks loaded")
            act.setEnabled(False)
        else:
            for tid, name in tracks:
                act = QAction(name, self, checkable=True, checked=(tid == current))
                act.triggered.connect(lambda _=False, t=tid: self.engine.set_subtitle_track(t))
                menu.addAction(act)

        menu.addSeparator()
        menu.addAction("Auto-Sync Subtitles (Shift+G)", self.auto_sync_subtitles)
        menu.addAction("Delay -0.5s", lambda: self._adjust_sub_delay(-500))
        menu.addAction("Delay +0.5s", lambda: self._adjust_sub_delay(500))

        pos = self.sub_dl_btn.mapToGlobal(QPoint(0, -menu.sizeHint().height()))
        menu.exec(pos)

    def open_subtitle_dialog(self) -> None:
        from .subtitle_dialog import SubtitleDialog

        if self._subtitle_dlg is not None and self._subtitle_dlg.isVisible():
            self._subtitle_dlg.raise_()
            self._subtitle_dlg.activateWindow()
            return

        video_path = self.engine.current_source
        if video_path and "://" in video_path:
            video_path = None
        parent_win: QWidget = self.pip_window if self._is_pip else self
        dlg = SubtitleDialog(video_path=video_path, parent=parent_win)
        dlg.setWindowModality(Qt.WindowModality.NonModal)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dlg.subtitle_downloaded.connect(self._load_subtitle_file)
        dlg.destroyed.connect(lambda: setattr(self, "_subtitle_dlg", None))
        self._subtitle_dlg = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def cycle_subtitle_or_download(self) -> None:
        tracks = self.engine.get_subtitle_tracks()
        if len(tracks) <= 1:
            self.open_subtitle_dialog()
            return
        chosen_name = self.engine.cycle_subtitle_track()
        self._update_cc_button()
        if chosen_name:
            self.statusBar().showMessage(f"Subtitle: {chosen_name}", 2500)

    def _load_subtitle_file(self, path: str) -> None:
        ok = self.engine.add_subtitle_file(path)
        if ok:
            self._active_srt_path = path
        self._update_cc_button()
        name = Path(path).name
        msg = f"Subtitle: {name}" if ok else f"Failed to load subtitle: {name}"
        self.show_osd(msg)
        self.statusBar().showMessage(msg, 4000)

    def auto_sync_subtitles(self) -> None:
        from .autosync_service import auto_sync_subtitles as run_autosync, find_matching_srt

        if self._autosync_worker is not None and self._autosync_worker.isRunning():
            self.show_osd("Auto-Sync already running...")
            return

        src = self.engine.current_source
        if not src or "://" in src:
            self.show_osd("Auto-Sync requires a local video file")
            return

        srt = self._active_srt_path or find_matching_srt(src)
        if not srt or not Path(srt).is_file():
            self.show_osd("Load an .srt subtitle file first")
            return

        pos_ms = self.engine.get_time_ms()
        self.show_osd("Auto-Sync: Listening to audio...")
        self.statusBar().showMessage("Auto-Syncing subtitles in background...")

        class _SyncThread(QThread):
            done = Signal(int, float)
            err = Signal(str)

            def __init__(self, v: str, s: str, p: int, eng: VLCEngine) -> None:
                super().__init__()
                self.v, self.s, self.p, self.eng = v, s, p, eng

            def run(self) -> None:
                try:
                    offset_ms, conf = run_autosync(self.v, self.s, self.p, self.eng)
                    self.done.emit(offset_ms, conf)
                except Exception as exc:
                    self.err.emit(str(exc))

        worker = _SyncThread(src, srt, pos_ms, self.engine)
        worker.done.connect(self._on_autosync_done)
        worker.err.connect(lambda e: self.show_osd(f"Auto-Sync failed: {e}"))
        self._autosync_worker = worker
        worker.start()

    def _on_autosync_done(self, offset_ms: int, confidence: float) -> None:
        if confidence < 1.2:
            self.show_osd("Auto-Sync: Not enough clear speech here (try dialogue)")
            self.statusBar().showMessage("Auto-Sync: low speech confidence", 4000)
            return
        if offset_ms == 0:
            self.show_osd("Subtitles are already in sync")
            self.statusBar().showMessage(f"Subtitles already in sync (confidence {confidence:.1f})", 4000)
            return
        self.engine.set_subtitle_delay_ms(offset_ms)
        sign = "+" if offset_ms >= 0 else ""
        msg = f"Auto-Synced: {sign}{offset_ms} ms"
        self.show_osd(msg)
        self.statusBar().showMessage(f"{msg} (confidence {confidence:.1f})", 4000)

    def _adjust_sub_delay(self, delta_ms: int, reset: bool = False) -> None:
        new_delay = 0 if reset else self.engine.get_subtitle_delay_ms() + delta_ms
        self.engine.set_subtitle_delay_ms(new_delay)
        msg = f"Subtitle delay: {new_delay} ms"
        self.show_osd(msg)
        self.statusBar().showMessage(msg, 2500)

    def _maybe_show_welcome(self) -> None:
        cfg = load_config()
        last_seen = str(cfg.get("last_seen_version", "")).strip()
        if not last_seen:
            dlg = WelcomeDialog(is_first_run=True, parent=self)
            dlg.setWindowModality(Qt.WindowModality.WindowModal)
            dlg.exec()
            self._auto_dl_act.setChecked(get_auto_download_updates())
            return
        if last_seen != __version__ and "alpha" not in __version__.lower():
            notes = ""
            mgr = get_update_manager()
            if mgr.info and mgr.info.latest_version == __version__:
                notes = mgr.info.release_notes
            dlg = WelcomeDialog(
                is_first_run=False,
                previous_version=last_seen,
                release_notes=notes,
                parent=self,
            )
            dlg.setWindowModality(Qt.WindowModality.WindowModal)
            dlg.exec()
            self._auto_dl_act.setChecked(get_auto_download_updates())

    def _background_update_check(self) -> None:
        mgr = get_update_manager()
        try:
            mgr.state_changed.disconnect(self._on_bg_update_state)
        except Exception:
            pass
        mgr.state_changed.connect(self._on_bg_update_state)
        mgr.check_for_updates(force=(mgr.state in ("up_to_date", "error")))

    def _on_bg_update_state(self) -> None:
        mgr = get_update_manager()
        if mgr.state == "available" and mgr.info and mgr.info.download_url:
            if get_auto_download_updates():
                mgr.start_download(auto_launch=False)
                self.statusBar().showMessage(
                    f"Downloading VideoKing {mgr.info.latest_version} in background...",
                    5000,
                )
            else:
                self.statusBar().showMessage(
                    f"VideoKing {mgr.info.latest_version} available — open Help → Check for Updates to install",
                    10000,
                )
        elif mgr.state == "ready" and mgr.info:
            ver = mgr.info.latest_version
            self.view_menu.setTitle("&View ●")
            self._restart_update_act.setText(f"● Restart to Update ({ver})")
            self._restart_update_act.setVisible(True)
            self.statusBar().showMessage(
                f"VideoKing {ver} ready — open View → Restart to Update",
                10000,
            )

    def check_for_updates(self) -> None:
        dlg = UpdateDialog(self)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.exec()
        self._auto_dl_act.setChecked(get_auto_download_updates())

    def _show_shortcuts_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Keyboard & Control Shortcuts — VideoKing")
        dlg.setMinimumSize(520, 460)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        layout = QVBoxLayout(dlg)
        view = QTextEdit()
        view.setReadOnly(True)
        view.setHtml(
            """
            <style>
              body { font-family: 'Segoe UI', sans-serif; color: #ececf1; font-size: 13px; }
              h3 { color: #f59e0b; margin: 12px 0 4px 0; font-size: 13px; }
              table { width: 100%; border-collapse: collapse; margin-bottom: 6px; }
              td { padding: 3px 6px; border-bottom: 1px solid #24252b; }
              td.k { width: 38%; font-family: monospace; color: #fbbf24; font-weight: 600; }
            </style>
            <h3>Playback &amp; Seeking</h3>
            <table>
              <tr><td class="k">Space</td><td>Play / Pause</td></tr>
              <tr><td class="k">Left / Right</td><td>Seek -5s / +5s</td></tr>
              <tr><td class="k">Shift + Left / Right</td><td>Seek -3s / +3s</td></tr>
              <tr><td class="k">Alt + Left / Right</td><td>Seek -10s / +10s</td></tr>
              <tr><td class="k">Ctrl + Left / Right</td><td>Seek -1 min / +1 min</td></tr>
              <tr><td class="k">Ctrl+Alt + Left / Right</td><td>Seek -5 min / +5 min</td></tr>
              <tr><td class="k">[ / ] or - / +</td><td>Decrease / Increase Speed</td></tr>
              <tr><td class="k">=</td><td>Reset Speed to 1.00x</td></tr>
              <tr><td class="k">N / P</td><td>Next / Previous in Playlist</td></tr>
              <tr><td class="k">R / Shift+L</td><td>Toggle Shuffle / Cycle Repeat</td></tr>
              <tr><td class="k">T</td><td>Show Elapsed / Remaining Time</td></tr>
            </table>
            <h3>Advanced Controls</h3>
            <table>
              <tr><td class="k">Shift+R</td><td>Record / Stop Recording (saves to ~/Videos)</td></tr>
              <tr><td class="k">Shift+S</td><td>Take Video Snapshot</td></tr>
              <tr><td class="k">Shift+A</td><td>Set / Clear A-B Loop</td></tr>
              <tr><td class="k">E</td><td>Frame-by-Frame Step</td></tr>
            </table>
            <h3>Audio &amp; Subtitles</h3>
            <table>
              <tr><td class="k">Up / Down / Scroll</td><td>Volume Up / Down (up to 125%)</td></tr>
              <tr><td class="k">M</td><td>Mute / Unmute</td></tr>
              <tr><td class="k">B</td><td>Cycle Audio Track</td></tr>
              <tr><td class="k">J / K</td><td>Audio Delay -50ms / +50ms</td></tr>
              <tr><td class="k">S</td><td>Download / Search Subtitles</td></tr>
              <tr><td class="k">V</td><td>Cycle Subtitle Track</td></tr>
              <tr><td class="k">G / H</td><td>Subtitle Delay -50ms / +50ms</td></tr>
              <tr><td class="k">Shift+G</td><td>AI Auto-Sync Subtitles</td></tr>
            </table>
            <h3>Video, PiP &amp; Window</h3>
            <table>
              <tr><td class="k">F / Double-Click</td><td>Toggle Fullscreen</td></tr>
              <tr><td class="k">Shift+P</td><td>Toggle Picture-in-Picture (PiP)</td></tr>
              <tr><td class="k">A / C / Z</td><td>Cycle Aspect Ratio / Crop / Zoom</td></tr>
              <tr><td class="k">Shift+V</td><td>Resync Frozen Video Frame</td></tr>
              <tr><td class="k">L</td><td>Toggle Playlist</td></tr>
              <tr><td class="k">Ctrl+1 .. Ctrl+9</td><td>Open Recent Media</td></tr>
              <tr><td class="k">Esc</td><td>Exit Fullscreen / PiP</td></tr>
              <tr><td class="k">F1</td><td>Show This Shortcuts Guide</td></tr>
            </table>
            """
        )
        layout.addWidget(view)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignRight)
        dlg.exec()

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            "About VideoKing",
            f"VideoKing {__version__}\n"
            "Created by Blueking (BlueKing Studios)\n\n"
            "Powered by LibVLC & PySide6.\n"
            "Includes always-on-top Picture-in-Picture with subtitles, "
            "AI subtitle auto-sync, and async subtitle downloading.",
        )

    # --- Floating PiP & Fullscreen ---

    def toggle_pip(self) -> None:
        if self._is_pip:
            self.exit_pip()
        else:
            self.enter_pip()

    def enter_pip(self) -> None:
        if self._is_pip:
            return
        if self.isFullScreen():
            self._fs_hover_timer.stop()
            self.fs_overlay.hide()
            if self._was_maximized_before_fs:
                self.showMaximized()
            else:
                self.showNormal()
            self._sync_chrome_visibility()

        self._is_pip = True
        self.video_stack.setCurrentIndex(2)
        self.video_container_layout.removeWidget(self.video_surface)
        self.pip_window.attach_surface(self.video_surface)
        self.engine.bind_hwnd(int(self.video_surface.winId()))
        self.pip_window.show_pip()

    def exit_pip(self) -> None:
        if not self._is_pip:
            return
        self._is_pip = False
        self.pip_window.hide_pip()
        self.pip_window.layout_box.removeWidget(self.video_surface)
        self.video_surface.clearMask()
        self.video_container_layout.addWidget(self.video_surface)
        self.engine.bind_hwnd(int(self.video_surface.winId()))
        if self.engine.current_source is None:
            self.video_stack.setCurrentIndex(0)
        else:
            self.video_stack.setCurrentIndex(1)
        self.show()
        self.raise_()
        self.activateWindow()
        self._sync_chrome_visibility()

    def close_pip_silently(self) -> None:
        """Pause playback and minimize the PiP window itself so it can be restored from the taskbar."""
        if not self._is_pip:
            return
        self._save_current_position()
        self.engine.pause()
        self.pip_window.minimize_pip()

    def _reposition_fs_overlay(self) -> None:
        w = min(680, max(360, self.width() - 80))
        h = 72
        x = self.x() + (self.width() - w) // 2
        y = self.y() + self.height() - h - 18
        self.fs_overlay.setGeometry(x, y, w, h)

    def _check_main_cursor(self) -> None:
        if not self.isVisible() or self._is_pip:
            return
        if QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
            self._cursor_idle_ticks = 0
            self.video_surface.setCursor(Qt.CursorShape.ArrowCursor)
            self.unsetCursor()
            return
        cursor = QCursor.pos()
        moved = cursor != self._cursor_last_pos
        self._cursor_last_pos = cursor

        video_rect = QRect(
            self.video_surface.mapToGlobal(QPoint(0, 0)),
            self.video_surface.size(),
        )
        inside_video = self.video_surface.isVisible() and video_rect.contains(cursor)
        over_fs = self.fs_overlay.isVisible() and self.fs_overlay.geometry().contains(cursor)
        over_resume = self.resume_banner.isVisible() and QRect(
            self.resume_banner.mapToGlobal(QPoint(0, 0)),
            self.resume_banner.size(),
        ).contains(cursor)

        if moved or not inside_video or over_fs or over_resume:
            self._cursor_idle_ticks = 0
            self.video_surface.setCursor(Qt.CursorShape.ArrowCursor)
            self.unsetCursor()
        else:
            self._cursor_idle_ticks += 1
            if self._cursor_idle_ticks >= 7:
                self.video_surface.setCursor(Qt.CursorShape.BlankCursor)
                if self.isFullScreen():
                    self.setCursor(Qt.CursorShape.BlankCursor)

    def _check_fullscreen_hover(self) -> None:
        if not self.isFullScreen():
            self._fs_hover_timer.stop()
            self.fs_overlay.hide()
            return
        cursor = QCursor.pos()
        moved = cursor != self._fs_last_cursor
        self._fs_last_cursor = cursor
        over_bar = self.fs_overlay.isVisible() and self.fs_overlay.geometry().contains(cursor)
        if moved or over_bar or self.fs_overlay.is_seeking:
            self._fs_idle_ticks = 0
            if not self.fs_overlay.isVisible():
                self._reposition_fs_overlay()
                self.fs_overlay.show()
                self.fs_overlay.raise_()
        else:
            self._fs_idle_ticks += 1
            if self._fs_idle_ticks >= 8 and self.fs_overlay.isVisible():
                self.fs_overlay.hide()

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self._fs_hover_timer.stop()
            self.fs_overlay.hide()
            if self._was_maximized_before_fs:
                self.showMaximized()
            else:
                self.showNormal()
            self._sync_chrome_visibility()
        else:
            self._was_maximized_before_fs = self.isMaximized()
            self.menuBar().hide()
            self.controls_bar.hide()
            self.statusBar().hide()
            self.showFullScreen()
            self._fs_last_cursor = QCursor.pos()
            self._fs_idle_ticks = 0
            self._reposition_fs_overlay()
            self.fs_overlay.show()
            self.fs_overlay.raise_()
            self._fs_hover_timer.start()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self._status_bar_act.isChecked() or self._minimal_mode or self.isFullScreen():
            if self.statusBar().isVisible():
                self.statusBar().hide()

    def _exit_fullscreen_or_pip(self) -> None:
        if self._is_pip:
            self.exit_pip()
        elif self.isFullScreen():
            self.toggle_fullscreen()

    # --- Drag & Drop ---

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        if not urls:
            return
        first_media_idx: Optional[int] = None
        for url in urls:
            local = url.toLocalFile()
            if not local:
                continue
            if local.lower().endswith(SUBTITLE_EXTENSIONS):
                self._load_subtitle_file(local)
            else:
                self._add_to_playlist(local)
                if first_media_idx is None:
                    first_media_idx = len(self._playlist) - 1
        if first_media_idx is not None:
            self._play_playlist_index(first_media_idx)

    def closeEvent(self, event) -> None:
        self._save_current_position()
        self._save_settings()
        self._stop_web_embed()
        self._ui_timer.stop()
        self._fs_hover_timer.stop()
        self._cursor_timer.stop()
        self._rec_timer.stop()
        if hasattr(self, "_bg_update_timer"):
            self._bg_update_timer.stop()
        if self._subtitle_dlg is not None:
            self._subtitle_dlg.close()
        if self._autosync_worker is not None and self._autosync_worker.isRunning():
            self._autosync_worker.quit()
            self._autosync_worker.wait(1500)
        self.fs_overlay.hide()
        self.seek_slider._tooltip.hide()
        self.osd.hide()
        self.pip_window.hide_pip()
        self.engine.release()
        super().closeEvent(event)

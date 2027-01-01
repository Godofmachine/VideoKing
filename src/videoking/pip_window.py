"""Floating Picture-in-Picture (PiP) window with always-on-top translucent hover controls."""

from __future__ import annotations

import ctypes
import sys
from typing import Optional

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QMouseEvent, QPainterPath, QRegion
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .icons import (
    icon_close,
    icon_fullscreen,
    icon_next,
    icon_pause,
    icon_pip,
    icon_play,
    icon_prev,
    icon_stop,
    icon_volume,
)


def format_time_ms(ms: int) -> str:
    """Format milliseconds as MM:SS or H:MM:SS."""
    total_seconds = max(0, ms // 1000)
    hours, rem = divmod(total_seconds, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


class VideoSurface(QFrame):
    """Dedicated black QFrame whose native HWND hosts LibVLC video + subtitles."""

    double_clicked = Signal()
    wheel_scrolled = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setStyleSheet("background-color: #000000;")
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def mouseDoubleClickEvent(self, event) -> None:
        self.double_clicked.emit()
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event) -> None:
        event.ignore()  # Propagate to parent (e.g. PiPWindow drag/resize)

    def mouseMoveEvent(self, event) -> None:
        event.ignore()

    def mouseReleaseEvent(self, event) -> None:
        event.ignore()

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            delta = event.pixelDelta().y()
        if delta != 0:
            if getattr(event, "inverted", lambda: False)():
                delta = -delta
            self.wheel_scrolled.emit(int(delta))
            event.accept()
            return
        super().wheelEvent(event)


class VideoOSD(QWidget):
    """
    Translucent VLC-style On-Screen Display (OSD) toast that floats over the
    native LibVLC HWND (works in both Main Window and PiP Window).
    """

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.label = QLabel("")
        self.label.setStyleSheet(
            """
            QLabel {
                background-color: rgba(16, 16, 22, 210);
                color: #ffffff;
                border: 1px solid rgba(255, 255, 255, 36);
                border-radius: 8px;
                padding: 6px 14px;
                font-size: 14px;
                font-weight: 600;
            }
            """
        )
        layout.addWidget(self.label)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    def show_message(self, text: str, anchor: QWidget, duration_ms: int = 1600) -> None:
        if not anchor.isVisible():
            return
        self.label.setText(text)
        self.adjustSize()
        top_right = anchor.mapToGlobal(QPoint(anchor.width(), 0))
        x = top_right.x() - self.width() - 14
        y = top_right.y() + 8
        self.move(x, y)
        self.show()
        self.raise_()
        self._hide_timer.start(duration_ms)


class PiPOverlay(QWidget):
    """
    Separate translucent tool window that floats ABOVE the LibVLC HWND.
    On Windows, a native child HWND (LibVLC) draws over sibling Qt widgets,
    so using a top-level translucent tool window guarantees controls stay visible.
    """

    play_pause_clicked = Signal()
    seek_requested = Signal(int)
    skip_requested = Signal(int)
    mute_clicked = Signal()
    volume_changed = Signal(int)
    subtitle_cycle_clicked = Signal()
    expand_clicked = Signal()
    close_clicked = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(
            parent,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._is_seeking = False

        self._icon_play = icon_play("#ffffff", 16)
        self._icon_pause = icon_pause("#ffffff", 16)
        self._icon_vol = icon_volume(muted=False, color="#f4f4f6", size=16)
        self._icon_muted = icon_volume(muted=True, color="#ef4444", size=16)
        self._icon_full = icon_fullscreen("#f4f4f6", 16)
        self._icon_close = icon_close("#f4f4f6", 15)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 4, 8, 8)

        panel = QFrame()
        panel.setObjectName("pipPanel")
        panel.setStyleSheet(
            """
            QFrame#pipPanel {
                background-color: rgba(18, 18, 24, 224);
                border: 1px solid rgba(255, 255, 255, 38);
                border-radius: 10px;
            }
            QPushButton {
                background-color: transparent;
                color: #f4f4f6;
                border: none;
                border-radius: 5px;
                padding: 4px 6px;
                font-size: 12px;
                font-weight: 600;
                outline: none;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 36);
            }
            QPushButton:focus {
                outline: none;
            }
            QPushButton#pipCcBtn[subActive="true"] {
                background-color: rgba(232, 106, 23, 60);
                border: 1px solid #ff7a1a;
                color: #ffb27a;
            }
            QLabel {
                background: transparent;
                border: none;
                color: #d0d0da;
                font-size: 11px;
            }
            QSlider {
                background: transparent;
                border: none;
            }
            QSlider::groove:horizontal {
                height: 4px;
                background: rgba(255, 255, 255, 50);
                border-radius: 2px;
            }
            QSlider::sub-page:horizontal {
                background: #ff7a1a;
                border-radius: 2px;
            }
            QSlider::handle:horizontal {
                background: #ffffff;
                width: 10px;
                height: 10px;
                margin: -3px 0;
                border-radius: 5px;
            }
            """
        )
        outer.addWidget(panel)

        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(10, 6, 10, 6)
        panel_layout.setSpacing(4)

        # Row 1: Seek bar + time
        seek_row = QHBoxLayout()
        seek_row.setSpacing(8)
        self.seek_slider = QSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.seek_slider.setRange(0, 0)
        self.seek_slider.sliderPressed.connect(self._on_seek_start)
        self.seek_slider.sliderReleased.connect(self._on_seek_end)
        self.time_label = QLabel("00:00 / 00:00")
        seek_row.addWidget(self.seek_slider, 1)
        seek_row.addWidget(self.time_label)
        panel_layout.addLayout(seek_row)

        # Row 2: Playback, Subtitle & Window controls
        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)

        self.back_btn = QPushButton("< 10s")
        self.play_btn = QPushButton("")
        self.play_btn.setIcon(self._icon_pause)
        self.play_btn.setIconSize(QSize(16, 16))
        self.play_btn.setToolTip("Play / Pause (Space)")
        self.fwd_btn = QPushButton("10s >")
        self.mute_btn = QPushButton("")
        self.mute_btn.setIcon(self._icon_vol)
        self.mute_btn.setIconSize(QSize(16, 16))
        self.mute_btn.setToolTip("Mute / Unmute (M)")
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.volume_slider.setRange(0, 125)
        self.volume_slider.setValue(80)
        self.volume_slider.setFixedWidth(64)
        self.volume_slider.setToolTip("Volume")
        self.volume_slider.valueChanged.connect(self.volume_changed.emit)
        self.cc_btn = QPushButton("CC")
        self.cc_btn.setObjectName("pipCcBtn")
        self.cc_btn.setProperty("subActive", False)
        self.cc_btn.setToolTip("Cycle subtitle track (V)")
        self.expand_btn = QPushButton("")
        self.expand_btn.setIcon(self._icon_full)
        self.expand_btn.setIconSize(QSize(16, 16))
        self.expand_btn.setToolTip("Return to full player (Shift+P)")
        self.close_btn = QPushButton("")
        self.close_btn.setIcon(self._icon_close)
        self.close_btn.setIconSize(QSize(15, 15))
        self.close_btn.setToolTip("Close Picture-in-Picture")

        for btn in (
            self.back_btn,
            self.play_btn,
            self.fwd_btn,
            self.mute_btn,
            self.cc_btn,
            self.expand_btn,
            self.close_btn,
        ):
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setFixedHeight(26)

        self.back_btn.clicked.connect(lambda: self._emit_and_refocus(lambda: self.skip_requested.emit(-10_000)))
        self.play_btn.clicked.connect(lambda: self._emit_and_refocus(self.play_pause_clicked.emit))
        self.fwd_btn.clicked.connect(lambda: self._emit_and_refocus(lambda: self.skip_requested.emit(10_000)))
        self.mute_btn.clicked.connect(lambda: self._emit_and_refocus(self.mute_clicked.emit))
        self.cc_btn.clicked.connect(lambda: self._emit_and_refocus(self.subtitle_cycle_clicked.emit))
        self.expand_btn.clicked.connect(self.expand_clicked.emit)
        self.close_btn.clicked.connect(self.close_clicked.emit)

        for btn in (self.back_btn, self.play_btn, self.fwd_btn, self.mute_btn):
            btn_row.addWidget(btn)
        btn_row.addWidget(self.volume_slider)
        btn_row.addWidget(self.cc_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.expand_btn)
        btn_row.addWidget(self.close_btn)
        panel_layout.addLayout(btn_row)

    def _emit_and_refocus(self, action) -> None:
        action()
        parent = self.parentWidget()
        if parent is not None and parent.isVisible():
            parent.activateWindow()
            parent.setFocus()

    @property
    def is_seeking(self) -> bool:
        return self._is_seeking

    def _on_seek_start(self) -> None:
        self._is_seeking = True

    def _on_seek_end(self) -> None:
        self._is_seeking = False
        self.seek_requested.emit(self.seek_slider.value())
        parent = self.parentWidget()
        if parent is not None and parent.isVisible():
            parent.activateWindow()
            parent.setFocus()

    def sync_state(
        self,
        pos_ms: int,
        length_ms: int,
        is_playing: bool,
        is_muted: bool,
        volume: int = 80,
        sub_active: bool = False,
        sub_label: str = "CC",
    ) -> None:
        self.play_btn.setIcon(self._icon_pause if is_playing else self._icon_play)
        self.mute_btn.setIcon(self._icon_muted if is_muted else self._icon_vol)
        if not self.volume_slider.isSliderDown() and self.volume_slider.value() != volume:
            self.volume_slider.blockSignals(True)
            self.volume_slider.setValue(max(0, min(125, volume)))
            self.volume_slider.blockSignals(False)
        self.time_label.setText(f"{format_time_ms(pos_ms)} / {format_time_ms(length_ms)}")
        if self.cc_btn.text() != sub_label or self.cc_btn.property("subActive") != sub_active:
            self.cc_btn.setText(sub_label)
            self.cc_btn.setProperty("subActive", sub_active)
            self.cc_btn.style().unpolish(self.cc_btn)
            self.cc_btn.style().polish(self.cc_btn)
        if not self._is_seeking:
            self.seek_slider.setRange(0, max(0, length_ms))
            self.seek_slider.setValue(max(0, pos_ms))


class FullscreenOverlay(QWidget):
    """
    Translucent VLC-style floating control bar shown at bottom-center on hover
    while MainWindow is in fullscreen mode (floats above native LibVLC HWND).
    """

    play_pause_clicked = Signal()
    prev_clicked = Signal()
    stop_clicked = Signal()
    next_clicked = Signal()
    exit_fullscreen_clicked = Signal()
    subtitle_clicked = Signal()
    pip_clicked = Signal()
    mute_clicked = Signal()
    seek_requested = Signal(int)
    volume_changed = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(
            parent,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._is_seeking = False

        self._icon_play = icon_play("#ffffff", 15)
        self._icon_pause = icon_pause("#ffffff", 15)
        self._icon_vol = icon_volume(muted=False, color="#f4f4f6", size=15)
        self._icon_muted = icon_volume(muted=True, color="#ef4444", size=15)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 4, 6, 4)

        panel = QFrame()
        panel.setObjectName("fsPanel")
        panel.setStyleSheet(
            """
            QFrame#fsPanel {
                background-color: rgba(20, 20, 26, 224);
                border: 1px solid rgba(255, 255, 255, 42);
                border-radius: 10px;
            }
            QPushButton {
                background-color: transparent;
                color: #f4f4f6;
                border: none;
                border-radius: 5px;
                padding: 3px 6px;
                font-size: 11px;
                font-weight: 600;
                outline: none;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 36);
            }
            QPushButton:focus {
                outline: none;
            }
            QPushButton#fsPlayBtn {
                background-color: rgba(232, 106, 23, 220);
                border-radius: 5px;
            }
            QPushButton#fsPlayBtn:hover {
                background-color: #f47a28;
            }
            QPushButton#fsCcBtn[subActive="true"] {
                background-color: rgba(232, 106, 23, 60);
                border: 1px solid #ff7a1a;
                color: #ffb27a;
            }
            QLabel {
                color: #d0d0da;
                font-size: 10px;
            }
            QSlider::groove:horizontal {
                height: 4px;
                background: rgba(255, 255, 255, 50);
                border-radius: 2px;
            }
            QSlider::sub-page:horizontal {
                background: #ff7a1a;
                border-radius: 2px;
            }
            QSlider::handle:horizontal {
                background: #ffffff;
                width: 10px;
                height: 10px;
                margin: -3px 0;
                border-radius: 5px;
            }
            """
        )
        outer.addWidget(panel)

        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(12, 6, 12, 6)
        panel_layout.setSpacing(4)

        # Row 1: Current time + Seek bar + Remaining time
        seek_row = QHBoxLayout()
        seek_row.setSpacing(8)
        self.time_current = QLabel("00:00")
        self.seek_slider = QSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.seek_slider.setRange(0, 0)
        self.seek_slider.sliderPressed.connect(self._on_seek_start)
        self.seek_slider.sliderReleased.connect(self._on_seek_end)
        self.time_total = QLabel("--:--")
        seek_row.addWidget(self.time_current)
        seek_row.addWidget(self.seek_slider, 1)
        seek_row.addWidget(self.time_total)
        panel_layout.addLayout(seek_row)

        # Row 2: Transport + Fullscreen Exit + CC + PiP + Volume
        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)

        self.play_btn = QPushButton("")
        self.play_btn.setObjectName("fsPlayBtn")
        self.play_btn.setIcon(self._icon_pause)
        self.play_btn.setIconSize(QSize(15, 15))
        self.play_btn.setFixedSize(28, 24)
        self.play_btn.setToolTip("Play / Pause (Space)")

        self.prev_btn = QPushButton("")
        self.prev_btn.setIcon(icon_prev("#f4f4f6", 14))
        self.stop_btn = QPushButton("")
        self.stop_btn.setIcon(icon_stop("#f4f4f6", 14))
        self.next_btn = QPushButton("")
        self.next_btn.setIcon(icon_next("#f4f4f6", 14))
        self.exit_fs_btn = QPushButton("")
        self.exit_fs_btn.setIcon(icon_fullscreen("#f4f4f6", 14))
        self.exit_fs_btn.setToolTip("Exit Fullscreen (F / Esc)")

        self.cc_btn = QPushButton("CC")
        self.cc_btn.setObjectName("fsCcBtn")
        self.cc_btn.setProperty("subActive", False)
        self.cc_btn.setToolTip("Subtitles (V)")

        self.pip_btn = QPushButton(" PiP")
        self.pip_btn.setIcon(icon_pip("#ff9a4d", 13))
        self.pip_btn.setIconSize(QSize(13, 13))
        self.pip_btn.setToolTip("Picture-in-Picture (P)")

        self.mute_btn = QPushButton("")
        self.mute_btn.setIcon(self._icon_vol)
        self.mute_btn.setIconSize(QSize(15, 15))
        self.mute_btn.setToolTip("Mute / Unmute (M)")

        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.vol_slider.setRange(0, 125)
        self.vol_slider.setFixedWidth(84)
        self.vol_slider.valueChanged.connect(self.volume_changed.emit)
        self.vol_label = QLabel("80%")

        for btn in (self.prev_btn, self.stop_btn, self.next_btn, self.exit_fs_btn, self.mute_btn):
            btn.setIconSize(QSize(14, 14))
            btn.setFixedSize(26, 24)
        self.cc_btn.setFixedHeight(24)
        self.pip_btn.setFixedHeight(24)

        for btn in (
            self.play_btn,
            self.prev_btn,
            self.stop_btn,
            self.next_btn,
            self.exit_fs_btn,
            self.cc_btn,
            self.pip_btn,
            self.mute_btn,
        ):
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.play_btn.clicked.connect(lambda: self._refocus(self.play_pause_clicked.emit))
        self.prev_btn.clicked.connect(lambda: self._refocus(self.prev_clicked.emit))
        self.stop_btn.clicked.connect(lambda: self._refocus(self.stop_clicked.emit))
        self.next_btn.clicked.connect(lambda: self._refocus(self.next_clicked.emit))
        self.exit_fs_btn.clicked.connect(self.exit_fullscreen_clicked.emit)
        self.cc_btn.clicked.connect(lambda: self._refocus(self.subtitle_clicked.emit))
        self.pip_btn.clicked.connect(self.pip_clicked.emit)
        self.mute_btn.clicked.connect(lambda: self._refocus(self.mute_clicked.emit))

        for w in (
            self.play_btn,
            self.prev_btn,
            self.stop_btn,
            self.next_btn,
            self.exit_fs_btn,
            self.cc_btn,
            self.pip_btn,
        ):
            btn_row.addWidget(w)
        btn_row.addStretch(1)
        btn_row.addWidget(self.mute_btn)
        btn_row.addWidget(self.vol_slider)
        btn_row.addWidget(self.vol_label)
        panel_layout.addLayout(btn_row)

    @property
    def is_seeking(self) -> bool:
        return self._is_seeking

    def _refocus(self, action) -> None:
        action()
        parent = self.parentWidget()
        if parent is not None and parent.isVisible():
            parent.activateWindow()
            parent.setFocus()

    def _on_seek_start(self) -> None:
        self._is_seeking = True

    def _on_seek_end(self) -> None:
        self._is_seeking = False
        self.seek_requested.emit(self.seek_slider.value())
        parent = self.parentWidget()
        if parent is not None and parent.isVisible():
            parent.activateWindow()
            parent.setFocus()

    def sync_state(
        self,
        pos_ms: int,
        length_ms: int,
        is_playing: bool,
        is_muted: bool,
        volume: int,
        sub_active: bool = False,
        sub_label: str = "CC",
    ) -> None:
        self.play_btn.setIcon(self._icon_pause if is_playing else self._icon_play)
        self.mute_btn.setIcon(self._icon_muted if is_muted else self._icon_vol)
        self.time_current.setText(format_time_ms(pos_ms))
        if length_ms > 0:
            self.time_total.setText(f"-{format_time_ms(max(0, length_ms - pos_ms))}")
        else:
            self.time_total.setText("--:--")
        if self.cc_btn.text() != sub_label or self.cc_btn.property("subActive") != sub_active:
            self.cc_btn.setText(sub_label)
            self.cc_btn.setProperty("subActive", sub_active)
            self.cc_btn.style().unpolish(self.cc_btn)
            self.cc_btn.style().polish(self.cc_btn)
        if not self._is_seeking:
            self.seek_slider.setRange(0, max(0, length_ms))
            self.seek_slider.setValue(max(0, pos_ms))
        if not self.vol_slider.isSliderDown():
            self.vol_slider.blockSignals(True)
            self.vol_slider.setValue(max(0, min(125, volume)))
            self.vol_slider.blockSignals(False)
        self.vol_label.setText("Mute" if is_muted else f"{volume}%")


class PiPWindow(QWidget):
    """Frameless, always-on-top floating PiP window with drag, resize, and hover controls."""

    exited = Signal()
    closed_silently = Signal()
    EDGE_MARGIN = 12

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setObjectName("pipWindow")
        self.setWindowTitle("VideoKing — PiP")
        self.setMinimumSize(300, 170)
        self.resize(480, 270)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet("QWidget#pipWindow { background-color: #0b0b0e; border: none; }")

        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(0, 0, 0, 0)
        self._dwm_rounded = False
        self._surface: Optional[VideoSurface] = None

        self.overlay = PiPOverlay(self)
        self.overlay.expand_clicked.connect(self.exited.emit)
        self.overlay.close_clicked.connect(self.closed_silently.emit)

        self._drag_pos: Optional[QPoint] = None
        self._pressed_global_pos: Optional[QPoint] = None
        self._was_dragged = False
        self._resize_dir: Optional[str] = None
        self._start_geo: Optional[QRect] = None
        self._last_hover_tick = 0
        self._idle_cursor_ticks = 0
        self._last_cursor_pos = QCursor.pos()
        self._dismissed_by_tap = False

        # Poll cursor position to reliably show/hide hover overlay over LibVLC HWND
        self._hover_timer = QTimer(self)
        self._hover_timer.setInterval(120)
        self._hover_timer.timeout.connect(self._check_hover)

    def attach_surface(self, surface: VideoSurface) -> None:
        self._surface = surface
        self.layout_box.addWidget(surface)
        surface.show()

    def _apply_rounded_corners(self) -> None:
        if sys.platform == "win32":
            try:
                dwmapi = ctypes.windll.dwmapi
                hwnd = int(self.winId())
                pref = ctypes.c_int(2)  # DWMWCP_ROUND
                hr = dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
                border = ctypes.c_uint32(0x002B2524)  # subtle #24252b hairline
                dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border), ctypes.sizeof(border))
                if self._surface is not None:
                    shwnd = int(self._surface.winId())
                    dwmapi.DwmSetWindowAttribute(shwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
                if hr == 0:
                    self._dwm_rounded = True
                    return
            except Exception:
                pass
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 10.0, 10.0)
        region = QRegion(path.toFillPolygon().toPolygon())
        self.setMask(region)
        if self._surface is not None:
            self._surface.setMask(region)

    def show_pip(self) -> None:
        self.show()
        self._apply_rounded_corners()
        self.raise_()
        self.activateWindow()
        self.setFocus()
        self._reposition_overlay()
        self.overlay.hide()
        self._last_hover_tick = 0
        self._dismissed_by_tap = False
        self._last_cursor_pos = QCursor.pos()
        self._hover_timer.start()

    def minimize_pip(self) -> None:
        self._hover_timer.stop()
        self.overlay.hide()
        self._update_cursor(QPoint(-1, -1), blank=False)
        self.showMinimized()

    def hide_pip(self) -> None:
        self._hover_timer.stop()
        self.overlay.hide()
        self._update_cursor(QPoint(-1, -1), blank=False)
        self.hide()

    def _reposition_overlay(self) -> None:
        overlay_h = 84
        w = max(280, self.width())
        self.overlay.setGeometry(
            self.x(),
            self.y() + self.height() - overlay_h,
            w,
            overlay_h,
        )

    def _check_hover(self) -> None:
        if not self.isVisible():
            return
        cursor = QCursor.pos()
        moved = cursor != self._last_cursor_pos
        self._last_cursor_pos = cursor
        inside_pip = self.geometry().contains(cursor) or self.overlay.geometry().contains(cursor)
        on_controls = self.overlay.isVisible() and self.overlay.geometry().contains(cursor)
        if moved or self.overlay.is_seeking:
            self._last_hover_tick = 0
            self._idle_cursor_ticks = 0
            if moved:
                self._dismissed_by_tap = False
            if inside_pip:
                self._update_cursor(self.mapFromGlobal(cursor), blank=False)
            if inside_pip and not self.overlay.isVisible() and not self._dismissed_by_tap and moved:
                self._reposition_overlay()
                self.overlay.show()
                self.overlay.raise_()
        else:
            if not inside_pip:
                self._idle_cursor_ticks = 0
                self._dismissed_by_tap = False
                if self.overlay.isVisible() and sys.platform == "win32":
                    user32 = ctypes.windll.user32
                    if (user32.GetAsyncKeyState(0x01) & 0x8000) or (user32.GetAsyncKeyState(0x02) & 0x8000):
                        self.overlay.hide()
                        self._last_hover_tick = 0
                        return
            else:
                self._idle_cursor_ticks += 1
                if on_controls:
                    self._idle_cursor_ticks = 0
                self._update_cursor(
                    self.mapFromGlobal(cursor),
                    blank=(self._idle_cursor_ticks >= 8 and not on_controls),
                )
            if self.overlay.isVisible():
                self._last_hover_tick += 1
                # 5s (42 ticks) when cursor is on the control panel, 1s (8 ticks) otherwise
                limit = 42 if on_controls else 8
                if self._last_hover_tick >= limit:
                    self.overlay.hide()

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.WindowDeactivate:
            if self.overlay.isVisible() and not self.overlay.geometry().contains(QCursor.pos()):
                self.overlay.hide()
        elif event.type() == QEvent.Type.WindowActivate:
            if self.overlay.isVisible():
                self.overlay.raise_()
        elif event.type() == QEvent.Type.WindowStateChange:
            if not self.isMinimized() and self.isVisible():
                self._apply_rounded_corners()
                self._reposition_overlay()
                if not self._hover_timer.isActive():
                    self._hover_timer.start()
        super().changeEvent(event)

    def moveEvent(self, event) -> None:
        self._reposition_overlay()
        super().moveEvent(event)

    def resizeEvent(self, event) -> None:
        self._reposition_overlay()
        if not self._dwm_rounded and self.isVisible():
            self._apply_rounded_corners()
        super().resizeEvent(event)

    def closeEvent(self, event) -> None:
        event.ignore()
        self.closed_silently.emit()

    # --- Drag & Corner/Edge Resize ---

    def _hit_test(self, pos: QPoint) -> Optional[str]:
        m = self.EDGE_MARGIN
        left = pos.x() <= m
        right = pos.x() >= self.width() - m
        top = pos.y() <= m
        bottom = pos.y() >= self.height() - m
        if bottom and right:
            return "br"
        if bottom and left:
            return "bl"
        if top and right:
            return "tr"
        if top and left:
            return "tl"
        if right:
            return "r"
        if left:
            return "l"
        if bottom:
            return "b"
        if top:
            return "t"
        return None

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.activateWindow()
        self.setFocus()
        if event.button() == Qt.MouseButton.LeftButton:
            local = event.position().toPoint()
            self._resize_dir = self._hit_test(local)
            self._drag_pos = event.globalPosition().toPoint()
            self._pressed_global_pos = self._drag_pos
            self._was_dragged = False
            self._start_geo = self.geometry()
        super().mousePressEvent(event)

    def _update_cursor(self, pos: QPoint, blank: bool = False) -> None:
        hit = self._hit_test(pos) if (pos.x() >= 0 and pos.y() >= 0) else None
        if blank and hit is None:
            shape = Qt.CursorShape.BlankCursor
        elif hit in ("tl", "br"):
            shape = Qt.CursorShape.SizeFDiagCursor
        elif hit in ("tr", "bl"):
            shape = Qt.CursorShape.SizeBDiagCursor
        elif hit in ("l", "r"):
            shape = Qt.CursorShape.SizeHorCursor
        elif hit in ("t", "b"):
            shape = Qt.CursorShape.SizeVerCursor
        else:
            shape = Qt.CursorShape.ArrowCursor
        self.setCursor(shape)
        if self._surface is not None:
            self._surface.setCursor(shape)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_pos is not None and self._start_geo is not None:
            delta = event.globalPosition().toPoint() - self._drag_pos
            if self._pressed_global_pos is not None:
                moved_dist = (event.globalPosition().toPoint() - self._pressed_global_pos).manhattanLength()
                if moved_dist > 4:
                    self._was_dragged = True
            if self._resize_dir:
                geo = QRect(self._start_geo)
                if "r" in self._resize_dir:
                    geo.setRight(max(geo.left() + self.minimumWidth(), geo.right() + delta.x()))
                if "b" in self._resize_dir:
                    geo.setBottom(max(geo.top() + self.minimumHeight(), geo.bottom() + delta.y()))
                if "l" in self._resize_dir:
                    geo.setLeft(min(geo.right() - self.minimumWidth(), geo.left() + delta.x()))
                if "t" in self._resize_dir:
                    geo.setTop(min(geo.bottom() - self.minimumHeight(), geo.top() + delta.y()))
                self.setGeometry(geo)
            else:
                self.move(self._start_geo.topLeft() + delta)
        else:
            self._update_cursor(event.position().toPoint())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self._was_dragged:
            if self.overlay.isVisible():
                self.overlay.hide()
                self._dismissed_by_tap = True
            else:
                self._dismissed_by_tap = False
                self._last_hover_tick = 0
                self._reposition_overlay()
                self.overlay.show()
                self.overlay.raise_()
        self._drag_pos = None
        self._pressed_global_pos = None
        self._was_dragged = False
        self._resize_dir = None
        self._start_geo = None
        super().mouseReleaseEvent(event)

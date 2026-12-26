"""Application entry point with sleek modern VLC-inspired Qt styling."""

from __future__ import annotations

import ctypes
import os
import sys
from PySide6.QtWidgets import QApplication

from .icons import icon_video_king
from .main_window import MainWindow

VLC_STYLESHEET = """
QMainWindow, QDialog, QWidget {
    background-color: #16161a;
    color: #ececf1;
    font-family: "Segoe UI", sans-serif;
    font-size: 12px;
}
QMenuBar {
    background-color: #1b1b20;
    color: #d8d8e0;
    border-bottom: 1px solid #24242b;
    padding-left: 8px;
}
QMenuBar::item {
    padding: 2px 8px;
}
QMenuBar::item:selected, QMenu::item:selected {
    background-color: #e86a17;
    color: #ffffff;
}
QMenu {
    background-color: #1f1f26;
    border: 1px solid #2f2f3a;
    padding: 4px 0;
}
QMenu::item {
    padding: 5px 22px;
}
QWidget#vlcControlsBar {
    background-color: #18181d;
    border-top: 1px solid #25252e;
}
QWidget#resumeBanner {
    background-color: #1d1d25;
    border-left: 3px solid #f59e0b;
    border-bottom: 1px solid #2b2b36;
}
QLabel#resumeLabel {
    background-color: transparent;
    border: none;
    color: #e6e6ee;
    font-size: 12px;
}
QPushButton#resumeContinueBtn {
    background-color: #f59e0b;
    color: #141418;
    border: none;
    border-radius: 5px;
    padding: 0 14px;
    font-weight: 700;
    font-size: 12px;
}
QPushButton#resumeContinueBtn:hover {
    background-color: #fbbf24;
}
QPushButton#resumeCloseBtn {
    background-color: transparent;
    border: none;
    border-radius: 5px;
    color: #9a9aa8;
    font-size: 13px;
    padding: 0px;
}
QPushButton#resumeCloseBtn:hover {
    background-color: rgba(255, 255, 255, 20);
    color: #ffffff;
}
QPushButton {
    background-color: #26262f;
    color: #ececf1;
    border: 1px solid #353542;
    border-radius: 6px;
    padding: 4px 10px;
}
QPushButton:hover {
    background-color: #32323e;
    border-color: #e86a17;
}
QPushButton#iconBtn, QPushButton#ccBtn {
    background-color: transparent;
    border: none;
    border-radius: 6px;
    padding: 0px;
    color: #dcdce4;
    font-weight: 700;
    font-size: 11px;
}
QPushButton#iconBtn:hover, QPushButton#ccBtn:hover {
    background-color: rgba(255, 255, 255, 24);
}
QPushButton#iconBtn:pressed, QPushButton#ccBtn:pressed {
    background-color: rgba(255, 255, 255, 40);
}
QPushButton#ccBtn[subActive="true"] {
    background-color: rgba(232, 106, 23, 45);
    border: 1px solid #e86a17;
    color: #ffb27a;
}
QPushButton#playBtn {
    background-color: rgba(232, 106, 23, 215);
    border: none;
    border-radius: 5px;
    padding: 0px;
}
QPushButton#playBtn:hover {
    background-color: #f47a28;
}
QPushButton#playBtn:pressed {
    background-color: #cc5a10;
}
QPushButton#primaryBtn {
    background-color: #f59e0b;
    color: #141418;
    border: none;
    border-radius: 6px;
    padding: 7px 22px;
    font-weight: 700;
    font-size: 13px;
}
QPushButton#primaryBtn:hover {
    background-color: #fbbf24;
}
QPushButton#primaryBtn:pressed {
    background-color: #d97706;
}
QTabWidget::pane {
    border: 1px solid #2c2c36;
    border-radius: 6px;
    background-color: #18181e;
    padding: 6px;
}
QTabBar::tab {
    background-color: #1e1e26;
    color: #a8a8b8;
    border: 1px solid #2c2c36;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 6px 14px;
    margin-right: 3px;
}
QTabBar::tab:selected {
    background-color: #282834;
    color: #ffffff;
    border-color: #3e3e4e;
}
QGroupBox {
    border: 1px solid #2d2d38;
    border-radius: 6px;
    margin-top: 10px;
    padding: 12px 10px 10px 10px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
    color: #dcdce4;
}
QPushButton#pipBtn {
    background-color: rgba(232, 106, 23, 20);
    color: #ff9a4d;
    border: 1px solid rgba(232, 106, 23, 42);
    border-radius: 4px;
    padding: 0 6px;
    font-weight: 600;
    font-size: 10px;
}
QPushButton#pipBtn:hover {
    background-color: rgba(232, 106, 23, 55);
    color: #ffffff;
}
QLabel#timeLabel, QPushButton#timeToggleBtn {
    background-color: transparent;
    border: none;
    color: #b4b4c2;
    font-size: 10px;
    padding: 0 2px;
}
QPushButton#timeToggleBtn:hover {
    color: #ffffff;
}
QLineEdit, QComboBox, QListWidget, QTableWidget {
    background-color: #1f1f26;
    border: 1px solid #2f2f3a;
    border-radius: 5px;
    padding: 3px 6px;
    color: #ececf1;
}
QComboBox {
    background-color: #24242d;
    border: 1px solid #32323e;
    border-radius: 6px;
    padding: 3px 10px 3px 10px;
    min-width: 58px;
}
QComboBox:hover {
    background-color: #2e2e3a;
    border-color: #464656;
}
QComboBox::drop-down {
    border: none;
    background: transparent;
    width: 18px;
}
QComboBox::down-arrow {
    width: 10px;
    height: 10px;
}
QHeaderView::section {
    background-color: #24242c;
    color: #dcdce4;
    border: none;
    padding: 5px;
}
QSlider::groove:horizontal {
    height: 4px;
    background: #1b1b22;
    border: 1px solid #30303c;
    border-radius: 2px;
}
QSlider::sub-page:horizontal {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #e86a17, stop:1 #f59e0b);
    border: none;
    border-radius: 2px;
}
QSlider::add-page:horizontal {
    background: #1b1b22;
    border: 1px solid #30303c;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #e8e8ee;
    border: none;
    width: 8px;
    height: 8px;
    margin: -2px 0;
    border-radius: 4px;
}
QSlider::handle:horizontal:hover {
    background: #ffffff;
    width: 10px;
    height: 10px;
    margin: -3px 0;
    border-radius: 5px;
}
QLabel#speedLabel {
    color: #9a9aac;
    font-size: 11px;
    font-weight: 600;
    background: transparent;
    padding-right: 2px;
}
QComboBox#speedCombo {
    background-color: #23232c;
    color: #ececf1;
    border: 1px solid #383846;
    border-radius: 4px;
    padding: 0px 14px 0px 6px;
    font-size: 10.5px;
    font-weight: 600;
    min-width: 38px;
}
QComboBox#speedCombo:hover {
    background-color: #2d2d38;
    border-color: #e86a17;
}
QComboBox#speedCombo::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 13px;
    border-left: 1px solid #383846;
    border-top-right-radius: 4px;
    border-bottom-right-radius: 4px;
}
QComboBox#speedCombo::down-arrow {
    image: none;
    border: none;
    width: 0px;
    height: 0px;
}
QComboBox#speedCombo QAbstractItemView {
    background-color: #1f1f26;
    color: #ececf1;
    border: 1px solid #383846;
    selection-background-color: #e86a17;
    selection-color: #ffffff;
    outline: 0;
}
QStatusBar {
    background-color: #141418;
    color: #8c8c9c;
    border-top: 1px solid #202028;
}
QScrollBar:vertical {
    background: #141418;
    width: 10px;
    margin: 2px;
    border: none;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #3a3a48;
    min-height: 28px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #55556a;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
    width: 0px;
    border: none;
    background: none;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
}
QScrollBar:horizontal {
    background: #141418;
    height: 10px;
    margin: 2px;
    border: none;
    border-radius: 5px;
}
QScrollBar::handle:horizontal {
    background: #3a3a48;
    min-width: 28px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal:hover {
    background: #55556a;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    height: 0px;
    width: 0px;
    border: none;
    background: none;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
}
"""


def main() -> int:
    if sys.platform.startswith("linux"):
        # Use X11/XWayland (xcb) so LibVLC set_xwindow() embeds cleanly and GNOME doesn't draw double Wayland titlebars
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    if not getattr(sys, "frozen", False):
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BlueKingStudios.VideoKing.1")
        except Exception:
            pass

    app = QApplication(sys.argv)
    app.setApplicationName("VideoKing")
    app.setWindowIcon(icon_video_king(64))
    app.setStyleSheet(VLC_STYLESHEET)

    window = MainWindow()
    window.show()
    app.processEvents()

    if len(sys.argv) > 1:
        window._add_to_playlist(sys.argv[1])
        window._play_playlist_index(0)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

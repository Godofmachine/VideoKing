"""Generate textbook multi-resolution Windows .ico from icon_video_king using Pillow."""

from __future__ import annotations

import io
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from PIL import Image
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtWidgets import QApplication

from floating_vlc.icons import icon_video_king


def build_ico(dest: Path) -> None:
    _app = QApplication.instance() or QApplication([])
    pm = icon_video_king(256).pixmap(256, 256)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    pm.save(buf, "PNG")
    img = Image.open(io.BytesIO(bytes(buf.data()))).convert("RGBA")
    buf.close()

    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(
        str(dest),
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Generated multi-size {dest} ({dest.stat().st_size} bytes)")


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    build_ico(root / "assets" / "video_king.ico")

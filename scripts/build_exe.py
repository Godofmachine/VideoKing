"""Package Video King into a fast-loading standalone Windows .exe using PyInstaller."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENTRY = ROOT / "src" / "floating_vlc" / "__main__.py"
LIBVLC = ROOT / "vendor" / "libvlc"
MODELS = ROOT / "vendor" / "models"
ICON_PATH = ROOT / "assets" / "video_king.ico"


def main() -> int:
    if not (LIBVLC / "libvlc.dll").exists():
        print("Error: vendor/libvlc/libvlc.dll not found. Run scripts/setup_libvlc.py first.")
        return 1

    if not ICON_PATH.exists():
        subprocess.check_call([sys.executable, str(ROOT / "scripts" / "make_icon.py")], cwd=str(ROOT))

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        "VideoKing",
        "--icon",
        str(ICON_PATH),
        "--paths",
        str(ROOT / "src"),
        # Exclude unused heavy Qt modules to shrink bundle & speed up launch
        "--exclude-module",
        "PySide6.QtWebEngineCore",
        "--exclude-module",
        "PySide6.QtWebEngineWidgets",
        "--exclude-module",
        "PySide6.QtPdf",
        "--exclude-module",
        "PySide6.QtQuick",
        "--exclude-module",
        "PySide6.QtQml",
        "--exclude-module",
        "PySide6.Qt3DCore",
        # Bundle 64-bit LibVLC DLLs, Silero VAD ONNX model, and certifi CA bundle
        "--collect-data",
        "certifi",
        "--add-data",
        f"{LIBVLC};vendor/libvlc",
        "--add-data",
        f"{MODELS};vendor/models",
        str(ENTRY),
    ]
    print("Running:", " ".join(cmd))
    return subprocess.call(cmd, cwd=str(ROOT))


if __name__ == "__main__":
    raise SystemExit(main())

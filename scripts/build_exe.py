"""Package VideoKing into a fast-loading standalone Windows .exe using PyInstaller."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENTRY = ROOT / "src" / "videoking" / "__main__.py"
LIBVLC = ROOT / "vendor" / "libvlc"
MODELS = ROOT / "vendor" / "models"
ICON_PATH = ROOT / "assets" / "video_king.ico"


def main() -> int:
    is_win = sys.platform == "win32"
    if is_win and not (LIBVLC / "libvlc.dll").exists():
        print("Error: vendor/libvlc/libvlc.dll not found. Run scripts/setup_libvlc.py first.")
        return 1

    if is_win and not ICON_PATH.exists():
        subprocess.check_call([sys.executable, str(ROOT / "scripts" / "make_icon.py")], cwd=str(ROOT))

    sep = os.pathsep
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        "VideoKing",
        *(["--icon", str(ICON_PATH)] if is_win and ICON_PATH.exists() else []),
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
        # Bundle certifi CA bundle, Silero VAD ONNX model, and LibVLC runtime (when staged in vendor/libvlc)
        "--collect-data",
        "certifi",
        *(["--add-data", f"{LIBVLC}{sep}vendor/libvlc"] if LIBVLC.is_dir() else []),
        *(["--add-data", f"{MODELS}{sep}vendor/models"] if MODELS.is_dir() else []),
        str(ENTRY),
    ]
    print("Running:", " ".join(cmd))
    rc = subprocess.call(cmd, cwd=str(ROOT))
    if rc == 0:
        _prune_unused_bundle_files(ROOT / "dist" / "VideoKing" / "_internal")
    return rc


def _prune_unused_bundle_files(internal_dir: Path) -> None:
    """Remove unused Qt/VLC files while keeping translations, AI Auto-Sync, and all playback codecs."""
    if not internal_dir.is_dir():
        return
    removed_bytes = 0
    pyside_dir = internal_dir / "PySide6"
    for pattern in ("opengl32sw.dll", "Qt6Quick*.dll", "Qt6Qml*.dll", "Qt6Pdf*.dll"):
        for p in pyside_dir.glob(pattern):
            if p.is_file():
                removed_bytes += p.stat().st_size
                p.unlink(missing_ok=True)
    for sub in ("gui", "lua"):
        d = internal_dir / "vendor" / "libvlc" / "plugins" / sub
        if d.is_dir():
            removed_bytes += sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
            shutil.rmtree(d, ignore_errors=True)
    print(f"Pruned {removed_bytes / 1024 / 1024:.1f} MB of unused Qt/VLC files.")


if __name__ == "__main__":
    raise SystemExit(main())

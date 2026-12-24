"""Build a compressed Windows installer (dist/VideoKingSetup.exe) using Inno Setup."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ISS_PATH = ROOT / "scripts" / "VideoKing.iss"
ISCC_CANDIDATES = [
    Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
    Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    Path.home() / "AppData" / "Local" / "Programs" / "Inno Setup 6" / "ISCC.exe",
]


def find_iscc() -> Path | None:
    for p in ISCC_CANDIDATES:
        if p.exists():
            return p
    return None


def main() -> int:
    if not (ROOT / "dist" / "VideoKing" / "VideoKing.exe").exists():
        print("Error: dist/VideoKing/VideoKing.exe not found. Run scripts/build_exe.py first.")
        return 1

    iscc = find_iscc()
    if iscc is None:
        print("Inno Setup 6 not found. Installing via winget...")
        rc = subprocess.call(
            [
                "winget",
                "install",
                "-e",
                "--id",
                "JRSoftware.InnoSetup",
                "--silent",
                "--accept-package-agreements",
                "--accept-source-agreements",
            ]
        )
        if rc != 0:
            print("Failed to install Inno Setup 6.")
            return rc
        iscc = find_iscc()
        if iscc is None:
            print("ISCC.exe still not found after install.")
            return 1

    print(f"Building compressed installer with {iscc} ...")
    rc = subprocess.call([str(iscc), str(ISS_PATH)], cwd=str(ROOT))
    if rc == 0:
        out = ROOT / "dist" / "VideoKingSetup.exe"
        if out.exists():
            mb = out.stat().st_size / (1024 * 1024)
            print(f"Created {out} ({mb:.1f} MB)")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())

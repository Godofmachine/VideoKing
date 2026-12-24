"""Download and extract official 64-bit LibVLC DLLs from NuGet."""

from __future__ import annotations

import io
import shutil
import zipfile
from pathlib import Path
import requests

NUGET_URL = "https://www.nuget.org/api/v2/package/VideoLAN.LibVLC.Windows/3.0.21"
TARGET_DIR = Path(__file__).resolve().parent.parent / "vendor" / "libvlc"
X64_PREFIX = "build/x64/"


def main() -> None:
    if (TARGET_DIR / "libvlc.dll").exists() and (TARGET_DIR / "plugins").is_dir():
        print(f"LibVLC already present at {TARGET_DIR}")
        return

    print(f"Downloading 64-bit LibVLC from {NUGET_URL} ...")
    resp = requests.get(NUGET_URL, timeout=120)
    resp.raise_for_status()

    if TARGET_DIR.exists():
        shutil.rmtree(TARGET_DIR)
    TARGET_DIR.mkdir(parents=True, exist_ok=True)

    print("Extracting x64 runtime files ...")
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        for member in zf.infolist():
            if not member.filename.startswith(X64_PREFIX) or member.is_dir():
                continue
            rel_path = member.filename[len(X64_PREFIX) :]
            if not rel_path:
                continue
            dest = TARGET_DIR / rel_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member) as src, open(dest, "wb") as dst:
                shutil.copyfileobj(src, dst)

    print(f"Done! LibVLC extracted to {TARGET_DIR}")


if __name__ == "__main__":
    main()

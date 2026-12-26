"""Build a lightweight hot-patch archive (patch/videoking-patch.zip + patch/patch.json)."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_PKG = ROOT / "src" / "videoking"
PATCH_DIR = ROOT / "patch"
PATCH_ZIP = PATCH_DIR / "videoking-patch.zip"
PATCH_JSON = PATCH_DIR / "patch.json"
RAW_ZIP_URL = "https://raw.githubusercontent.com/Godofmachine/VideoKing/main/patch/videoking-patch.zip"


def _read_version() -> str:
    text = (SRC_PKG / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    return m.group(1) if m else "0.1.0"


def _next_patch_id() -> int:
    if PATCH_JSON.is_file():
        try:
            data = json.loads(PATCH_JSON.read_text(encoding="utf-8"))
            return int(data.get("patch_id", 0) or 0) + 1
        except Exception:
            pass
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Build lightweight VideoKing hot-patch.")
    parser.add_argument("--patch-id", type=int, default=None, help="Explicit patch_id (default: auto-increment).")
    parser.add_argument("--notes", default="Bug fixes and improvements.", help="Short patch release notes.")
    args = parser.parse_args()

    PATCH_DIR.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(PATCH_ZIP, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for file_path in sorted(SRC_PKG.rglob("*")):
            if not file_path.is_file():
                continue
            if "__pycache__" in file_path.parts or file_path.suffix == ".pyc":
                continue
            arcname = Path("videoking") / file_path.relative_to(SRC_PKG)
            zf.write(file_path, arcname.as_posix())

    sha256 = hashlib.sha256(PATCH_ZIP.read_bytes()).hexdigest().lower()
    patch_id = args.patch_id if args.patch_id is not None else _next_patch_id()
    manifest = {
        "target_version": _read_version(),
        "patch_id": patch_id,
        "sha256": sha256,
        "url": RAW_ZIP_URL,
        "notes": args.notes,
    }
    PATCH_JSON.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    size_kb = PATCH_ZIP.stat().st_size / 1024
    print(f"Built {PATCH_ZIP} ({size_kb:.1f} KB), patch_id={patch_id}, sha256={sha256[:12]}...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

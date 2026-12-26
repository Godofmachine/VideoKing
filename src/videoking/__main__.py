"""Module entry point for `python -m videoking` and PyInstaller with hot-patch support."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path


def _patch_root() -> Path:
    return Path.home() / ".floating_vlc" / "app_patch"


def _enable_hot_patch() -> bool:
    """Prepend user-installed hot-patch directory to sys.path if valid."""
    patch_root = _patch_root()
    pkg_init = patch_root / "videoking" / "__init__.py"
    meta_file = patch_root / "patch_meta.json"
    if not pkg_init.is_file() or not meta_file.is_file():
        return False
    try:
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        if not isinstance(meta, dict) or not meta.get("patch_id"):
            return False
    except Exception:
        return False
    patch_str = str(patch_root)
    if patch_str not in sys.path:
        sys.path.insert(0, patch_str)
    return True


def _purge_videoking_modules() -> None:
    for name in [k for k in sys.modules if k == "videoking" or k.startswith("videoking.")]:
        sys.modules.pop(name, None)


def _launch() -> int:
    used_patch = _enable_hot_patch()
    try:
        from videoking.app import main

        return main()
    except Exception:
        if not used_patch:
            raise
        # Fall back cleanly to the bundled videoking package if a hot-patch is broken
        patch_root = _patch_root()
        patch_str = str(patch_root)
        while patch_str in sys.path:
            sys.path.remove(patch_str)
        _purge_videoking_modules()
        shutil.rmtree(patch_root, ignore_errors=True)
        from videoking.app import main

        return main()


if __name__ == "__main__":
    raise SystemExit(_launch())

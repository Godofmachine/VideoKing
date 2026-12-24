"""Bump Video King version, rebuild VideoKing.exe + VideoKingSetup.exe, and tag a release."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INIT_FILE = ROOT / "src" / "floating_vlc" / "__init__.py"
ISS_FILE = ROOT / "scripts" / "VideoKing.iss"


def bump_version(new_version: str) -> None:
    clean = new_version.lstrip("vV").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", clean):
        raise ValueError(f"Version must look like 0.1.1 (got {new_version!r})")

    init_text = INIT_FILE.read_text(encoding="utf-8")
    init_text = re.sub(
        r'__version__\s*=\s*"[^"]+"',
        f'__version__ = "{clean}"',
        init_text,
    )
    INIT_FILE.write_text(init_text, encoding="utf-8")

    iss_text = ISS_FILE.read_text(encoding="utf-8")
    iss_text = re.sub(
        r"AppVersion=.*",
        f"AppVersion={clean}",
        iss_text,
    )
    ISS_FILE.write_text(iss_text, encoding="utf-8")
    print(f"Updated version to {clean} in {INIT_FILE.name} and {ISS_FILE.name}")


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python scripts/release.py <version>  (e.g. 0.1.1)")
        return 1

    version = sys.argv[1].lstrip("vV").strip()
    bump_version(version)

    subprocess.check_call([sys.executable, str(ROOT / "scripts" / "build_exe.py")])
    subprocess.check_call([sys.executable, str(ROOT / "scripts" / "build_installer.py")])

    tag = f"v{version}"
    subprocess.check_call(["git", "add", "."], cwd=ROOT)
    subprocess.check_call(["git", "commit", "-m", f"Release {tag}"], cwd=ROOT)
    subprocess.check_call(["git", "tag", tag], cwd=ROOT)

    print("\nRelease built and tagged:", tag)
    print("Next steps:")
    print(f"  1. git push origin main --tags")
    print(f"  2. On GitHub, create Release {tag} and upload dist/VideoKingSetup.exe")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

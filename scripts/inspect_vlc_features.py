"""Collect real VLC features/modules/hotkeys from the installed VLC and compare with Floating VLC."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

VLC_CANDIDATES = [
    Path(r"C:\Program Files\VideoLAN\VLC\vlc.exe"),
    Path(r"C:\Program Files (x86)\VideoLAN\VLC\vlc.exe"),
]

# Key desktop player features to audit against Floating VLC
FEATURE_AUDIT: dict[str, list[tuple[str, bool]]] = {
    "Core Playback": [
        ("Play / Pause / Stop", True),
        ("Seek bar + Clickable Remaining/Total Time", True),
        ("Playback Speed (0.5x - 2.0x + [, ], =)", True),
        ("Jump Backward / Forward (±5s, ±10s) & Jump to Time (Ctrl+T)", True),
        ("Playlist (Add, Folder, Next/Prev, Clear, Drag & Drop)", True),
        ("Loop / Repeat One / Repeat All / Shuffle", False),
        ("A-B Loop", False),
        ("Frame-by-Frame Step (E)", False),
        ("Bookmarks", False),
    ],
    "Audio": [
        ("Volume up to 125% + VLC Wedge Volume Ramp", True),
        ("Mute (M) + Audio Track Switch (B)", True),
        ("10-Band Graphic Equalizer + Presets (Ctrl+E)", True),
        ("Audio Delay / Sync (J / K)", False),
        ("Stereo Mode / Visualizations", False),
    ],
    "Video & Floating PiP": [
        ("Always-on-Top Floating PiP with Subtitles & Hover Controls (P)", True),
        ("Fullscreen (F) + Double-click", True),
        ("Always on Top (Main Window)", True),
        ("Aspect Ratio Cycling (A) & Crop Cycling (C)", True),
        ("Image Adjustments: Brightness / Contrast / Saturation", True),
        ("Take Snapshot (Shift+S + Footer Button)", True),
        ("On-Screen Display (OSD) Toast Notifications", True),
        ("Video Zoom / Rotate / Deinterlace", False),
    ],
    "Subtitles": [
        ("Native Subtitle Rendering (SRT, ASS, VobSub, PGS) in Normal & PiP", True),
        ("Async Subtitle Downloader (Podnapisi + OpenSubtitles Hash)", True),
        ("CC Quick Menu (Download, Load File, Track Switch, Delay)", True),
        ("Cycle Subtitle Tracks (V) & Delay Sync (G / H)", True),
        ("Subtitle Font / Size / Position Settings", False),
    ],
    "Media & Tools": [
        ("Open File / Folder / Network Stream", True),
        ("Media Information (Ctrl+I)", True),
        ("Record / Convert / Stream Wizard", False),
    ],
}


def find_vlc_exe() -> Path | None:
    for p in VLC_CANDIDATES:
        if p.exists():
            return p
    return None


def inspect_vlc_modules(vlc_exe: Path) -> list[str]:
    """Query VLC's compiled plugin/module list cleanly without launching a GUI."""
    # On Windows, vlc.exe -I dummy --list writes modules to stdout or vlc-help.txt
    proc = subprocess.run(
        [str(vlc_exe), "-I", "dummy", "--no-video", "--no-audio", "--list", "vlc://quit"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    lines = [line.strip() for line in (proc.stdout + "\n" + proc.stderr).splitlines() if line.strip()]
    return lines


def main() -> None:
    vlc_exe = find_vlc_exe()
    if vlc_exe:
        print(f"Found installed VLC: {vlc_exe}")
        try:
            modules = inspect_vlc_modules(vlc_exe)
            # Filter out noise, keep module lines like "access_http   HTTP input"
            mod_entries = [m for m in modules if re.match(r"^[a-z0-9_]+\s{2,}.+", m)]
            print(f"Collected {len(mod_entries)} VLC modules via `vlc --list`.\n")
        except Exception as exc:
            print(f"Note: could not query `vlc --list` ({exc}). Showing feature audit.\n")
    else:
        print("VLC executable not found in standard Program Files paths.\n")

    print("=== Floating VLC vs Real VLC Feature Audit ===")
    total = 0
    done = 0
    for category, items in FEATURE_AUDIT.items():
        print(f"\n[{category}]")
        for name, implemented in items:
            total += 1
            if implemented:
                done += 1
            mark = "[x]" if implemented else "[ ]"
            print(f"  {mark} {name}")

    print(f"\nSummary: {done}/{total} key desktop features implemented.")


if __name__ == "__main__":
    main()

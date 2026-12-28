"""OTA update checker & Inno Setup installer runner (GitHub Releases or JSON manifest)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import requests
from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .subtitle_service import load_config, save_config

DEFAULT_UPDATE_SOURCE = "Godofmachine/VideoKing"
PATCH_MANIFEST_URL = (
    "https://raw.githubusercontent.com/Godofmachine/VideoKing/main/patch/patch.json"
)
PATCH_ROOT = Path.home() / ".floating_vlc" / "app_patch"


@dataclass
class HotPatchInfo:
    target_version: str
    patch_id: int
    sha256: str
    download_url: str
    notes: str = ""


@dataclass
class UpdateInfo:
    current_version: str
    latest_version: str
    has_update: bool
    download_url: str = ""
    release_notes: str = ""
    page_url: str = ""
    is_hot_patch: bool = False
    hot_patch: Optional[HotPatchInfo] = None


def parse_version(version_str: str) -> tuple[int, ...]:
    """Parse 'v0.2.1' or '0.2.1' into a comparable integer tuple."""
    nums = re.findall(r"\d+", version_str or "")
    return tuple(int(n) for n in nums) if nums else (0,)


def is_newer_version(latest: str, current: str) -> bool:
    """Return True if latest > current using numeric version tuple comparison."""
    a = parse_version(latest)
    b = parse_version(current)
    max_len = max(len(a), len(b))
    a_pad = a + (0,) * (max_len - len(a))
    b_pad = b + (0,) * (max_len - len(b))
    return a_pad > b_pad


def load_update_source() -> str:
    cfg = load_config()
    return str(cfg.get("update_source", DEFAULT_UPDATE_SOURCE)).strip() or DEFAULT_UPDATE_SOURCE


def save_update_source(source: str) -> None:
    cfg = load_config()
    cfg["update_source"] = source.strip() or DEFAULT_UPDATE_SOURCE
    save_config(cfg)


def get_auto_download_updates() -> bool:
    cfg = load_config()
    return bool(cfg.get("auto_download_updates", False))


def set_auto_download_updates(enabled: bool) -> None:
    cfg = load_config()
    cfg["auto_download_updates"] = bool(enabled)
    save_config(cfg)


def select_asset_for_platform(assets: list[dict], platform: Optional[str] = None) -> str:
    """Pick the release asset matching the current OS (Windows, Linux, or macOS)."""
    plat = (platform or sys.platform).lower()
    if plat == "win32":
        for asset in assets:
            name = str(asset.get("name", "")).lower()
            if name.endswith(".exe"):
                url = str(asset.get("browser_download_url", ""))
                if "setup" in name:
                    return url
                if url:
                    return url
    elif plat.startswith("linux"):
        for asset in assets:
            name = str(asset.get("name", "")).lower()
            if "linux" in name and (name.endswith(".tar.gz") or name.endswith(".appimage") or name.endswith(".deb")):
                return str(asset.get("browser_download_url", ""))
    elif plat == "darwin":
        for asset in assets:
            name = str(asset.get("name", "")).lower()
            if ("macos" in name or "darwin" in name or "mac" in name) and (
                name.endswith(".tar.gz") or name.endswith(".dmg") or name.endswith(".pkg")
            ):
                return str(asset.get("browser_download_url", ""))
    return ""


def check_for_updates(
    source: Optional[str] = None,
    current_version: str = __version__,
    timeout: int = 12,
) -> UpdateInfo:
    """
    Check for a newer release from either:
      - A GitHub 'owner/repo' slug (uses GitHub Releases API)
      - A direct https://.../version.json manifest URL
    """
    src = (source or load_update_source()).strip()
    headers = {
        "User-Agent": f"VideoKing/{current_version}",
        "Accept": "application/json",
    }

    if src.startswith("http://") or src.startswith("https://"):
        resp = requests.get(src, headers=headers, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        latest = str(data.get("version", current_version)).lstrip("vV")
        dl_url = str(data.get("url", ""))
        notes = str(data.get("notes", ""))
        page_url = str(data.get("page_url", src))
    else:
        api_url = f"https://api.github.com/repos/{src}/releases/latest"
        resp = requests.get(api_url, headers=headers, timeout=timeout)
        if resp.status_code == 404:
            raise RuntimeError(
                f"No published releases found at github.com/{src} yet."
            )
        resp.raise_for_status()
        data = resp.json()
        latest = str(data.get("tag_name") or data.get("name") or current_version).lstrip("vV")
        notes = str(data.get("body") or "")
        page_url = str(data.get("html_url") or f"https://github.com/{src}/releases")
        dl_url = select_asset_for_platform(data.get("assets", []))

    return UpdateInfo(
        current_version=current_version,
        latest_version=latest,
        has_update=is_newer_version(latest, current_version),
        download_url=dl_url,
        release_notes=notes,
        page_url=page_url,
    )


def get_installed_patch_id(
    current_version: str = __version__,
    patch_root: Optional[Path] = None,
) -> int:
    """Return the currently applied hot-patch ID for current_version, or 0."""
    root = patch_root or PATCH_ROOT
    meta_file = root / "patch_meta.json"
    if not meta_file.is_file():
        return 0
    try:
        data = json.loads(meta_file.read_text(encoding="utf-8"))
        if str(data.get("target_version", "")) != current_version:
            return 0
        return int(data.get("patch_id", 0) or 0)
    except Exception:
        return 0


def check_for_hot_patch(
    current_version: str = __version__,
    manifest_url: str = PATCH_MANIFEST_URL,
    timeout: int = 8,
    patch_root: Optional[Path] = None,
) -> Optional[HotPatchInfo]:
    """Check GitHub raw patch.json for a lightweight Python hot-patch."""
    headers = {"User-Agent": f"VideoKing/{current_version}", "Accept": "application/json"}
    resp = requests.get(manifest_url, headers=headers, timeout=timeout)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    data = resp.json()
    target = str(data.get("target_version", "")).strip()
    patch_id = int(data.get("patch_id", 0) or 0)
    dl_url = str(data.get("url", "")).strip()
    sha256 = str(data.get("sha256", "")).strip().lower()
    if not target or target != current_version or patch_id <= 0 or not dl_url:
        return None
    if patch_id <= get_installed_patch_id(current_version, patch_root=patch_root):
        return None
    return HotPatchInfo(
        target_version=target,
        patch_id=patch_id,
        sha256=sha256,
        download_url=dl_url,
        notes=str(data.get("notes", "")).strip(),
    )


def apply_hot_patch_zip(
    zip_path: Path,
    patch_info: HotPatchInfo,
    patch_root: Optional[Path] = None,
) -> Path:
    """Verify SHA-256 and extract videoking-patch.zip into the user patch directory."""
    raw = zip_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest().lower()
    if patch_info.sha256 and digest != patch_info.sha256:
        raise RuntimeError("Hot-patch SHA-256 verification failed.")

    root = patch_root or PATCH_ROOT
    root.parent.mkdir(parents=True, exist_ok=True)
    staging = root.parent / f".{root.name}_staging"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(staging)

    if not (staging / "videoking" / "__init__.py").is_file():
        shutil.rmtree(staging, ignore_errors=True)
        raise RuntimeError("Hot-patch archive is missing videoking/__init__.py.")

    meta = {
        "target_version": patch_info.target_version,
        "patch_id": patch_info.patch_id,
        "sha256": digest,
    }
    (staging / "patch_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    backup = root.parent / f".{root.name}_old"
    shutil.rmtree(backup, ignore_errors=True)
    if root.exists():
        root.rename(backup)
    staging.rename(root)
    shutil.rmtree(backup, ignore_errors=True)
    return root


class _CheckWorker(QThread):
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, source: str) -> None:
        super().__init__()
        self.source = source

    def run(self) -> None:
        try:
            info = check_for_updates(self.source, __version__)
            if not info.has_update:
                try:
                    patch = check_for_hot_patch(__version__)
                except Exception:
                    patch = None
                if patch is not None:
                    info = UpdateInfo(
                        current_version=__version__,
                        latest_version=f"{patch.target_version}+p{patch.patch_id}",
                        has_update=True,
                        download_url=patch.download_url,
                        release_notes=patch.notes or "Lightweight hotfix update.",
                        page_url=f"https://github.com/{self.source}",
                        is_hot_patch=True,
                        hot_patch=patch,
                    )
            self.finished_ok.emit(info)
        except Exception as exc:
            self.failed.emit(str(exc))


class _DownloadWorker(QThread):
    progress = Signal(int)
    finished_ok = Signal(str)
    failed = Signal(str)

    def __init__(self, url: str, version: str, hot_patch: Optional[HotPatchInfo] = None) -> None:
        super().__init__()
        self.url = url
        self.version = version
        self.hot_patch = hot_patch

    def run(self) -> None:
        try:
            url_name = self.url.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
            ext = (
                ".zip"
                if self.hot_patch is not None
                else (
                    ".exe"
                    if url_name.lower().endswith(".exe")
                    else (".tar.gz" if url_name.lower().endswith(".tar.gz") else "")
                )
            )
            dest = Path(tempfile.gettempdir()) / f"VideoKingUpdate_{self.version}{ext}"
            part = dest.with_name(dest.name + ".part")
            with requests.get(self.url, stream=True, timeout=30) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("Content-Length", 0) or 0)
                downloaded = 0
                with open(part, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=65536):
                        if not chunk:
                            continue
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            self.progress.emit(min(100, int(downloaded * 100 / total)))
            os.replace(part, dest)
            if self.hot_patch is not None:
                apply_hot_patch_zip(dest, self.hot_patch)
            self.progress.emit(100)
            self.finished_ok.emit(str(dest))
        except Exception as exc:
            self.failed.emit(str(exc))


class UpdateManager(QObject):
    """Persistent application-wide OTA update manager that survives dialog close."""

    state_changed = Signal()
    progress_changed = Signal(int)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.state: str = "idle"  # idle | checking | available | up_to_date | downloading | ready | error
        self.info: Optional[UpdateInfo] = None
        self.progress: int = 0
        self.status_text: str = "Ready to check for updates."
        self.installer_path: Optional[str] = None
        self._auto_launch: bool = True
        self._launching: bool = False
        self._check_worker: Optional[_CheckWorker] = None
        self._dl_worker: Optional[_DownloadWorker] = None
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._wait_workers)

    def _wait_workers(self) -> None:
        for w in (self._check_worker, self._dl_worker):
            if w is not None and w.isRunning():
                w.quit()
                w.wait(1500)

    def check_for_updates(self, force: bool = False) -> None:
        if self.state in ("checking", "downloading"):
            return
        if not force and self.state in ("available", "ready") and self.info is not None:
            return
        self.state = "checking"
        self.status_text = "Checking GitHub Releases for updates..."
        self.state_changed.emit()

        self._check_worker = _CheckWorker(DEFAULT_UPDATE_SOURCE)
        self._check_worker.finished_ok.connect(self._on_check_ok)
        self._check_worker.failed.connect(self._on_check_failed)
        self._check_worker.start()

    def _on_check_ok(self, info: UpdateInfo) -> None:
        self.info = info
        if info.has_update:
            self.state = "available"
            if info.download_url:
                self.status_text = (
                    f"Update available: VideoKing {info.latest_version} "
                    f"(you have {info.current_version})."
                )
            else:
                self.status_text = (
                    f"Version {info.latest_version} found, but no .exe installer asset was attached."
                )
        else:
            self.state = "up_to_date"
            self.status_text = f"You are on the latest version ({info.current_version})."
        self.state_changed.emit()

    def _on_check_failed(self, err: str) -> None:
        self.state = "error"
        self.status_text = f"Update check failed: {err}"
        self.state_changed.emit()

    def start_download(self, auto_launch: bool = True) -> None:
        if self.state == "downloading":
            if auto_launch:
                self._auto_launch = True
            return
        if self.state == "ready" and self.installer_path and Path(self.installer_path).is_file():
            if auto_launch:
                self.launch_installer_and_quit()
            return
        if not self.info or not self.info.download_url:
            return

        self._auto_launch = auto_launch
        self.state = "downloading"
        self.progress = 0
        self.status_text = f"Downloading VideoKing {self.info.latest_version} in background..."
        self.state_changed.emit()
        self.progress_changed.emit(0)

        self._dl_worker = _DownloadWorker(
            self.info.download_url,
            self.info.latest_version,
            hot_patch=self.info.hot_patch,
        )
        self._dl_worker.progress.connect(self._on_dl_progress)
        self._dl_worker.finished_ok.connect(self._on_dl_ok)
        self._dl_worker.failed.connect(self._on_dl_failed)
        self._dl_worker.start()

    def _on_dl_progress(self, pct: int) -> None:
        self.progress = pct
        self.progress_changed.emit(pct)

    def _on_dl_ok(self, installer_path: str) -> None:
        self.installer_path = installer_path
        self.progress = 100
        self.state = "ready"
        self.status_text = "Update downloaded and ready to install."
        self.progress_changed.emit(100)
        self.state_changed.emit()
        if self._auto_launch:
            self.launch_installer_and_quit()

    def _on_dl_failed(self, err: str) -> None:
        self.state = "error"
        self.status_text = f"Download failed: {err}"
        self.state_changed.emit()

    def launch_installer_and_quit(self) -> None:
        if self._launching:
            return
        if self.info and self.info.is_hot_patch:
            self._launching = True
            try:
                cmd = (
                    [sys.executable, *sys.argv[1:]]
                    if getattr(sys, "frozen", False)
                    else [sys.executable, "-m", "videoking", *sys.argv[1:]]
                )
                kwargs: dict = {}
                if sys.platform == "win32":
                    kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0)
                subprocess.Popen(cmd, **kwargs)
                QApplication.quit()
            except Exception as exc:
                self._launching = False
                self.state = "error"
                self.status_text = f"Failed to restart app: {exc}"
                self.state_changed.emit()
            return
        if not self.installer_path:
            return
        self._launching = True
        try:
            subprocess.Popen(
                [
                    self.installer_path,
                    "/VERYSILENT",
                    "/SUPPRESSMSGBOXES",
                    "/NORESTART",
                    "/CLOSEAPPLICATIONS",
                    "/RESTARTAPPLICATIONS",
                ],
                creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
            )
            QApplication.quit()
        except Exception as exc:
            self.state = "error"
            self.status_text = f"Failed to launch installer: {exc}"
            self.state_changed.emit()


_UPDATE_MANAGER: Optional[UpdateManager] = None


def get_update_manager() -> UpdateManager:
    global _UPDATE_MANAGER
    if _UPDATE_MANAGER is None:
        _UPDATE_MANAGER = UpdateManager(QApplication.instance())
    return _UPDATE_MANAGER


class UpdateDialog(QDialog):
    """Non-blocking OTA update checker & installer dialog backed by UpdateManager."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Check for Updates — VideoKing")
        self.setMinimumSize(460, 300)
        self.manager = get_update_manager()

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        header_row = QHBoxLayout()
        header = QLabel(f"Current Version: VideoKing {__version__}")
        header.setStyleSheet("font-weight: 700; font-size: 13px;")
        self.recheck_btn = QPushButton("Check Again")
        self.recheck_btn.clicked.connect(lambda: self.manager.check_for_updates(force=True))
        header_row.addWidget(header)
        header_row.addStretch(1)
        header_row.addWidget(self.recheck_btn)
        layout.addLayout(header_row)

        self.status_label = QLabel("Checking for updates...")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        self.notes_box = QTextEdit()
        self.notes_box.setReadOnly(True)
        self.notes_box.setPlaceholderText("Release notes will appear here when an update is available.")
        layout.addWidget(self.notes_box, 1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)

        self.auto_dl_check = QCheckBox("Automatically download updates in the background")
        self.auto_dl_check.setChecked(get_auto_download_updates())
        self.auto_dl_check.toggled.connect(set_auto_download_updates)
        layout.addWidget(self.auto_dl_check)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.install_btn = QPushButton("Download Update")
        self.install_btn.setObjectName("primaryBtn")
        self.install_btn.setEnabled(False)
        self.install_btn.clicked.connect(lambda: self.manager.start_download(auto_launch=False))
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(self.install_btn)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self.manager.state_changed.connect(self._sync_from_manager)
        self.manager.progress_changed.connect(self._on_progress)
        self.finished.connect(self._disconnect_manager)

        self._sync_from_manager()
        if self.manager.state in ("idle", "up_to_date", "error"):
            self.manager.check_for_updates(force=True)

    def _disconnect_manager(self) -> None:
        try:
            self.manager.state_changed.disconnect(self._sync_from_manager)
            self.manager.progress_changed.disconnect(self._on_progress)
        except Exception:
            pass

    def _on_progress(self, pct: int) -> None:
        self.progress_bar.setValue(pct)

    def _sync_from_manager(self) -> None:
        m = self.manager
        self.status_label.setText(m.status_text)
        if m.info is not None:
            self.notes_box.setPlainText(m.info.release_notes or "")

        if m.state == "checking":
            self.recheck_btn.setEnabled(False)
            self.install_btn.setEnabled(False)
            self.progress_bar.hide()
        elif m.state == "downloading":
            self.recheck_btn.setEnabled(False)
            self.install_btn.setEnabled(False)
            self.install_btn.setText("Downloading in Background...")
            self.progress_bar.setValue(m.progress)
            self.progress_bar.show()
        elif m.state == "ready":
            self.recheck_btn.setEnabled(False)
            self.install_btn.setEnabled(True)
            self.install_btn.setText("Restart to Update")
            self.progress_bar.setValue(100)
            self.progress_bar.show()
        elif m.state == "available":
            self.recheck_btn.setEnabled(True)
            self.install_btn.setText("Download Update")
            self.install_btn.setEnabled(bool(m.info and m.info.download_url))
            self.progress_bar.hide()
        else:
            self.recheck_btn.setEnabled(True)
            self.install_btn.setText("Download Update")
            self.install_btn.setEnabled(bool(m.info and m.info.has_update and m.info.download_url))
            self.progress_bar.hide()


class WelcomeDialog(QDialog):
    """First-run onboarding & post-update changelog dialog."""

    def __init__(
        self,
        is_first_run: bool,
        previous_version: str = "",
        release_notes: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(
            "Welcome to VideoKing" if is_first_run else f"Welcome to VideoKing {__version__}"
        )
        self.setMinimumSize(480, 340)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        title = QLabel(
            f"Welcome to VideoKing {__version__}"
            if is_first_run
            else f"Updated to VideoKing {__version__}"
        )
        title.setStyleSheet("font-size: 16px; font-weight: 700; color: #f59e0b;")
        layout.addWidget(title)

        sub = QLabel(
            "A fast, modern desktop media player powered by LibVLC:"
            if is_first_run
            else f"What's new since {previous_version or 'the previous version'}:"
        )
        sub.setStyleSheet("color: #c8c8d4; font-size: 12px;")
        layout.addWidget(sub)

        body = QTextEdit()
        body.setReadOnly(True)
        if is_first_run:
            body.setPlainText(
                "• Always-on-top Picture-in-Picture with Subtitles (press Shift+P)\n"
                "• Drag any edge or corner of PiP to resize smoothly\n"
                "• Next / Previous in playlist or folder (press N / P)\n"
                "• Async Subtitle Downloader (press S) — never freezes playback\n"
                "• AI Subtitle Auto-Sync (press Shift+G)\n"
                "• Online Streams & Live Sports (press Ctrl+K)\n"
                "• Full VLC shortcuts: Space, F, Z (zoom), T (time), R (shuffle), Shift/Alt/Ctrl + Left/Right"
            )
        else:
            body.setPlainText(
                release_notes.strip()
                or f"VideoKing {__version__} is installed and ready.\n\n"
                "Check Help → Check for Updates for release details."
            )
        layout.addWidget(body, 1)

        self.auto_dl_check = QCheckBox("Automatically download updates in the background")
        self.auto_dl_check.setChecked(get_auto_download_updates())
        layout.addWidget(self.auto_dl_check)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        ok_btn = QPushButton("Get Started" if is_first_run else "Continue")
        ok_btn.setObjectName("primaryBtn")
        ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(ok_btn)
        layout.addLayout(btn_row)

    def accept(self) -> None:
        set_auto_download_updates(self.auto_dl_check.isChecked())
        cfg = load_config()
        cfg["last_seen_version"] = __version__
        save_config(cfg)
        super().accept()

    def reject(self) -> None:
        set_auto_download_updates(self.auto_dl_check.isChecked())
        cfg = load_config()
        cfg["last_seen_version"] = __version__
        save_config(cfg)
        super().reject()

"""OTA update checker & Inno Setup installer runner (GitHub Releases or JSON manifest)."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import requests
from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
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


@dataclass
class UpdateInfo:
    current_version: str
    latest_version: str
    has_update: bool
    download_url: str = ""
    release_notes: str = ""
    page_url: str = ""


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
        dl_url = ""
        for asset in data.get("assets", []):
            name = str(asset.get("name", "")).lower()
            if name.endswith(".exe"):
                dl_url = str(asset.get("browser_download_url", ""))
                if "setup" in name:
                    break

    return UpdateInfo(
        current_version=current_version,
        latest_version=latest,
        has_update=is_newer_version(latest, current_version),
        download_url=dl_url,
        release_notes=notes,
        page_url=page_url,
    )


class _CheckWorker(QThread):
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, source: str) -> None:
        super().__init__()
        self.source = source

    def run(self) -> None:
        try:
            info = check_for_updates(self.source, __version__)
            self.finished_ok.emit(info)
        except Exception as exc:
            self.failed.emit(str(exc))


class _DownloadWorker(QThread):
    progress = Signal(int)
    finished_ok = Signal(str)
    failed = Signal(str)

    def __init__(self, url: str, version: str) -> None:
        super().__init__()
        self.url = url
        self.version = version

    def run(self) -> None:
        try:
            dest = Path(tempfile.gettempdir()) / f"VideoKingSetup_{self.version}.exe"
            with requests.get(self.url, stream=True, timeout=30) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("Content-Length", 0) or 0)
                downloaded = 0
                with open(dest, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=65536):
                        if not chunk:
                            continue
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            self.progress.emit(min(100, int(downloaded * 100 / total)))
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
        self._check_worker: Optional[_CheckWorker] = None
        self._dl_worker: Optional[_DownloadWorker] = None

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

    def start_download(self) -> None:
        if self.state == "downloading":
            return
        if self.state == "ready" and self.installer_path and Path(self.installer_path).is_file():
            self.launch_installer_and_quit()
            return
        if not self.info or not self.info.download_url:
            return

        self.state = "downloading"
        self.progress = 0
        self.status_text = f"Downloading VideoKing {self.info.latest_version} in background..."
        self.state_changed.emit()
        self.progress_changed.emit(0)

        self._dl_worker = _DownloadWorker(self.info.download_url, self.info.latest_version)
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
        self.status_text = "Download complete. Launching installer and restarting VideoKing..."
        self.progress_changed.emit(100)
        self.state_changed.emit()
        self.launch_installer_and_quit()

    def _on_dl_failed(self, err: str) -> None:
        self.state = "error"
        self.status_text = f"Download failed: {err}"
        self.state_changed.emit()

    def launch_installer_and_quit(self) -> None:
        if not self.installer_path:
            return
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

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.install_btn = QPushButton("Download && Install Update")
        self.install_btn.setObjectName("primaryBtn")
        self.install_btn.setEnabled(False)
        self.install_btn.clicked.connect(self.manager.start_download)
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
            self.install_btn.setText("Install Update Now")
            self.progress_bar.setValue(100)
            self.progress_bar.show()
        elif m.state == "available":
            self.recheck_btn.setEnabled(True)
            self.install_btn.setText("Download && Install Update")
            self.install_btn.setEnabled(bool(m.info and m.info.download_url))
            self.progress_bar.hide()
        else:
            self.recheck_btn.setEnabled(True)
            self.install_btn.setText("Download && Install Update")
            self.install_btn.setEnabled(bool(m.info and m.info.has_update and m.info.download_url))
            self.progress_bar.hide()

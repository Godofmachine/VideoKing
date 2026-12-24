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
from PySide6.QtCore import Qt, QThread, Signal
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


class UpdateDialog(QDialog):
    """Non-blocking OTA update checker & installer dialog."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Check for Updates — Video King")
        self.setMinimumSize(460, 300)
        self._info: Optional[UpdateInfo] = None
        self._check_worker: Optional[_CheckWorker] = None
        self._dl_worker: Optional[_DownloadWorker] = None

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        header_row = QHBoxLayout()
        header = QLabel(f"Current Version: Video King {__version__}")
        header.setStyleSheet("font-weight: 700; font-size: 13px;")
        self.recheck_btn = QPushButton("Check Again")
        self.recheck_btn.clicked.connect(self.start_check)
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
        self.install_btn.clicked.connect(self.start_install)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(self.install_btn)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self.start_check()

    def start_check(self) -> None:
        src = DEFAULT_UPDATE_SOURCE
        self.recheck_btn.setEnabled(False)
        self.install_btn.setEnabled(False)
        self.status_label.setText("Checking GitHub Releases for updates...")
        self._check_worker = _CheckWorker(src)
        self._check_worker.finished_ok.connect(self._on_check_ok)
        self._check_worker.failed.connect(self._on_check_failed)
        self._check_worker.start()

    def _on_check_ok(self, info: UpdateInfo) -> None:
        self._info = info
        self.recheck_btn.setEnabled(True)
        if info.has_update:
            self.status_label.setText(
                f"Update available: Video King {info.latest_version} (you have {info.current_version})."
            )
            self.notes_box.setPlainText(info.release_notes or "No release notes provided.")
            self.install_btn.setEnabled(bool(info.download_url))
            if not info.download_url:
                self.status_label.setText(
                    f"Version {info.latest_version} found, but no .exe installer asset was attached."
                )
        else:
            self.status_label.setText(f"You are on the latest version ({info.current_version}).")
            self.notes_box.setPlainText(info.release_notes or "")

    def _on_check_failed(self, err: str) -> None:
        self.recheck_btn.setEnabled(True)
        self.status_label.setText(f"Update check failed: {err}")

    def start_install(self) -> None:
        if not self._info or not self._info.download_url:
            return
        self.install_btn.setEnabled(False)
        self.recheck_btn.setEnabled(False)
        self.progress_bar.setValue(0)
        self.progress_bar.show()
        self.status_label.setText(f"Downloading Video King {self._info.latest_version}...")

        self._dl_worker = _DownloadWorker(self._info.download_url, self._info.latest_version)
        self._dl_worker.progress.connect(self.progress_bar.setValue)
        self._dl_worker.finished_ok.connect(self._on_download_ok)
        self._dl_worker.failed.connect(self._on_download_failed)
        self._dl_worker.start()

    def _on_download_ok(self, installer_path: str) -> None:
        self.status_label.setText("Launching installer and restarting Video King...")
        try:
            subprocess.Popen(
                [
                    installer_path,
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
            self.status_label.setText(f"Failed to launch installer: {exc}")
            self.install_btn.setEnabled(True)

    def _on_download_failed(self, err: str) -> None:
        self.progress_bar.hide()
        self.recheck_btn.setEnabled(True)
        self.install_btn.setEnabled(True)
        self.status_label.setText(f"Download failed: {err}")

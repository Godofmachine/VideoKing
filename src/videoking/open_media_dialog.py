"""Tabbed Open Media dialog (File, Disc, Network, Capture Device, CineKing)."""

from __future__ import annotations

import webbrowser
from typing import Optional

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .cineking_service import (
    STREAM_PROVIDERS,
    CineKingItem,
    CineKingService,
    get_embed_url,
    parse_cineking_url,
)


_RETIRED_CK_WORKERS: list[QThread] = []


def _retire_ck_worker(worker: Optional[QThread]) -> None:
    if worker is None:
        return
    for sig_name in ("finished_ok", "failed"):
        sig = getattr(worker, sig_name, None)
        if sig is not None:
            try:
                sig.disconnect()
            except Exception:
                pass
    if worker.isRunning():
        _RETIRED_CK_WORKERS.append(worker)
        worker.finished.connect(
            lambda w=worker: _RETIRED_CK_WORKERS.remove(w) if w in _RETIRED_CK_WORKERS else None
        )


class _CineKingSearchWorker(QThread):
    finished_ok = Signal(list)
    failed = Signal(str)

    def __init__(self, service: CineKingService, query: str, mode: str) -> None:
        super().__init__()
        self.service = service
        self.query = query
        self.mode = mode

    def run(self) -> None:
        try:
            items: list[CineKingItem] = []
            if self.mode in ("All", "Movies & TV") and self.query.strip():
                items.extend(self.service.search_catalog(self.query))
            if self.mode in ("All", "Live Sports"):
                items.extend(self.service.fetch_live_sports(self.query))
            self.finished_ok.emit(items)
        except Exception as exc:
            self.failed.emit(str(exc))


class OpenMediaDialog(QDialog):
    """VLC-style tabbed Open Media dialog with CineKing integration."""

    def __init__(self, initial_tab: int = 0, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Open Media")
        self.resize(600, 440)
        self.selected_sources: list[str] = []
        self.selected_subtitle: Optional[str] = None
        self._cineking_service = CineKingService()
        self._ck_results: list[CineKingItem] = []
        self._ck_worker: Optional[_CineKingSearchWorker] = None

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)

        # --- Tab 0: File ---
        file_tab = QWidget()
        file_layout = QVBoxLayout(file_tab)
        self.file_list = QListWidget()
        file_btn_row = QHBoxLayout()
        add_btn = QPushButton("Add...")
        rem_btn = QPushButton("Remove")
        add_btn.clicked.connect(self._add_files)
        rem_btn.clicked.connect(self._remove_selected_file)
        file_btn_row.addStretch(1)
        file_btn_row.addWidget(add_btn)
        file_btn_row.addWidget(rem_btn)

        self.sub_check = QCheckBox("Use a subtitle file")
        sub_row = QHBoxLayout()
        self.sub_path = QLineEdit()
        self.sub_path.setEnabled(False)
        self.sub_browse = QPushButton("Browse...")
        self.sub_browse.setEnabled(False)
        self.sub_check.toggled.connect(self.sub_path.setEnabled)
        self.sub_check.toggled.connect(self.sub_browse.setEnabled)
        self.sub_browse.clicked.connect(self._browse_sub)
        sub_row.addWidget(self.sub_path, 1)
        sub_row.addWidget(self.sub_browse)

        file_layout.addWidget(QLabel("Select local media files:"))
        file_layout.addWidget(self.file_list, 1)
        file_layout.addLayout(file_btn_row)
        file_layout.addWidget(self.sub_check)
        file_layout.addLayout(sub_row)
        self.tabs.addTab(file_tab, "File")

        # --- Tab 1: Disc ---
        disc_tab = QWidget()
        disc_layout = QVBoxLayout(disc_tab)
        disc_box = QGroupBox("Disc Selection")
        disc_form = QFormLayout(disc_box)
        type_row = QHBoxLayout()
        self.disc_dvd = QRadioButton("DVD")
        self.disc_bd = QRadioButton("Blu-ray")
        self.disc_cd = QRadioButton("Audio CD")
        self.disc_dvd.setChecked(True)
        for rb in (self.disc_dvd, self.disc_bd, self.disc_cd):
            type_row.addWidget(rb)
        self.disc_device = QLineEdit("D:\\")
        disc_browse = QPushButton("Browse...")
        disc_browse.clicked.connect(self._browse_disc)
        dev_row = QHBoxLayout()
        dev_row.addWidget(self.disc_device, 1)
        dev_row.addWidget(disc_browse)
        disc_form.addRow("Type:", type_row)
        disc_form.addRow("Disc device:", dev_row)
        disc_layout.addWidget(disc_box)
        disc_layout.addStretch(1)
        self.tabs.addTab(disc_tab, "Disc")

        # --- Tab 2: Network ---
        net_tab = QWidget()
        net_layout = QVBoxLayout(net_tab)
        net_box = QGroupBox("Network Protocol")
        net_inner = QVBoxLayout(net_box)
        net_inner.addWidget(QLabel("Please enter a network URL:"))
        self.net_url = QComboBox()
        self.net_url.setEditable(True)
        self.net_url.lineEdit().setPlaceholderText("https://example.com/stream.mp4")
        net_inner.addWidget(self.net_url)
        examples = QLabel(
            "http://www.example.com/stream.avi\n"
            "rtp://@:1234\n"
            "mms://mms.examples.com/stream.asx\n"
            "rtsp://server.example.org:8080/test.sdp"
        )
        examples.setStyleSheet("color: #8c8c9c; font-size: 11px; padding-top: 6px;")
        net_inner.addWidget(examples)
        net_layout.addWidget(net_box)
        net_layout.addStretch(1)
        self.tabs.addTab(net_tab, "Network")

        # --- Tab 3: Capture Device ---
        cap_tab = QWidget()
        cap_layout = QVBoxLayout(cap_tab)
        cap_box = QGroupBox("Capture Mode")
        cap_form = QFormLayout(cap_box)
        self.cap_mode = QComboBox()
        self.cap_mode.addItem("Desktop (Screen)", "screen://")
        self.cap_mode.addItem("DirectShow (Camera / Mic)", "dshow://")
        self.cap_fps = QSpinBox()
        self.cap_fps.setRange(1, 60)
        self.cap_fps.setValue(30)
        self.cap_fps.setSuffix(" f/s")
        cap_form.addRow("Capture mode:", self.cap_mode)
        cap_form.addRow("Desired frame rate:", self.cap_fps)
        cap_layout.addWidget(cap_box)
        cap_layout.addStretch(1)
        self.tabs.addTab(cap_tab, "Capture Device")

        # --- Tab 4: CineKing ---
        ck_tab = QWidget()
        ck_layout = QVBoxLayout(ck_tab)
        ck_search_row = QHBoxLayout()
        self.ck_query = QLineEdit()
        self.ck_query.setPlaceholderText("Search movies, series, live sports, or paste stream URL...")
        self.ck_query.returnPressed.connect(self.search_cineking)
        self.ck_mode = QComboBox()
        self.ck_mode.addItems(["All", "Movies & TV", "Live Sports"])
        self.ck_search_btn = QPushButton("Search")
        self.ck_search_btn.clicked.connect(self.search_cineking)
        ck_search_row.addWidget(self.ck_query, 1)
        ck_search_row.addWidget(self.ck_mode)
        ck_search_row.addWidget(self.ck_search_btn)
        ck_layout.addLayout(ck_search_row)

        self.ck_list = QListWidget()
        self.ck_list.currentRowChanged.connect(self._on_ck_row_changed)
        self.ck_list.itemDoubleClicked.connect(lambda _: self._accept_selection())
        ck_layout.addWidget(self.ck_list, 1)

        ck_opts_row = QHBoxLayout()
        ck_opts_row.addWidget(QLabel("Player Engine:"))
        self.ck_provider = QComboBox()
        for pid, pname in STREAM_PROVIDERS:
            self.ck_provider.addItem(pname, pid)
        ck_opts_row.addWidget(self.ck_provider)
        ck_opts_row.addSpacing(10)
        ck_opts_row.addWidget(QLabel("Season:"))
        self.ck_season = QSpinBox()
        self.ck_season.setRange(1, 99)
        self.ck_season.setValue(1)
        self.ck_season.setEnabled(False)
        ck_opts_row.addWidget(self.ck_season)
        ck_opts_row.addWidget(QLabel("Episode:"))
        self.ck_episode = QSpinBox()
        self.ck_episode.setRange(1, 999)
        self.ck_episode.setValue(1)
        self.ck_episode.setEnabled(False)
        ck_opts_row.addWidget(self.ck_episode)
        ck_opts_row.addStretch(1)
        ck_layout.addLayout(ck_opts_row)

        ck_bottom = QHBoxLayout()
        self.ck_status = QLabel("Search Movies & TV or Live Sports, or paste a stream URL.")
        self.ck_status.setStyleSheet("color: #9e9eae; font-size: 11px;")
        self.ck_copy_btn = QPushButton("Copy Link")
        self.ck_copy_btn.clicked.connect(self._copy_cineking_link)
        ck_bottom.addWidget(self.ck_status, 1)
        ck_bottom.addWidget(self.ck_copy_btn)
        ck_layout.addLayout(ck_bottom)
        self.tabs.addTab(ck_tab, "Online Streams")

        if 0 <= initial_tab < self.tabs.count():
            self.tabs.setCurrentIndex(initial_tab)

        # Bottom Play / Cancel row
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch(1)
        play_btn = QPushButton("Play")
        play_btn.setObjectName("primaryBtn")
        play_btn.setMinimumWidth(96)
        play_btn.clicked.connect(self._accept_selection)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.setMinimumWidth(84)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(play_btn)
        btn_row.addWidget(cancel_btn)
        layout.addLayout(btn_row)

    def search_cineking(self) -> None:
        if self._ck_worker is not None and self._ck_worker.isRunning():
            return
        q = self.ck_query.text().strip()
        mode = self.ck_mode.currentText()
        if q.startswith("http://") or q.startswith("https://"):
            resolved = parse_cineking_url(q)
            if resolved:
                self.selected_sources = [resolved]
                self.accept()
            return
        self.ck_search_btn.setEnabled(False)
        self.ck_status.setText("Searching Online Streams...")
        self.ck_list.clear()
        _retire_ck_worker(self._ck_worker)
        self._ck_worker = _CineKingSearchWorker(self._cineking_service, q, mode)
        self._ck_worker.finished_ok.connect(self._on_ck_results)
        self._ck_worker.failed.connect(self._on_ck_error)
        self._ck_worker.start()

    def closeEvent(self, event) -> None:
        _retire_ck_worker(self._ck_worker)
        self._ck_worker = None
        super().closeEvent(event)

    def reject(self) -> None:
        _retire_ck_worker(self._ck_worker)
        self._ck_worker = None
        super().reject()

    def _on_ck_results(self, items: list) -> None:
        self.ck_search_btn.setEnabled(True)
        self._ck_results = items
        self.ck_list.clear()
        for item in items:
            self.ck_list.addItem(QListWidgetItem(f"{item.title}   —   {item.subtitle}"))
        self.ck_status.setText(f"Found {len(items)} result(s)." if items else "No matches found.")

    def _on_ck_error(self, err: str) -> None:
        self.ck_search_btn.setEnabled(True)
        self.ck_status.setText(f"Search error: {err}")

    def _on_ck_row_changed(self, row: int) -> None:
        is_tv = 0 <= row < len(self._ck_results) and self._ck_results[row].media_type == "tv"
        self.ck_season.setEnabled(is_tv)
        self.ck_episode.setEnabled(is_tv)

    def _copy_cineking_link(self) -> None:
        row = self.ck_list.currentRow()
        if 0 <= row < len(self._ck_results):
            item = self._ck_results[row]
            if item.media_type in ("movie", "tv"):
                provider = str(self.ck_provider.currentData() or "vidapi")
                link = get_embed_url(
                    item.media_type,
                    item.item_id,
                    season=self.ck_season.value(),
                    episode=self.ck_episode.value(),
                    provider=provider,
                )
            else:
                link = item.stream_url or item.web_url or ""
            if link:
                QApplication.clipboard().setText(link)
                self.ck_status.setText(f"Copied: {link}")

    def _add_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Select Media Files")
        for f in files:
            self.file_list.addItem(f)

    def _remove_selected_file(self) -> None:
        row = self.file_list.currentRow()
        if row >= 0:
            self.file_list.takeItem(row)

    def _browse_sub(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Subtitle File", "", "Subtitles (*.srt *.ass *.ssa *.vtt *.sub)"
        )
        if path:
            self.sub_path.setText(path)

    def _browse_disc(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Disc Drive or Folder")
        if folder:
            self.disc_device.setText(folder)

    def _accept_selection(self) -> None:
        tab = self.tabs.currentIndex()
        if tab == 0:
            self.selected_sources = [self.file_list.item(i).text() for i in range(self.file_list.count())]
            if self.sub_check.isChecked() and self.sub_path.text().strip():
                self.selected_subtitle = self.sub_path.text().strip()
        elif tab == 1:
            dev = self.disc_device.text().strip()
            scheme = "dvd" if self.disc_dvd.isChecked() else ("bluray" if self.disc_bd.isChecked() else "cdda")
            if dev:
                self.selected_sources = [f"{scheme}:///{dev}"]
        elif tab == 2:
            url = self.net_url.currentText().strip()
            if url:
                resolved = parse_cineking_url(url)
                self.selected_sources = [resolved or url]
        elif tab == 3:
            self.selected_sources = [str(self.cap_mode.currentData())]
        elif tab == 4:
            q = self.ck_query.text().strip()
            provider = str(self.ck_provider.currentData() or "vidapi")
            row = self.ck_list.currentRow()
            if 0 <= row < len(self._ck_results):
                item = self._ck_results[row]
                if item.media_type == "sport" and item.stream_url:
                    self.selected_sources = [item.stream_url]
                elif item.media_type in ("movie", "tv"):
                    self.selected_sources = [
                        get_embed_url(
                            item.media_type,
                            item.item_id,
                            season=self.ck_season.value(),
                            episode=self.ck_episode.value(),
                            provider=provider,
                        )
                    ]
                elif item.stream_url:
                    self.selected_sources = [item.stream_url]
            elif q.startswith("http://") or q.startswith("https://"):
                resolved = parse_cineking_url(q, provider=provider)
                if resolved:
                    self.selected_sources = [resolved]

        if self.selected_sources:
            self.accept()

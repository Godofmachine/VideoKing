"""Non-blocking Subtitle Downloader dialog powered by QThread workers."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .subtitle_service import (
    COMMON_LANGUAGES,
    SubtitleResult,
    SubtitleService,
    parse_media_query,
)


_RETIRED_WORKERS: list[QThread] = []


def _retire_worker(worker: Optional[QThread]) -> None:
    """Keep a reference to a running QThread until it finishes so GC never destroys it mid-run."""
    if worker is None:
        return
    try:
        worker.finished_ok.disconnect()
    except Exception:
        pass
    try:
        worker.failed.disconnect()
    except Exception:
        pass
    if worker.isRunning():
        _RETIRED_WORKERS.append(worker)
        worker.finished.connect(
            lambda w=worker: _RETIRED_WORKERS.remove(w) if w in _RETIRED_WORKERS else None
        )


class _SearchWorker(QThread):
    finished_ok = Signal(list, list)
    failed = Signal(str)

    def __init__(
        self,
        service: SubtitleService,
        query: str,
        language: str,
        video_path: Optional[str],
        api_key: str,
    ) -> None:
        super().__init__()
        self.service = service
        self.query = query
        self.language = language
        self.video_path = video_path
        self.api_key = api_key

    def run(self) -> None:
        try:
            results, warnings = self.service.search(
                query=self.query,
                language=self.language,
                video_path=self.video_path,
                api_key=self.api_key,
            )
            self.finished_ok.emit(results, warnings)
        except Exception as exc:
            self.failed.emit(str(exc))


class _DownloadWorker(QThread):
    finished_ok = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        service: SubtitleService,
        result: SubtitleResult,
        video_path: Optional[str],
        api_key: str,
    ) -> None:
        super().__init__()
        self.service = service
        self.result = result
        self.video_path = video_path
        self.api_key = api_key

    def run(self) -> None:
        try:
            path = self.service.download_subtitle(
                result=self.result,
                video_path=self.video_path,
                api_key=self.api_key,
            )
            self.finished_ok.emit(path)
        except Exception as exc:
            self.failed.emit(str(exc))


class SubtitleDialog(QDialog):
    """Dialog for searching and downloading subtitles without freezing the player."""

    subtitle_downloaded = Signal(str)

    def __init__(
        self,
        video_path: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Download Subtitles")
        self.resize(740, 460)
        self.video_path = video_path
        self.service = SubtitleService()
        self._results: list[SubtitleResult] = []
        self._search_worker: Optional[_SearchWorker] = None
        self._download_worker: Optional[_DownloadWorker] = None

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # Search bar row
        search_row = QHBoxLayout()
        self.query_input = QLineEdit()
        self.query_input.setPlaceholderText("Movie or show title (e.g. Inception 2010)")
        if video_path:
            self.query_input.setText(parse_media_query(video_path))
        self.query_input.returnPressed.connect(self.start_search)

        self.lang_combo = QComboBox()
        for code, label in COMMON_LANGUAGES:
            self.lang_combo.addItem(f"{label} ({code})", code)

        self.search_btn = QPushButton("Search")
        self.search_btn.clicked.connect(self.start_search)

        search_row.addWidget(self.query_input, 1)
        search_row.addWidget(self.lang_combo)
        search_row.addWidget(self.search_btn)
        layout.addLayout(search_row)

        # Results table
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Title / Release", "Language", "Source", "Match", "Downloads"]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.itemDoubleClicked.connect(lambda _: self.start_download())
        layout.addWidget(self.table, 1)

        # Status + Action row
        bottom_row = QHBoxLayout()
        self.status_label = QLabel("Enter a title and click Search.")
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumWidth(0)
        self.download_btn = QPushButton("Download & Load")
        self.download_btn.setEnabled(False)
        self.download_btn.clicked.connect(self.start_download)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)

        bottom_row.addWidget(self.status_label, 1)
        bottom_row.addWidget(self.download_btn)
        bottom_row.addWidget(close_btn)
        layout.addLayout(bottom_row)

        if self.query_input.text().strip():
            self.start_search()

    def start_search(self) -> None:
        if self._search_worker is not None and self._search_worker.isRunning():
            return
        query = self.query_input.text().strip()
        if not query and not self.video_path:
            self.status_label.setText("Please enter a movie or show title.")
            return

        self.search_btn.setEnabled(False)
        self.download_btn.setEnabled(False)
        self.status_label.setText("Searching subtitles in background...")
        self.table.setRowCount(0)

        lang = str(self.lang_combo.currentData())
        _retire_worker(self._search_worker)
        self._search_worker = _SearchWorker(
            self.service, query, lang, self.video_path, ""
        )
        self._search_worker.finished_ok.connect(self._on_search_ok)
        self._search_worker.failed.connect(self._on_search_failed)
        self._search_worker.start()

    def _on_search_ok(self, results: list, warnings: list) -> None:
        self.search_btn.setEnabled(True)
        self._results = results
        self.table.setRowCount(len(results))

        for row, item in enumerate(results):
            self.table.setItem(row, 0, QTableWidgetItem(item.title))
            self.table.setItem(row, 1, QTableWidgetItem(item.language))
            self.table.setItem(row, 2, QTableWidgetItem(item.source))
            match_text = "Exact Hash" if item.hash_match else "Title"
            self.table.setItem(row, 3, QTableWidgetItem(match_text))
            dl_item = QTableWidgetItem(str(item.downloads))
            dl_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row, 4, dl_item)

        if results:
            self.table.selectRow(0)
            self.download_btn.setEnabled(True)
            msg = f"Found {len(results)} subtitles."
        else:
            msg = "No subtitles found."

        if warnings:
            msg += " (" + "; ".join(warnings) + ")"
        self.status_label.setText(msg)

    def _on_search_failed(self, err: str) -> None:
        self.search_btn.setEnabled(True)
        self.status_label.setText(f"Search error: {err}")

    def start_download(self) -> None:
        if self._download_worker is not None and self._download_worker.isRunning():
            return
        row = self.table.currentRow()
        if row < 0 or row >= len(self._results):
            return

        chosen = self._results[row]
        self.download_btn.setEnabled(False)
        self.search_btn.setEnabled(False)
        self.status_label.setText(f"Downloading '{chosen.title}'...")

        _retire_worker(self._download_worker)
        self._download_worker = _DownloadWorker(
            self.service, chosen, self.video_path, ""
        )
        self._download_worker.finished_ok.connect(self._on_download_ok)
        self._download_worker.failed.connect(self._on_download_failed)
        self._download_worker.start()

    def _on_download_ok(self, path: str) -> None:
        self.download_btn.setEnabled(True)
        self.search_btn.setEnabled(True)
        self.status_label.setText(f"Loaded: {path}")
        self.subtitle_downloaded.emit(path)
        self.accept()

    def _on_download_failed(self, err: str) -> None:
        self.download_btn.setEnabled(True)
        self.search_btn.setEnabled(True)
        self.status_label.setText(f"Download failed: {err}")

    def closeEvent(self, event) -> None:
        _retire_worker(self._search_worker)
        _retire_worker(self._download_worker)
        self._search_worker = None
        self._download_worker = None
        super().closeEvent(event)

    def reject(self) -> None:
        _retire_worker(self._search_worker)
        _retire_worker(self._download_worker)
        self._search_worker = None
        self._download_worker = None
        super().reject()

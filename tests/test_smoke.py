"""Smoke tests for Floating VLC (engine, MainWindow, PiP toggle, and subtitle parser)."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from PySide6.QtWidgets import QApplication

from floating_vlc.effects_dialog import EffectsDialog
from floating_vlc.main_window import MainWindow
from floating_vlc.subtitle_service import SubtitleService, parse_media_query


class SmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def test_parse_media_query(self) -> None:
        cleaned = parse_media_query("Inception.2010.1080p.BluRay.x264.YIFY.mkv")
        self.assertEqual(cleaned, "Inception 2010")

    def test_main_window_and_pip_toggle(self) -> None:
        win = MainWindow()
        self.assertFalse(win._is_pip)
        win.enter_pip()
        self.assertTrue(win._is_pip)
        win.exit_pip()
        self.assertFalse(win._is_pip)
        dlg = EffectsDialog(win.engine, parent=win)
        self.assertEqual(len(dlg.band_sliders), 10)
        dlg.close()
        win.close()

    def test_subtitle_search_no_crash(self) -> None:
        svc = SubtitleService()
        results, warnings = svc.search(query="Inception 2010", language="en")
        self.assertIsInstance(results, list)
        self.assertIsInstance(warnings, list)


if __name__ == "__main__":
    unittest.main()

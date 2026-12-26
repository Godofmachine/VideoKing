"""Comprehensive feature test suite for Floating VLC."""

from __future__ import annotations

import io
import os
import struct
import sys
import tempfile
import time
import unittest
import wave
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

import videoking.subtitle_service as sub_svc
from videoking.effects_dialog import EffectsDialog
from videoking.main_window import MainWindow
from videoking.open_media_dialog import OpenMediaDialog
from videoking.subtitle_dialog import SubtitleDialog
from videoking.subtitle_service import (
    SubtitleResult,
    SubtitleService,
    compute_opensubtitles_hash,
    parse_media_query,
)
from videoking.vlc_engine import VLCEngine


def _create_test_wav(path: Path, duration_sec: float = 2.0) -> None:
    sample_rate = 8000
    n_frames = int(sample_rate * duration_sec)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * n_frames)


def _create_test_srt(path: Path) -> None:
    path.write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nTest subtitle line\n",
        encoding="utf-8",
    )


class FeatureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])
        cls.tmp_dir = tempfile.TemporaryDirectory()
        cls.tmp_path = Path(cls.tmp_dir.name)
        # Isolate config.json so tests never pollute user's Recent Media
        sub_svc.CONFIG_DIR = cls.tmp_path / "cfg"
        sub_svc.CONFIG_FILE = sub_svc.CONFIG_DIR / "config.json"
        cls.wav_path = cls.tmp_path / "Sample.Movie.2024.1080p.wav"
        cls.srt_path = cls.tmp_path / "Sample.Movie.2024.1080p.srt"
        _create_test_wav(cls.wav_path, duration_sec=3.0)
        _create_test_srt(cls.srt_path)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp_dir.cleanup()

    # --- 1. Engine & Playback ---

    def test_engine_playback_volume_rate_eq_video(self) -> None:
        engine = VLCEngine()
        try:
            engine.load_media(str(self.wav_path), auto_play=True)
            time.sleep(0.3)

            # Volume & Mute
            engine.set_volume(65)
            time.sleep(0.15)
            self.assertEqual(engine.get_volume(), 65)
            self.assertTrue(engine.toggle_mute())
            self.assertFalse(engine.toggle_mute())

            # Playback Rate
            engine.set_rate(1.5)
            self.assertAlmostEqual(engine.get_rate(), 1.5, places=1)
            engine.set_rate(1.0)

            # Seek & Pause/Stop
            engine.seek_ms(500)
            engine.seek_relative_ms(200)
            engine.pause()
            engine.stop()

            # 10-band Equalizer
            presets = engine.get_eq_presets()
            freqs = engine.get_eq_band_frequencies()
            self.assertGreater(len(presets), 0)
            self.assertEqual(len(freqs), 10)
            engine.apply_eq_preset(0)
            preamp, amps = engine.get_eq_bands()
            self.assertEqual(len(amps), 10)
            engine.set_eq_values(True, 3.0, [1.5] * 10)
            engine.set_eq_values(False, 0.0, [0.0] * 10)

            # Video adjustments, aspect ratio, rotation & subtitle style
            engine.set_video_adjust(True, 1.1, 1.2, 1.0)
            engine.set_video_adjust(False)
            engine.set_aspect_ratio("16:9")
            engine.set_aspect_ratio(None)
            engine.set_rotation("90")
            engine.set_rotation(None)
            engine.set_subtitle_style(36, 20, 0xFFFF00)
        finally:
            engine.release()

    # --- 2. Subtitle Hashing, Parsing, Zip Extraction & Loading ---

    def test_subtitle_hash_and_query_parser(self) -> None:
        big_file = self.tmp_path / "dummy_movie.mkv"
        big_file.write_bytes(b"A" * (65536 * 3))
        h = compute_opensubtitles_hash(str(big_file))
        self.assertIsNotNone(h)
        self.assertEqual(len(h), 16)

        self.assertEqual(
            parse_media_query("Supernatural.S01E12.Faith.1080p.x265.10bit.Joy.mkv"),
            "Supernatural S01E12 Faith Joy",
        )

    def test_subtitle_zip_download_and_save_next_to_video(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("movie.srt", "1\n00:00:00,000 --> 00:00:01,000\nHello\n")

        mock_resp = MagicMock()
        mock_resp.content = buf.getvalue()
        mock_resp.raise_for_status = MagicMock()

        svc = SubtitleService()
        result = SubtitleResult(
            title="Sample Movie",
            language="en",
            source="Podnapisi",
            download_id="https://example.com/sub/1/download",
        )
        with patch.object(svc.session, "get", return_value=mock_resp):
            saved_path = svc.download_subtitle(result, str(self.wav_path))

        saved = Path(saved_path)
        self.assertTrue(saved.exists())
        self.assertEqual(saved.parent, self.wav_path.parent)
        self.assertIn("Hello", saved.read_text(encoding="utf-8"))

    def test_autosync_recovers_known_offset(self) -> None:
        from videoking.autosync_service import (
            compute_silero_vad_weights,
            compute_speech_weights,
            find_best_offset_ms,
        )

        # Build 16s of 16kHz PCM with 4 clear "speech" bursts
        sr = 16000
        samples = bytearray(sr * 16 * 2)
        speech_intervals_ms = [(2000, 3500), (5000, 6500), (8500, 10000), (12000, 13500)]
        for s_ms, e_ms in speech_intervals_ms:
            s_idx = (s_ms * sr) // 1000
            e_idx = (e_ms * sr) // 1000
            for i in range(s_idx, e_idx):
                val = 4000 if (i % 20) < 10 else -4000
                struct.pack_into("<h", samples, i * 2, val)

        weights = compute_speech_weights(bytes(samples), sample_rate=sr)
        # Shift SRT cues 2400 ms early -> auto-sync must recommend +2400 ms
        shifted_cues = [(s - 2400, e - 2400) for s, e in speech_intervals_ms]
        offset_ms, conf = find_best_offset_ms(weights, shifted_cues, window_start_ms=0)
        self.assertLessEqual(abs(offset_ms - 2400), 80)
        self.assertGreater(conf, 1.5)

        # Verify Silero VAD ONNX inference runs cleanly
        vad_weights, frame_ms = compute_silero_vad_weights(bytes(samples), sample_rate=sr)
        self.assertIn(frame_ms, (20, 32))
        self.assertGreater(len(vad_weights), 100)

        # Case 2: Already in sync -> must return 0 ms (not hallucinate an offset)
        sync_offset, sync_conf = find_best_offset_ms(weights, speech_intervals_ms, window_start_ms=0)
        self.assertEqual(sync_offset, 0)
        self.assertGreater(sync_conf, 1.5)

        # Case 3: Subtitles 3200 ms late -> must recover -3200 ms
        late_cues = [(s + 3200, e + 3200) for s, e in speech_intervals_ms]
        late_offset, late_conf = find_best_offset_ms(weights, late_cues, window_start_ms=0)
        self.assertLessEqual(abs(late_offset - (-3200)), 80)
        self.assertGreater(late_conf, 1.5)

        # Case 4: Silence / no speech -> low confidence, must not hallucinate
        silent_weights = [-0.35] * len(weights)
        _, silent_conf = find_best_offset_ms(silent_weights, shifted_cues, window_start_ms=0)
        self.assertLess(silent_conf, 1.2)

    def test_autosync_end_to_end_with_wav_and_srt(self) -> None:
        import math
        from videoking.autosync_service import auto_sync_subtitles

        # Build a 20s WAV with speech-band (220Hz + 440Hz + 880Hz) bursts
        sr = 16000
        n_frames = sr * 20
        bursts = [(2000, 3800), (6000, 7800), (10000, 11800), (14500, 16500)]
        pcm = bytearray(n_frames * 2)
        for i in range(n_frames):
            t_ms = (i * 1000) / sr
            in_burst = any(s <= t_ms <= e for s, e in bursts)
            if in_burst:
                t = i / sr
                val = int(
                    3500 * math.sin(2 * math.pi * 220 * t)
                    + 2500 * math.sin(2 * math.pi * 520 * t)
                    + 1500 * math.sin(2 * math.pi * 1100 * t)
                )
                struct.pack_into("<h", pcm, i * 2, max(-32767, min(32767, val)))

        wav_file = self.tmp_path / "autosync_e2e.wav"
        with wave.open(str(wav_file), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(bytes(pcm))

        # Write SRT shifted 1800ms early and test full ffmpeg extraction + alignment
        srt_file = self.tmp_path / "autosync_e2e.srt"
        lines = []
        for idx, (s, e) in enumerate(bursts, 1):
            s0 = max(0, s - 1800)
            e0 = max(100, e - 1800)
            lines.append(f"{idx}\n00:00:{s0//1000:02d},{s0%1000:03d} --> 00:00:{e0//1000:02d},{e0%1000:03d}\nLine {idx}\n")
        srt_file.write_text("\n".join(lines), encoding="utf-8")

        from videoking.autosync_service import (
            compute_speech_weights,
            extract_pcm_window,
            find_best_offset_ms,
            parse_srt_cues,
        )

        pcm_out = extract_pcm_window(str(wav_file), start_sec=0.0, duration_sec=20.0)
        cues = parse_srt_cues(str(srt_file))
        w = compute_speech_weights(pcm_out, sample_rate=16000)
        offset_ms, conf = find_best_offset_ms(w, cues, window_start_ms=0)
        self.assertLessEqual(abs(offset_ms - 1800), 120)
        self.assertGreater(conf, 1.2)

        # Also verify already-synced SRT returns 0 ms
        aligned_cues = list(bursts)
        zero_off, _ = find_best_offset_ms(w, aligned_cues, window_start_ms=0)
        self.assertEqual(zero_off, 0)

    # --- 3. MainWindow UI, Menus, Playlist, Effects, Subtitles & PiP ---

    def test_main_window_all_features(self) -> None:
        win = MainWindow()
        win.show()
        try:
            # All 8 top-level menus present
            titles = [act.text().replace("&", "") for act in win.menuBar().actions()]
            self.assertEqual(
                titles,
                ["Media", "Playback", "Audio", "Video", "Subtitle", "Tools", "View", "Help"],
            )

            # Dynamic Audio & Subtitle menus populate cleanly
            win._populate_audio_menu()
            win._populate_subtitle_menu()

            # Playlist add / play / next / prev / toggle / clear
            win._add_to_playlist(str(self.wav_path))
            win._add_to_playlist(str(self.wav_path))
            win._play_playlist_index(0)
            self.assertEqual(win._playlist_index, 0)
            win.play_next()
            self.assertEqual(win._playlist_index, 1)
            win.play_previous()
            self.assertEqual(win._playlist_index, 0)

            win.toggle_playlist()
            self.assertTrue(win.playlist_panel.isVisible())
            win.toggle_playlist()
            self.assertFalse(win.playlist_panel.isVisible())

            # Subtitle loading & delay
            win._load_subtitle_file(str(self.srt_path))
            win._adjust_sub_delay(500)
            win._adjust_sub_delay(0, reset=True)

            # Remaining/Total time toggle
            before_rem = win._show_remaining_time
            win._toggle_remaining_time()
            self.assertNotEqual(win._show_remaining_time, before_rem)

            # Volume ramp (up to 125% extra volume) & Mute & OSD
            win._on_volume_changed(120)
            self.assertEqual(win.engine.get_volume(), 120)
            win._on_video_wheel(-60)
            self.assertEqual(win.engine.get_volume(), 115)
            win._on_invert_wheel_toggled(True)
            win._on_video_wheel(-60)
            self.assertEqual(win.engine.get_volume(), 120)
            win._on_invert_wheel_toggled(False)
            win.toggle_mute()
            win.toggle_mute()
            win.cycle_aspect_ratio()
            win.cycle_crop()
            win.show_osd("Volume: 120%")
            win.toggle_ab_loop()
            win.frame_step()
            win._set_rotation("90", "Rotate 90°")
            win._set_rotation(None, "Normal")

            # Resume Playback banner on recent file with saved position
            win._saved_positions[str(self.wav_path)] = 1500
            # Simulate >5s saved position
            win._saved_positions[str(self.wav_path)] = 12000
            win._play_playlist_index(0)
            self.assertTrue(win.resume_banner.isVisible())
            win._continue_playback()
            self.assertFalse(win.resume_banner.isVisible())

            # EffectsDialog: 10-band EQ & Video sliders
            dlg = EffectsDialog(win.engine, parent=win)
            self.assertEqual(len(dlg.band_sliders), 10)
            dlg.eq_enable.setChecked(True)
            dlg._on_preset_selected(0)
            dlg.band_sliders[0].setValue(50)
            dlg.vid_enable.setChecked(True)
            dlg.brightness.setValue(120)
            dlg.close()

            # SubtitleDialog & OpenMediaDialog instantiation
            sub_dlg = SubtitleDialog(video_path=str(self.wav_path), parent=win)
            sub_dlg.close()
            om_dlg = OpenMediaDialog(initial_tab=4, parent=win)
            self.assertEqual(om_dlg.tabs.currentIndex(), 4)
            om_dlg.close()

            # Floating PiP + Overlay sync + Exit PiP
            win.enter_pip()
            self.assertTrue(win._is_pip)
            self.assertTrue(win.pip_window.isVisible())
            self.assertEqual(win.video_stack.currentIndex(), 2)
            self.assertIs(win.video_surface.parentWidget(), win.pip_window)
            ov = win.pip_window.overlay
            ov.sync_state(1000, 3000, True, False)
            self.assertFalse(ov.play_btn.icon().isNull())
            self.assertFalse(ov.mute_btn.icon().isNull())
            self.assertFalse(ov.expand_btn.icon().isNull())
            self.assertFalse(ov.close_btn.icon().isNull())
            self.assertEqual(ov.play_btn.focusPolicy(), Qt.FocusPolicy.NoFocus)
            self.assertEqual(ov.seek_slider.focusPolicy(), Qt.FocusPolicy.NoFocus)
            win.exit_pip()
            self.assertFalse(win._is_pip)
            self.assertIs(win.video_surface.parentWidget(), win.video_container)

            # Status Bar stays hidden on resize and fullscreen toggle when disabled
            win._status_bar_act.setChecked(False)
            QApplication.processEvents()
            self.assertFalse(win.statusBar().isVisible())
            win.resize(900, 620)
            QApplication.processEvents()
            self.assertFalse(win.statusBar().isVisible())

            # Maximized -> Fullscreen -> Exit Fullscreen restores Maximized
            win.showMaximized()
            QApplication.processEvents()
            win.toggle_fullscreen()
            QApplication.processEvents()
            self.assertTrue(win.isFullScreen())
            win.toggle_fullscreen()
            QApplication.processEvents()
            self.assertFalse(win.isFullScreen())
            self.assertTrue(win.isMaximized())
            self.assertFalse(win.statusBar().isVisible())

            # Advanced Controls expands controls_bar height cleanly
            win._adv_ctrl_act.setChecked(True)
            QApplication.processEvents()
            self.assertGreater(win.controls_bar.maximumHeight(), 46)
            win._adv_ctrl_act.setChecked(False)
            QApplication.processEvents()
            self.assertEqual(win.controls_bar.maximumHeight(), 46)

            # Always on top & Clear playlist
            win.set_always_on_top(True)
            win.set_always_on_top(False)
            win.clear_playlist()
            self.assertEqual(len(win._playlist), 0)
            self.assertFalse(hasattr(win, "snapshot_btn"))
            self.assertEqual(win.speed_label.text(), "Speed:")
        finally:
            win.close()

    def test_updater_version_and_github_check(self) -> None:
        from videoking.updater import (
            UpdateDialog,
            UpdateInfo,
            check_for_updates,
            get_update_manager,
            is_newer_version,
            parse_version,
        )

        self.assertEqual(parse_version("v0.2.1"), (0, 2, 1))
        self.assertTrue(is_newer_version("v0.2.0", "0.1.0"))
        self.assertFalse(is_newer_version("0.1.0", "0.1.0"))

        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {
            "tag_name": "v0.2.0",
            "body": "PiP & OTA update support",
            "html_url": "https://github.com/Blueking/VideoKing/releases/tag/v0.2.0",
            "assets": [
                {
                    "name": "VideoKingSetup.exe",
                    "browser_download_url": "https://example.com/VideoKingSetup.exe",
                }
            ],
        }
        with (
            patch("floating_vlc.updater.requests.get", return_value=fake_resp)
            if False
            else patch("videoking.updater.requests.get", return_value=fake_resp),
            patch("videoking.updater.sys.platform", "win32"),
        ):
            info = check_for_updates("Godofmachine/VideoKing", current_version="0.1.0")
        self.assertTrue(info.has_update)
        self.assertEqual(info.latest_version, "0.2.0")
        self.assertEqual(info.download_url, "https://example.com/VideoKingSetup.exe")

        # UpdateDialog preserves ongoing background download state across close/reopen
        mgr = get_update_manager()
        mgr.state = "downloading"
        mgr.info = info
        mgr.progress = 42
        mgr.status_text = "Downloading VideoKing 0.2.0 in background..."
        dlg1 = UpdateDialog()
        self.assertEqual(dlg1.progress_bar.value(), 42)
        self.assertFalse(dlg1.install_btn.isEnabled())
        dlg1.close()

        mgr._on_dl_progress(77)
        dlg2 = UpdateDialog()
        self.assertEqual(dlg2.progress_bar.value(), 77)
        self.assertIn("background", dlg2.status_label.text())
        dlg2.close()
        mgr.state = "idle"
        mgr.info = None
        mgr.progress = 0

    def test_cineking_embed_and_stream_resolution(self) -> None:
        from videoking.cineking_service import (
            get_embed_url,
            is_web_embed_url,
            parse_cineking_url,
        )

        movie_url = get_embed_url("movie", "550", provider="vidapi")
        self.assertEqual(movie_url, "https://vaplayer.ru/embed/movie/550")
        self.assertTrue(is_web_embed_url(movie_url))

        tv_url = get_embed_url("tv", "1399", season=2, episode=5, provider="multiembed")
        self.assertEqual(tv_url, "https://multiembed.mov/?video_id=1399&tmdb=1&s=2&e=5")
        self.assertTrue(is_web_embed_url(tv_url))

        resolved = parse_cineking_url("https://cine-king.vercel.app/watch/tv/1399?s=2&e=5")
        self.assertEqual(resolved, "https://vaplayer.ru/embed/tv/1399/2/5")

        hls = "https://example.com/live/stream.m3u8"
        self.assertEqual(parse_cineking_url(hls), hls)
        self.assertFalse(is_web_embed_url(hls))

    def test_settings_persisted_across_restart(self) -> None:
        tmp_cfg_dir = self.tmp_path / "cfg"
        tmp_cfg_file = tmp_cfg_dir / "config.json"
        with (
            patch.object(sub_svc, "CONFIG_DIR", tmp_cfg_dir),
            patch.object(sub_svc, "CONFIG_FILE", tmp_cfg_file),
        ):
            win1 = MainWindow()
            try:
                win1._status_bar_act.setChecked(False)
                win1._on_volume_changed(55)
                win1._adv_ctrl_act.setChecked(True)
            finally:
                win1.close()

            win2 = MainWindow()
            try:
                self.assertFalse(win2._status_bar_act.isChecked())
                self.assertEqual(win2.engine.get_volume(), 55)
                self.assertTrue(win2._adv_ctrl_act.isChecked())
            finally:
                win2.close()

    def test_os_asset_selection_welcome_and_view_update_badge(self) -> None:
        from videoking.updater import (
            UpdateInfo,
            WelcomeDialog,
            get_auto_download_updates,
            get_update_manager,
            select_asset_for_platform,
        )

        assets = [
            {"name": "VideoKingSetup.exe", "browser_download_url": "https://ex/win.exe"},
            {"name": "VideoKing-linux-x86_64.tar.gz", "browser_download_url": "https://ex/linux.tar.gz"},
            {"name": "VideoKing-macos.tar.gz", "browser_download_url": "https://ex/mac.tar.gz"},
        ]
        self.assertEqual(select_asset_for_platform(assets, "win32"), "https://ex/win.exe")
        self.assertEqual(select_asset_for_platform(assets, "linux"), "https://ex/linux.tar.gz")
        self.assertEqual(select_asset_for_platform(assets, "darwin"), "https://ex/mac.tar.gz")

        tmp_cfg_dir = self.tmp_path / "cfg_welcome"
        tmp_cfg_file = tmp_cfg_dir / "config.json"
        with (
            patch.object(sub_svc, "CONFIG_DIR", tmp_cfg_dir),
            patch.object(sub_svc, "CONFIG_FILE", tmp_cfg_file),
        ):
            dlg = WelcomeDialog(is_first_run=True)
            dlg.auto_dl_check.setChecked(True)
            dlg.accept()
            self.assertTrue(get_auto_download_updates())

            win = MainWindow()
            try:
                mgr = get_update_manager()
                mgr.info = UpdateInfo("0.1.0", "0.2.0", True, "https://ex/win.exe", "New!", "")
                mgr.state = "ready"
                win._on_bg_update_state()
                self.assertIn("●", win.view_menu.title())
                self.assertTrue(win._restart_update_act.isVisible())
                self.assertIn("0.2.0", win._restart_update_act.text())
                mgr.state = "idle"
                mgr.info = None
                if mgr._check_worker and mgr._check_worker.isRunning():
                    mgr._check_worker.wait(2000)
            finally:
                win.close()

    def test_hot_patch_check_and_apply(self) -> None:
        import hashlib
        import zipfile
        from unittest.mock import MagicMock, patch
        from videoking.updater import (
            HotPatchInfo,
            apply_hot_patch_zip,
            check_for_hot_patch,
            get_installed_patch_id,
        )

        patch_root = self.tmp_path / "app_patch"
        zip_path = self.tmp_path / "test_patch.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("videoking/__init__.py", '__version__ = "0.1.0"\n')
            zf.writestr("videoking/app.py", "def main():\n    return 0\n")
        digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()

        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.raise_for_status.return_value = None
        fake_resp.json.return_value = {
            "target_version": "0.1.0",
            "patch_id": 2,
            "sha256": digest,
            "url": "https://example.com/patch.zip",
            "notes": "Hotfix",
        }
        with patch("videoking.updater.requests.get", return_value=fake_resp):
            info = check_for_hot_patch("0.1.0", patch_root=patch_root)
            self.assertIsNotNone(info)
            self.assertEqual(info.patch_id, 2)

        # Bad SHA-256 must fail
        bad_info = HotPatchInfo("0.1.0", 2, "0" * 64, "https://example.com/patch.zip")
        with self.assertRaises(RuntimeError):
            apply_hot_patch_zip(zip_path, bad_info, patch_root=patch_root)

        # Valid SHA-256 extracts and records patch_id
        apply_hot_patch_zip(zip_path, info, patch_root=patch_root)
        self.assertTrue((patch_root / "videoking" / "app.py").is_file())
        self.assertEqual(get_installed_patch_id("0.1.0", patch_root=patch_root), 2)

        # Same or lower patch_id is skipped
        with patch("videoking.updater.requests.get", return_value=fake_resp):
            self.assertIsNone(check_for_hot_patch("0.1.0", patch_root=patch_root))

    def test_xspf_and_m3u_playlist_parsing(self) -> None:
        xspf = self.tmp_path / "sample.xspf"
        xspf.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<playlist version="1" xmlns="http://xspf.org/ns/0/">\n'
            "  <trackList>\n"
            f"    <track><location>{self.wav_path.as_uri()}</location><title>First Track</title></track>\n"
            "    <track><location>https://example.com/stream.m3u8</location></track>\n"
            "  </trackList>\n"
            "</playlist>\n",
            encoding="utf-8",
        )
        parsed = MainWindow._parse_playlist_file(xspf)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0][1], "First Track")
        self.assertTrue(parsed[0][0].endswith(self.wav_path.name))
        self.assertEqual(parsed[1][0], "https://example.com/stream.m3u8")


if __name__ == "__main__":
    unittest.main()

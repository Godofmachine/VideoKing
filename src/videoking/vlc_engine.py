"""LibVLC wrapper that loads the bundled 64-bit runtime and exposes playback controls."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional


def _find_libvlc_dir() -> Path:
    """Locate vendor/libvlc in both dev mode and PyInstaller frozen builds."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "vendor" / "libvlc"
    return Path(__file__).resolve().parent.parent.parent / "vendor" / "libvlc"


LIBVLC_DIR = _find_libvlc_dir()


def _find_bundled_libvlc_file() -> Optional[Path]:
    """Return the bundled libvlc shared library path for the current OS, if present."""
    if not LIBVLC_DIR.is_dir():
        return None
    if sys.platform == "win32":
        candidates = ["libvlc.dll"]
    elif sys.platform == "darwin":
        candidates = ["libvlc.dylib", "libvlc.5.dylib"]
    else:
        candidates = ["libvlc.so", "libvlc.so.5"]
    for name in candidates:
        p = LIBVLC_DIR / name
        if p.exists():
            return p
    return None


def _configure_libvlc_env() -> None:
    """Point python-vlc to our bundled LibVLC runtime before importing vlc."""
    lib_file = _find_bundled_libvlc_file()
    if lib_file is not None:
        plugins_path = str(LIBVLC_DIR / "plugins")
        os.environ.setdefault("PYTHON_VLC_LIB_PATH", str(lib_file))
        os.environ.setdefault("VLC_PLUGIN_PATH", plugins_path)
        # Required on Python 3.8+ on Windows so dependent DLLs (libvlccore.dll) resolve
        if hasattr(os, "add_dll_directory"):
            os.add_dll_directory(str(LIBVLC_DIR))


_configure_libvlc_env()

import vlc  # noqa: E402  (must import after configuring DLL paths)


class VLCEngine:
    """High-level wrapper around vlc.Instance and vlc.MediaPlayer."""

    def __init__(self) -> None:
        self._current_source: Optional[str] = None
        self._saved_volume: int = 80
        self._is_muted: bool = False
        self._equalizer: Optional[vlc.AudioEqualizer] = None
        self._bound_hwnd: Optional[int] = None
        self._rotate_type: Optional[str] = None
        self._sub_font_size: int = 0  # 0 = VLC default
        self._sub_margin: int = 10
        self._sub_color: int = 0xFFFFFF
        self._recording_path: Optional[str] = None
        self._visualization: Optional[str] = None
        self._seeked_while_paused: bool = False
        self._paused_seek_pos_ms: int = 0

        self.instance: vlc.Instance = self._create_instance()
        self.player: vlc.MediaPlayer = self._create_player(self.instance)

    def _create_instance(self) -> vlc.Instance:
        base_args = [
            "--no-video-title-show",
            "--quiet",
        ]
        extra_args = [f"--sub-margin={self._sub_margin}"]
        if self._sub_color != 0xFFFFFF:
            extra_args.append(f"--freetype-color={self._sub_color}")
        if self._sub_font_size > 0:
            extra_args.append(f"--freetype-fontsize={self._sub_font_size}")

        for args in (base_args + extra_args, base_args, []):
            try:
                inst = vlc.Instance(*args)
                if inst is not None:
                    return inst
            except Exception:
                continue
        raise RuntimeError("Failed to initialize LibVLC instance.")

    def _create_player(self, inst: vlc.Instance) -> vlc.MediaPlayer:
        player = inst.media_player_new()
        player.video_set_mouse_input(False)
        player.video_set_key_input(False)
        player.audio_set_volume(self._saved_volume)
        player.audio_set_mute(self._is_muted)
        if self._bound_hwnd is not None:
            self._bind_window_to_player(player, self._bound_hwnd)
        return player

    @staticmethod
    def _bind_window_to_player(player: vlc.MediaPlayer, win_id: int) -> None:
        if sys.platform.startswith("linux"):
            player.set_xwindow(win_id)
        elif sys.platform == "darwin":
            player.set_nsobject(win_id)
        else:
            player.set_hwnd(win_id)

    @property
    def current_source(self) -> Optional[str]:
        return self._current_source

    def bind_hwnd(self, win_id: int) -> None:
        """Attach LibVLC video rendering to a Qt widget's native window handle."""
        self._bound_hwnd = win_id
        self._bind_window_to_player(self.player, win_id)

    def load_media(
        self,
        source: str,
        auto_play: bool = True,
        sout_option: Optional[str] = None,
        start_ms: int = 0,
    ) -> None:
        """Load a local file path or network URL."""
        self._current_source = source
        is_disc = source.strip().lower().startswith(("dvd://", "bluray://"))
        self.player.video_set_mouse_input(is_disc)
        self.player.video_set_key_input(is_disc)
        media = self.instance.media_new(source)
        if self._rotate_type:
            media.add_option(":video-filter=transform")
            media.add_option(f":transform-type={self._rotate_type}")
        if sout_option:
            media.add_option(sout_option)
        if start_ms > 0:
            media.add_option(f":start-time={start_ms / 1000.0:.3f}")
        self._seeked_while_paused = False
        self.player.set_media(media)
        self.player.audio_set_volume(self._saved_volume)
        self.player.audio_set_mute(self._is_muted)
        if auto_play:
            self.player.play()

    def play(self) -> None:
        self.player.play()

    def pause(self) -> None:
        self.player.set_pause(1)

    def reload_at_ms(self, pos_ms: int, auto_play: bool = True) -> None:
        """Recreate LibVLC media/vout cleanly (e.g. after hibernation or Error) at pos_ms."""
        if not self._current_source:
            return
        src = self._current_source
        self.player.stop()
        if self._bound_hwnd is not None:
            self._bind_window_to_player(self.player, self._bound_hwnd)
        self.load_media(src, auto_play=auto_play, start_ms=max(0, int(pos_ms)))

    def consume_paused_seek_resync(self) -> Optional[int]:
        """Return target ms if a paused seek needs a post-play keyframe nudge, else None."""
        if not self._seeked_while_paused:
            return None
        self._seeked_while_paused = False
        return self._paused_seek_pos_ms

    def toggle_play(self) -> None:
        if self.player.is_playing():
            self.player.pause()
        else:
            state = self.get_state()
            if self._current_source and state in (
                vlc.State.Error,
                vlc.State.Ended,
                vlc.State.Stopped,
            ):
                self.reload_at_ms(self.get_time_ms(), auto_play=True)
            else:
                self.player.play()

    def next_frame(self) -> None:
        self.player.next_frame()

    def stop(self) -> None:
        self.player.stop()

    def is_playing(self) -> bool:
        return bool(self.player.is_playing())

    def get_state(self) -> vlc.State:
        return self.player.get_state()

    def get_time_ms(self) -> int:
        return max(0, int(self.player.get_time()))

    def get_length_ms(self) -> int:
        return max(0, int(self.player.get_length()))

    def seek_ms(self, ms: int) -> None:
        length = self.get_length_ms()
        if length > 0:
            clamped = max(0, min(ms, length))
            if not self.is_playing():
                self._seeked_while_paused = True
                self._paused_seek_pos_ms = clamped
            self.player.set_time(clamped)

    def seek_relative_ms(self, delta_ms: int) -> None:
        self.seek_ms(self.get_time_ms() + delta_ms)

    def get_volume(self) -> int:
        return self._saved_volume

    def set_volume(self, volume: int) -> None:
        clamped = max(0, min(200, int(volume)))
        self._saved_volume = clamped
        self.player.audio_set_volume(clamped)

    def is_muted(self) -> bool:
        return self._is_muted

    def toggle_mute(self) -> bool:
        self._is_muted = not self._is_muted
        self.player.audio_set_mute(self._is_muted)
        return self._is_muted

    def get_rate(self) -> float:
        return float(self.player.get_rate())

    def set_rate(self, rate: float) -> None:
        self.player.set_rate(float(rate))

    # --- Audio & Subtitle Tracks ---

    def get_audio_tracks(self) -> list[tuple[int, str]]:
        desc = self.player.audio_get_track_description()
        return self._decode_track_descriptions(desc)

    def get_current_audio_track(self) -> int:
        return int(self.player.audio_get_track())

    def set_audio_track(self, track_id: int) -> None:
        self.player.audio_set_track(track_id)

    def cycle_audio_track(self) -> Optional[str]:
        """Cycle through available audio tracks."""
        tracks = self.get_audio_tracks()
        if not tracks:
            return None
        current = self.get_current_audio_track()
        ids = [tid for tid, _ in tracks]
        if current not in ids:
            next_id, next_name = tracks[0]
        else:
            idx = (ids.index(current) + 1) % len(tracks)
            next_id, next_name = tracks[idx]
        self.set_audio_track(next_id)
        return next_name

    def get_subtitle_tracks(self) -> list[tuple[int, str]]:
        desc = self.player.video_get_spu_description()
        return self._decode_track_descriptions(desc)

    def get_current_subtitle_track(self) -> int:
        return int(self.player.video_get_spu())

    def set_subtitle_track(self, track_id: int) -> None:
        self.player.video_set_spu(track_id)

    def cycle_subtitle_track(self) -> Optional[str]:
        """Cycle through available subtitle tracks (including Disable = -1)."""
        tracks = self.get_subtitle_tracks()
        if not tracks:
            return None
        current = self.get_current_subtitle_track()
        ids = [tid for tid, _ in tracks]
        if current not in ids:
            next_id, next_name = tracks[0]
        else:
            idx = (ids.index(current) + 1) % len(tracks)
            next_id, next_name = tracks[idx]
        self.set_subtitle_track(next_id)
        return next_name

    def add_subtitle_file(self, subtitle_path: str) -> bool:
        """Attach an external .srt / .ass / .vtt subtitle file to the active video."""
        uri = Path(subtitle_path).resolve().as_uri()
        # MediaSlaveType.subtitle == 0
        result = self.player.add_slave(vlc.MediaSlaveType.subtitle, uri, True)
        return result == 0

    def get_subtitle_delay_ms(self) -> int:
        # LibVLC stores SPU delay in microseconds
        return int(self.player.video_get_spu_delay() // 1000)

    def set_subtitle_delay_ms(self, delay_ms: int) -> None:
        self.player.video_set_spu_delay(int(delay_ms) * 1000)

    def get_audio_delay_ms(self) -> int:
        return int(self.player.audio_get_delay() // 1000)

    def set_audio_delay_ms(self, delay_ms: int) -> None:
        self.player.audio_set_delay(int(delay_ms) * 1000)

    def set_stereo_mode(self, channel: int) -> None:
        self.player.audio_set_channel(channel)

    def get_video_tracks(self) -> list[tuple[int, str]]:
        desc = self.player.video_get_track_description()
        return self._decode_track_descriptions(desc)

    def get_current_video_track(self) -> int:
        return int(self.player.video_get_track())

    def set_video_track(self, track_id: int) -> None:
        self.player.video_set_track(track_id)

    def set_video_scale(self, scale: float) -> None:
        self.player.video_set_scale(float(scale))

    def get_video_size(self) -> tuple[int, int]:
        try:
            w, h = self.player.video_get_size(0)
            return int(w), int(h)
        except Exception:
            return 0, 0

    def set_deinterlace(self, mode: Optional[str]) -> None:
        self.player.video_set_deinterlace(mode.encode("utf-8") if mode else None)

    def set_rotation(self, rotate_type: Optional[str]) -> None:
        """Rotate/flip video ('90', '180', '270', 'hflip', 'vflip', or None)."""
        self._rotate_type = rotate_type
        if self._current_source:
            pos = self.get_time_ms()
            was_playing = self.is_playing()
            self.load_media(self._current_source, auto_play=was_playing)
            if pos > 0:
                self.player.set_time(pos)

    def set_subtitle_style(self, font_size: int, margin: int, color_int: int) -> None:
        """Update subtitle font size, bottom margin, and color, hot-reloading LibVLC."""
        self._sub_font_size = max(0, int(font_size))
        self._sub_margin = max(0, int(margin))
        self._sub_color = int(color_int)

        pos = self.get_time_ms()
        was_playing = self.is_playing()
        src = self._current_source

        self.player.stop()
        self.player.release()
        self.instance.release()

        self.instance = self._create_instance()
        self.player = self._create_player(self.instance)
        if src:
            self.load_media(src, auto_play=was_playing)
            if pos > 0:
                self.player.set_time(pos)

    def toggle_recording(self, output_dir: str) -> tuple[bool, Optional[str]]:
        """Start or stop recording the active media to an MP4 file."""
        if not self._current_source:
            return False, None
        pos = self.get_time_ms()
        if self._recording_path is None:
            out_dir = Path(output_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            stem = Path(self._current_source).stem if "://" not in self._current_source else "stream"
            dest = str(out_dir / f"{stem}_recorded.mp4")
            self._recording_path = dest
            sout = f":sout=#duplicate{{dst=display,dst=std{{access=file,mux=mp4,dst={dest}}}}}"
            self.load_media(self._current_source, auto_play=True, sout_option=sout)
            if pos > 0:
                self.player.set_time(pos)
            return True, dest
        else:
            finished_path = self._recording_path
            self._recording_path = None
            was_playing = self.is_playing()
            self.load_media(self._current_source, auto_play=was_playing)
            if pos > 0:
                self.player.set_time(pos)
            return False, finished_path

    def start_convert(self, source: str, dest_mp4: str) -> vlc.MediaPlayer:
        """Start background transcode/remux of `source` to `dest_mp4`."""
        media = self.instance.media_new(source)
        media.add_option(f":sout=#transcode{{vcodec=h264,acodec=mp4a}}:std{{access=file,mux=mp4,dst={dest_mp4}}}")
        converter = self.instance.media_player_new()
        converter.set_media(media)
        converter.play()
        return converter

    def get_chapter_count(self) -> int:
        return max(0, int(self.player.get_chapter_count()))

    def get_chapter(self) -> int:
        return int(self.player.get_chapter())

    def set_chapter(self, chapter: int) -> None:
        self.player.set_chapter(int(chapter))

    # --- Audio Equalizer & Video Adjustments ---

    def get_eq_presets(self) -> list[str]:
        count = vlc.libvlc_audio_equalizer_get_preset_count()
        presets: list[str] = []
        for i in range(count):
            name = vlc.libvlc_audio_equalizer_get_preset_name(i)
            presets.append(name.decode("utf-8", errors="replace") if isinstance(name, bytes) else str(name))
        return presets

    def apply_eq_preset(self, index: Optional[int]) -> None:
        if index is None:
            self.player.set_equalizer(None)
            self._equalizer = None
            return
        self._equalizer = vlc.libvlc_audio_equalizer_new_from_preset(index)
        self.player.set_equalizer(self._equalizer)

    def get_eq_band_frequencies(self) -> list[float]:
        count = vlc.libvlc_audio_equalizer_get_band_count()
        return [float(vlc.libvlc_audio_equalizer_get_band_frequency(i)) for i in range(count)]

    def get_eq_bands(self) -> tuple[float, list[float]]:
        """Return (preamp_db, [band0_db, ...]) for the active equalizer."""
        if self._equalizer is None:
            count = vlc.libvlc_audio_equalizer_get_band_count()
            return 0.0, [0.0] * count
        preamp = float(vlc.libvlc_audio_equalizer_get_preamp(self._equalizer))
        count = vlc.libvlc_audio_equalizer_get_band_count()
        amps = [float(vlc.libvlc_audio_equalizer_get_amp_at_index(self._equalizer, i)) for i in range(count)]
        return preamp, amps

    def set_eq_values(self, enabled: bool, preamp: float, bands: list[float]) -> None:
        if not enabled:
            self.player.set_equalizer(None)
            return
        if self._equalizer is None:
            self._equalizer = vlc.libvlc_audio_equalizer_new()
        vlc.libvlc_audio_equalizer_set_preamp(self._equalizer, float(preamp))
        for i, amp in enumerate(bands):
            vlc.libvlc_audio_equalizer_set_amp_at_index(self._equalizer, float(amp), i)
        self.player.set_equalizer(self._equalizer)

    def set_aspect_ratio(self, ratio: Optional[str]) -> None:
        self.player.video_set_aspect_ratio(ratio.encode("utf-8") if ratio else None)

    def set_crop(self, crop: Optional[str]) -> None:
        self.player.video_set_crop_geometry(crop.encode("utf-8") if crop else None)

    def get_audio_devices(self) -> list[tuple[str, str]]:
        """Return [(device_id, description), ...] for available LibVLC audio output devices."""
        result: list[tuple[str, str]] = []
        try:
            head = self.player.audio_output_device_enum()
            cur = head
            while cur:
                dev = cur.contents
                dev_id = dev.psz_device.decode("utf-8", errors="replace") if dev.psz_device else ""
                desc = dev.psz_description.decode("utf-8", errors="replace") if dev.psz_description else dev_id
                if dev_id:
                    result.append((dev_id, desc))
                cur = dev.p_next
            if head:
                vlc.libvlc_audio_output_device_list_release(head)
        except Exception:
            pass
        return result

    def set_audio_device(self, device_id: str) -> None:
        try:
            self.player.audio_output_device_set(None, device_id.encode("utf-8"))
        except Exception:
            pass

    def set_visualization(self, vis_key: Optional[str]) -> None:
        """Set audio visualization ('spectrometer', 'scope', 'spectrum', 'vuMeter', 'goom', 'projectm', 'glspectrum', or None)."""
        self._visualization = vis_key

    def get_video_track_count(self) -> int:
        try:
            cnt = self.player.video_get_track_count()
            return int(cnt) if cnt is not None and cnt > 0 else 0
        except Exception:
            return 0

    def get_media_metadata(self) -> dict[str, str]:
        media = self.player.get_media()
        if media is None:
            return {}
        out: dict[str, str] = {}
        for key, meta_enum in (
            ("title", vlc.Meta.Title),
            ("artist", vlc.Meta.Artist),
            ("album", vlc.Meta.Album),
            ("artwork_url", vlc.Meta.ArtworkURL),
        ):
            try:
                val = media.get_meta(meta_enum)
                if val:
                    out[key] = str(val).strip()
            except Exception:
                pass
        return out

    def take_snapshot(self, output_dir: str) -> bool:
        return self.player.video_take_snapshot(0, output_dir, 0, 0) == 0

    def set_video_adjust(self, enabled: bool, brightness: float = 1.0, contrast: float = 1.0, saturation: float = 1.0) -> None:
        self.player.video_set_adjust_int(vlc.VideoAdjustOption.Enable, 1 if enabled else 0)
        if enabled:
            self.player.video_set_adjust_float(vlc.VideoAdjustOption.Brightness, brightness)
            self.player.video_set_adjust_float(vlc.VideoAdjustOption.Contrast, contrast)
            self.player.video_set_adjust_float(vlc.VideoAdjustOption.Saturation, saturation)

    def release(self) -> None:
        self.player.stop()
        self.player.release()
        self.instance.release()

    @staticmethod
    def _decode_track_descriptions(desc: list) -> list[tuple[int, str]]:
        if not desc:
            return []
        result: list[tuple[int, str]] = []
        for track_id, raw_name in desc:
            name = (
                raw_name.decode("utf-8", errors="replace")
                if isinstance(raw_name, bytes)
                else str(raw_name)
            )
            result.append((int(track_id), name))
        return result

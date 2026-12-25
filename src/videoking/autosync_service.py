"""Lightweight offline Automatic Subtitle Synchronizer (VAD + SRT cross-correlation)."""

from __future__ import annotations

import array
import math
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path
from typing import Optional

from .vlc_engine import VLCEngine

SRT_TIME_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})"
)


def _hms_to_ms(h: str, m: str, s: str, ms: str) -> int:
    return (int(h) * 3600 + int(m) * 60 + int(s)) * 1000 + int(ms)


def parse_srt_cues(srt_path: str) -> list[tuple[int, int]]:
    """Parse an .srt file into a list of (start_ms, end_ms) tuples."""
    raw = Path(srt_path).read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode("utf-8", errors="replace")

    cues: list[tuple[int, int]] = []
    for match in SRT_TIME_RE.finditer(text):
        start_ms = _hms_to_ms(*match.groups()[:4])
        end_ms = _hms_to_ms(*match.groups()[4:])
        if end_ms > start_ms:
            cues.append((start_ms, end_ms))
    return cues


def find_matching_srt(video_path: str) -> Optional[str]:
    """Find the most likely external .srt file next to `video_path`."""
    vp = Path(video_path)
    if not vp.is_file():
        return None
    exact = vp.with_suffix(".srt")
    if exact.is_file():
        return str(exact)
    # Match <stem>.en.srt, <stem>.<lang>.srt, etc.
    for cand in sorted(vp.parent.glob(f"{vp.stem}*.srt")):
        if cand.is_file():
            return str(cand)
    return None


def extract_pcm_window(
    video_path: str,
    start_sec: float,
    duration_sec: float,
    engine: Optional[VLCEngine] = None,
) -> bytes:
    """Extract 16kHz mono 16-bit PCM bytes for a short window around playback."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        proc = subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{max(0.0, start_sec):.2f}",
                "-t",
                f"{duration_sec:.2f}",
                "-i",
                video_path,
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "s16le",
                "-",
            ],
            capture_output=True,
            timeout=20,
            creationflags=flags,
        )
        if proc.returncode == 0 and len(proc.stdout) > 3200:
            return proc.stdout

    # Fallback: use LibVLC transcode to temp wav
    if engine is not None:
        with tempfile.TemporaryDirectory() as td:
            wav_out = Path(td) / "win.wav"
            media = engine.instance.media_new(video_path)
            media.add_option(f":start-time={max(0.0, start_sec):.2f}")
            media.add_option(f":stop-time={max(0.0, start_sec + duration_sec):.2f}")
            media.add_option(":no-video")
            media.add_option(
                f":sout=#transcode{{acodec=s16l,channels=1,samplerate=16000}}:std{{access=file,mux=wav,dst={wav_out}}}"
            )
            mp = engine.instance.media_player_new()
            mp.set_media(media)
            mp.play()
            deadline = time.time() + 12.0
            while time.time() < deadline:
                if mp.get_state().value in (6, 7):  # Ended or Error
                    break
                time.sleep(0.1)
            mp.stop()
            mp.release()
            if wav_out.exists():
                with wave.open(str(wav_out), "rb") as wf:
                    return wf.readframes(wf.getnframes())

    # Fallback: direct WAV reader when input is already a .wav file
    if str(video_path).lower().endswith(".wav") and Path(video_path).is_file():
        with wave.open(video_path, "rb") as wf:
            sr = wf.getframerate()
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            start_frame = max(0, int(start_sec * sr))
            num_frames = max(0, int(duration_sec * sr))
            wf.setpos(min(start_frame, wf.getnframes()))
            raw = wf.readframes(num_frames)
            if sw == 2 and sr == 16000 and ch == 1:
                return raw
            if sw == 2 and len(raw) > 0:
                arr = np.frombuffer(raw, dtype=np.int16)
                if ch > 1:
                    arr = arr.reshape(-1, ch).mean(axis=1).astype(np.int16)
                if sr != 16000 and len(arr) > 1:
                    new_len = max(1, int(len(arr) * 16000 / sr))
                    x_old = np.linspace(0.0, 1.0, len(arr))
                    x_new = np.linspace(0.0, 1.0, new_len)
                    arr = np.interp(x_new, x_old, arr.astype(np.float32)).astype(np.int16)
                return arr.tobytes()

    raise RuntimeError("Could not extract audio window (ensure ffmpeg or a local media file is available).")


def compute_speech_weights(
    pcm_bytes: bytes,
    sample_rate: int = 16000,
    frame_ms: int = 20,
) -> list[float]:
    """
    Convert 16-bit mono PCM into per-frame speech weights (+1.0 speech, -0.35 silence)
    using an adaptive noise floor.
    """
    samples = array.array("h")
    samples.frombytes(pcm_bytes[: len(pcm_bytes) - (len(pcm_bytes) % 2)])
    step = max(1, (sample_rate * frame_ms) // 1000)

    rms_list: list[float] = []
    for i in range(0, len(samples) - step + 1, step):
        chunk = samples[i : i + step]
        sq = sum(s * s for s in chunk)
        rms_list.append(math.sqrt(sq / step))

    if not rms_list:
        return []

    sorted_rms = sorted(rms_list)
    noise_floor = sorted_rms[max(0, int(len(sorted_rms) * 0.25))]
    peak_rms = sorted_rms[int(len(sorted_rms) * 0.95)]
    if peak_rms < 50:
        return [-0.35] * len(rms_list)

    threshold = max(noise_floor * 2.2, peak_rms * 0.14)
    return [1.0 if r >= threshold else -0.35 for r in rms_list]


def find_best_offset_ms(
    speech_weights: list[float],
    cues_ms: list[tuple[int, int]],
    window_start_ms: int,
    frame_ms: int = 20,
    max_shift_ms: int = 12000,
    step_ms: int = 40,
) -> tuple[int, float]:
    """
    Slide subtitle cues across [-max_shift_ms, +max_shift_ms] to maximize
    overlap with detected speech frames. Returns (offset_ms, confidence).
    """
    n_frames = len(speech_weights)
    if n_frames == 0 or not cues_ms:
        return 0, 0.0

    # Require actual speech presence in the window so silence/music never hallucinates sync
    speech_frames = sum(1 for w in speech_weights if w > 0)
    if speech_frames < max(5, int(n_frames * 0.03)):
        return 0, 0.0

    win_end_ms = window_start_ms + n_frames * frame_ms
    margin = max_shift_ms + 2000
    local_cues = [
        (s, e)
        for s, e in cues_ms
        if e >= window_start_ms - margin and s <= win_end_ms + margin
    ]
    if not local_cues:
        return 0, 0.0

    scores: list[tuple[int, float]] = []
    for shift in range(-max_shift_ms, max_shift_ms + 1, step_ms):
        score = 0.0
        cue_frames = 0
        for s, e in local_cues:
            f0 = max(0, (s + shift - window_start_ms) // frame_ms)
            f1 = min(n_frames, (e + shift - window_start_ms) // frame_ms)
            if f1 > f0:
                score += sum(speech_weights[f0:f1])
                cue_frames += f1 - f0
        if cue_frames >= 10:
            scores.append((shift, score / math.sqrt(cue_frames)))

    if not scores:
        return 0, 0.0

    best_shift, best_score = max(scores, key=lambda x: x[1])
    if best_score <= 0:
        return 0, 0.0

    zero_score = next((s for sh, s in scores if sh == 0), best_score)
    mean_score = sum(s for _, s in scores) / len(scores)
    std_score = math.sqrt(sum((s - mean_score) ** 2 for _, s in scores) / len(scores)) or 1.0
    confidence = max(0.0, (best_score - mean_score) / std_score)

    # Guard against hallucinating tiny jitter when subtitles are already in sync
    if abs(best_shift) <= 120 or (zero_score > 0 and (best_score - zero_score) <= 0.04 * zero_score):
        return 0, confidence

    return best_shift, confidence


def _find_silero_model() -> Optional[Path]:
    """Locate silero_vad.onnx in both dev mode and PyInstaller frozen builds."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        p = Path(sys._MEIPASS) / "vendor" / "models" / "silero_vad.onnx"
    else:
        p = Path(__file__).resolve().parent.parent.parent / "vendor" / "models" / "silero_vad.onnx"
    return p if p.is_file() else None


def compute_silero_vad_weights(
    pcm_bytes: bytes,
    sample_rate: int = 16000,
) -> tuple[list[float], int]:
    """
    Run bundled Silero VAD (~2MB ONNX) to classify 32ms frames as speech (+1.0)
    or non-speech (-0.35), ignoring background music and noise.
    Falls back to RMS energy VAD if ONNX Runtime or model is unavailable.
    """
    model_path = _find_silero_model()
    if model_path is None:
        return compute_speech_weights(pcm_bytes, sample_rate=sample_rate, frame_ms=20), 20

    try:
        import numpy as np
        import onnxruntime as ort
    except ImportError:
        return compute_speech_weights(pcm_bytes, sample_rate=sample_rate, frame_ms=20), 20

    raw = np.frombuffer(pcm_bytes[: len(pcm_bytes) - (len(pcm_bytes) % 2)], dtype=np.int16)
    audio = raw.astype(np.float32) / 32768.0
    chunk_size = 512  # 32 ms at 16 kHz
    context_size = 64

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    opts.inter_op_num_threads = 1
    sess = ort.InferenceSession(str(model_path), sess_options=opts, providers=["CPUExecutionProvider"])

    state = np.zeros((2, 1, 128), dtype=np.float32)
    context = np.zeros((1, context_size), dtype=np.float32)
    sr_tensor = np.array(sample_rate, dtype=np.int64)

    weights: list[float] = []
    for i in range(0, len(audio) - chunk_size + 1, chunk_size):
        chunk = audio[i : i + chunk_size].reshape(1, chunk_size)
        inp = np.concatenate([context, chunk], axis=1)
        out, state = sess.run(None, {"input": inp, "state": state, "sr": sr_tensor})
        context = chunk[:, -context_size:]
        prob = float(out[0][0])
        weights.append(1.0 if prob >= 0.45 else -0.35)

    return weights, 32


def auto_sync_subtitles(
    video_path: str,
    srt_path: str,
    current_pos_ms: int,
    engine: Optional[VLCEngine] = None,
) -> tuple[int, float]:
    """
    Analyze a 30s audio window around `current_pos_ms` and return (recommended_delay_ms, confidence).
    """
    cues = parse_srt_cues(srt_path)
    if not cues:
        raise RuntimeError("No subtitle cues found in the .srt file.")

    window_start_ms = max(0, current_pos_ms - 12_000)
    pcm = extract_pcm_window(
        video_path=video_path,
        start_sec=window_start_ms / 1000.0,
        duration_sec=30.0,
        engine=engine,
    )
    weights, frame_ms = compute_silero_vad_weights(pcm)
    return find_best_offset_ms(weights, cues, window_start_ms, frame_ms=frame_ms)

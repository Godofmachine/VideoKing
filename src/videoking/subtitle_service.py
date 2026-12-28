"""Thread-safe subtitle search and download service (OpenSubtitles + Podnapisi)."""

from __future__ import annotations

import io
import json
import os
import re
import struct
import threading
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import requests

CONFIG_DIR = Path.home() / ".floating_vlc"
CONFIG_FILE = CONFIG_DIR / "config.json"

COMMON_LANGUAGES: list[tuple[str, str]] = [
    ("en", "English"),
    ("es", "Spanish"),
    ("fr", "French"),
    ("de", "German"),
    ("pt", "Portuguese"),
    ("it", "Italian"),
    ("nl", "Dutch"),
    ("ar", "Arabic"),
    ("hi", "Hindi"),
    ("ja", "Japanese"),
    ("ko", "Korean"),
    ("zh", "Chinese"),
]

ISO2_TO_ISO3: dict[str, str] = {
    "en": "eng",
    "es": "spa",
    "fr": "fre",
    "de": "ger",
    "pt": "por",
    "it": "ita",
    "nl": "dut",
    "ar": "ara",
    "hi": "hin",
    "ja": "jpn",
    "ko": "kor",
    "zh": "chi",
}

SUBTITLE_EXTENSIONS = (".srt", ".ass", ".ssa", ".vtt", ".sub")


@dataclass
class SubtitleResult:
    title: str
    language: str
    source: str
    download_id: str  # file_id for OpenSubtitles, or full URL for Podnapisi
    downloads: int = 0
    hash_match: bool = False
    fps: str = ""


def load_api_key() -> str:
    """Load saved OpenSubtitles API key from ~/.floating_vlc/config.json."""
    if not CONFIG_FILE.exists():
        return ""
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        return str(data.get("opensubtitles_api_key", "")).strip()
    except Exception:
        return ""


_CONFIG_LOCK = threading.RLock()


def save_api_key(api_key: str) -> None:
    """Persist OpenSubtitles API key to ~/.floating_vlc/config.json."""
    with _CONFIG_LOCK:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        data = load_config()
        data["opensubtitles_api_key"] = api_key.strip()
        save_config(data)


def load_config() -> dict:
    """Load ~/.floating_vlc/config.json safely."""
    with _CONFIG_LOCK:
        if not CONFIG_FILE.exists():
            return {}
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}


def save_config(data: dict) -> None:
    """Persist ~/.floating_vlc/config.json atomically and thread-safely."""
    with _CONFIG_LOCK:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, CONFIG_FILE)


def compute_opensubtitles_hash(file_path: str) -> Optional[str]:
    """Compute the standard 64-bit OpenSubtitles movie hash for exact matching."""
    path = Path(file_path)
    if not path.is_file():
        return None
    chunk_size = 65536  # 64 KB
    file_size = path.stat().st_size
    if file_size < chunk_size * 2:
        return None

    longlong_format = "<q"
    longlong_size = struct.calcsize(longlong_format)
    total = file_size

    with open(path, "rb") as f:
        for _ in range(chunk_size // longlong_size):
            buf = f.read(longlong_size)
            (val,) = struct.unpack(longlong_format, buf)
            total = (total + val) & 0xFFFFFFFFFFFFFFFF

        f.seek(max(0, file_size - chunk_size), os.SEEK_SET)
        for _ in range(chunk_size // longlong_size):
            buf = f.read(longlong_size)
            (val,) = struct.unpack(longlong_format, buf)
            total = (total + val) & 0xFFFFFFFFFFFFFFFF

    return f"{total:016x}"


def parse_media_query(file_path: str) -> str:
    """Turn a messy filename like 'Inception.2010.1080p.BluRay.mkv' into 'Inception 2010'."""
    stem = Path(file_path).stem
    # Replace dots/underscores with spaces
    cleaned = re.sub(r"[._]+", " ", stem)
    # Strip common release tags
    junk_pattern = (
        r"\b(2160p|1080p|720p|480p|4k|uhd|hdr|bluray|bdrip|brrip|webrip|web-dl|"
        r"webdl|hdtv|dvdrip|x264|x265|h264|h265|hevc|av1|aac|ac3|dts|atmos|"
        r"10bit|proper|repack|extended|unrated|yify|yts|rarbg|amzn|nf)\b"
    )
    cleaned = re.sub(junk_pattern, " ", cleaned, flags=re.IGNORECASE)
    # Remove bracketed tags like [YTS.MX] or (1080p)
    cleaned = re.sub(r"\[[^\]]*\]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -")
    return cleaned or stem


class SubtitleService:
    """Searches and downloads subtitles safely with timeouts and clean fallbacks."""

    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": "FloatingVLC v0.1.0",
                "Accept": "application/json",
            }
        )

    def search(
        self,
        query: str,
        language: str = "en",
        video_path: Optional[str] = None,
        api_key: Optional[str] = None,
    ) -> tuple[list[SubtitleResult], list[str]]:
        """
        Search configured subtitle providers.
        Returns (results, warnings) so partial provider errors never crash the app.
        """
        results: list[SubtitleResult] = []
        warnings: list[str] = []

        key = (api_key if api_key is not None else load_api_key()).strip()
        movie_hash = compute_opensubtitles_hash(video_path) if video_path else None

        if key:
            try:
                results.extend(
                    self._search_opensubtitles(
                        query=query,
                        language=language,
                        movie_hash=movie_hash,
                        api_key=key,
                    )
                )
            except Exception as exc:
                warnings.append(f"OpenSubtitles API: {type(exc).__name__}")

        try:
            results.extend(self._search_opensubtitles_public(query=query, language=language))
        except Exception as exc:
            warnings.append(f"Public Subtitles: {type(exc).__name__}")

        # Sort hash matches first, then by download count descending
        results.sort(key=lambda r: (r.hash_match, r.downloads), reverse=True)
        return results, warnings

    def _search_opensubtitles(
        self,
        query: str,
        language: str,
        movie_hash: Optional[str],
        api_key: str,
    ) -> list[SubtitleResult]:
        params: dict[str, str] = {"languages": language}
        if movie_hash:
            params["moviehash"] = movie_hash
        if query:
            params["query"] = query

        headers = {"Api-Key": api_key}
        resp = self.session.get(
            "https://api.opensubtitles.com/api/v1/subtitles",
            params=params,
            headers=headers,
            timeout=12,
        )
        resp.raise_for_status()
        payload = resp.json()

        items: list[SubtitleResult] = []
        for entry in payload.get("data", [])[:25]:
            attrs = entry.get("attributes", {})
            files = attrs.get("files", [])
            if not files:
                continue
            file_id = str(files[0].get("file_id", ""))
            if not file_id:
                continue
            feature = attrs.get("feature_details", {}) or {}
            title = feature.get("movie_name") or attrs.get("release") or query
            items.append(
                SubtitleResult(
                    title=str(title),
                    language=str(attrs.get("language", language)),
                    source="OpenSubtitles",
                    download_id=file_id,
                    downloads=int(attrs.get("download_count", 0) or 0),
                    hash_match=bool(attrs.get("moviehash_match", False)),
                    fps=str(attrs.get("fps", "") or ""),
                )
            )
        return items

    def _search_opensubtitles_public(self, query: str, language: str) -> list[SubtitleResult]:
        """Search OpenSubtitles v3 via Cinemeta IMDb lookup (no API key required)."""
        q = query.strip()
        if not q:
            return []

        # Detect TV episode pattern like S01E13 or 1x13
        ep_match = re.search(r"\bS(\d{1,2})E(\d{1,2})\b|\b(\d{1,2})x(\d{1,2})\b", q, re.IGNORECASE)
        if ep_match:
            season = int(ep_match.group(1) or ep_match.group(3))
            episode = int(ep_match.group(2) or ep_match.group(4))
            clean_title = re.sub(r"\s+", " ", q[: ep_match.start()]).strip(" -")
            kind = "series"
        else:
            season, episode = 0, 0
            clean_title = q
            kind = "movie"

        if not clean_title:
            return []

        meta_resp = self.session.get(
            f"https://v3-cinemeta.strem.io/catalog/{kind}/top/search={requests.utils.quote(clean_title)}.json",
            timeout=10,
        )
        meta_resp.raise_for_status()
        metas = meta_resp.json().get("metas", [])
        if not metas and kind == "movie":
            # Fallback to series search if user omitted SxxEyy
            meta_resp = self.session.get(
                f"https://v3-cinemeta.strem.io/catalog/series/top/search={requests.utils.quote(clean_title)}.json",
                timeout=10,
            )
            meta_resp.raise_for_status()
            metas = meta_resp.json().get("metas", [])
            if metas:
                kind, season, episode = "series", 1, 1
        if not metas:
            return []

        imdb_id = metas[0].get("id", "")
        if not imdb_id:
            return []

        sub_target = f"{imdb_id}:{season}:{episode}" if kind == "series" else imdb_id
        sub_resp = self.session.get(
            f"https://opensubtitles-v3.strem.io/subtitles/{kind}/{sub_target}.json",
            timeout=12,
        )
        sub_resp.raise_for_status()
        subs = sub_resp.json().get("subtitles", [])

        want_iso3 = ISO2_TO_ISO3.get(language.lower(), language.lower())
        items: list[SubtitleResult] = []
        for s in subs:
            slang = str(s.get("lang", "")).lower()
            if want_iso3 and slang and slang != want_iso3 and not slang.startswith(language.lower()):
                continue
            dl_url = s.get("url", "")
            if not dl_url:
                continue
            rel = s.get("movieReleaseName") or s.get("subtitleFileName") or clean_title
            items.append(
                SubtitleResult(
                    title=str(rel),
                    language=language,
                    source="OpenSubtitles (Public)",
                    download_id=str(dl_url),
                    downloads=0,
                    hash_match=False,
                )
            )
            if len(items) >= 30:
                break
        return items

    def _search_podnapisi(self, query: str, language: str) -> list[SubtitleResult]:
        if not query.strip():
            return []
        resp = self.session.get(
            "https://www.podnapisi.net/subtitles/search/old",
            params={"sXML": "1", "sK": query, "sL": language},
            headers={"Accept": "application/xml, text/xml"},
            timeout=12,
        )
        resp.raise_for_status()
        root = ET.fromstring(resp.content)

        items: list[SubtitleResult] = []
        for sub in root.findall(".//subtitle")[:25]:
            pid = (sub.findtext("pid") or "").strip()
            title = (sub.findtext("title") or query).strip()
            release = (sub.findtext("release") or "").strip()
            lang = (sub.findtext("languageName") or language).strip()
            downloads_text = (sub.findtext("downloads") or "0").strip()
            fps = (sub.findtext("fps") or "").strip()
            dl_url = (sub.findtext("url") or "").strip()
            if not dl_url and pid:
                dl_url = f"https://www.podnapisi.net/subtitles/{pid}/download"
            elif dl_url and not dl_url.endswith("/download"):
                dl_url = dl_url.rstrip("/") + "/download"

            if not dl_url:
                continue

            display_title = f"{title} ({release})" if release else title
            items.append(
                SubtitleResult(
                    title=display_title,
                    language=lang,
                    source="Podnapisi",
                    download_id=dl_url,
                    downloads=int(downloads_text) if downloads_text.isdigit() else 0,
                    hash_match=False,
                    fps=fps,
                )
            )
        return items

    def download_subtitle(
        self,
        result: SubtitleResult,
        video_path: Optional[str],
        api_key: Optional[str] = None,
    ) -> str:
        """Download a subtitle and save it next to the video (or in ~/.floating_vlc/subs)."""
        if result.source == "OpenSubtitles":
            key = (api_key if api_key is not None else load_api_key()).strip()
            raw_bytes, filename = self._download_opensubtitles(result.download_id, key)
        else:
            raw_bytes, filename = self._download_direct_or_zip(result.download_id)

        dest_dir = (
            Path(video_path).parent
            if video_path and Path(video_path).parent.exists()
            else CONFIG_DIR / "subtitles"
        )
        dest_dir.mkdir(parents=True, exist_ok=True)

        if video_path:
            stem = Path(video_path).stem
            ext = Path(filename).suffix or ".srt"
            lang_code = result.language[:2].lower() if result.language else "sub"
            dest_path = dest_dir / f"{stem}.{lang_code}{ext}"
        else:
            safe_name = re.sub(r'[<>:"/\\|?*]', "_", filename or "subtitle.srt")
            dest_path = dest_dir / safe_name

        dest_path.write_bytes(raw_bytes)
        return str(dest_path)

    def _download_opensubtitles(self, file_id: str, api_key: str) -> tuple[bytes, str]:
        resp = self.session.post(
            "https://api.opensubtitles.com/api/v1/download",
            json={"file_id": int(file_id)},
            headers={"Api-Key": api_key, "Content-Type": "application/json"},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        link = data.get("link")
        if not link:
            raise RuntimeError(data.get("message", "No download link returned."))
        file_resp = self.session.get(link, timeout=20)
        file_resp.raise_for_status()
        filename = data.get("file_name") or "subtitle.srt"
        return file_resp.content, filename

    def _download_direct_or_zip(self, url: str) -> tuple[bytes, str]:
        resp = self.session.get(url, timeout=20)
        resp.raise_for_status()
        content = resp.content

        # Most subtitle endpoints return a .zip containing the .srt
        if content[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                sub_files = [
                    name
                    for name in zf.namelist()
                    if name.lower().endswith(SUBTITLE_EXTENSIONS)
                ]
                if not sub_files:
                    raise RuntimeError("Downloaded archive contained no subtitle file.")
                chosen = sub_files[0]
                return zf.read(chosen), Path(chosen).name

        return content, "subtitle.srt"

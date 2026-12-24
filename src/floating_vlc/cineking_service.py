"""CineKing integration service: TMDB movie/TV search & live sports schedule."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import parse_qs, urlparse

import requests

TMDB_BASE_URL = "https://api.themoviedb.org/3"
TMDB_API_KEYS = [
    "4e44d9029b1270a757cddc766a1bcb63",
    "3fd2be6f0cd044a5bf256142c6db4851",
    "8424a61361e389d63b4e23340833f32d",
]
SPORTS_PROG_URL = "https://sportsonline.st/prog.txt"
DEFAULT_CINEKING_BASE = "https://cineking.vercel.app"


@dataclass
class CineKingItem:
    title: str
    media_type: str  # "movie" | "tv" | "sport"
    item_id: str
    subtitle: str = ""
    stream_url: Optional[str] = None
    web_url: Optional[str] = None


def parse_cineking_url(url: str, base_url: str = DEFAULT_CINEKING_BASE) -> Optional[str]:
    """Resolve a CineKing watch URL or pass through a direct stream URL."""
    u = url.strip()
    if not u:
        return None
    if any(ext in u.lower() for ext in (".m3u8", ".mp4", ".mkv", ".ts", "rtsp://", "rtp://")):
        return u
    parsed = urlparse(u)
    m = re.match(r"^/watch/(movie|tv)/(\d+)", parsed.path)
    if m:
        kind, tmdb_id = m.group(1), m.group(2)
        qs = parse_qs(parsed.query)
        if kind == "tv":
            s = qs.get("s", ["1"])[0]
            e = qs.get("e", ["1"])[0]
            return f"{base_url.rstrip('/')}/watch/tv/{tmdb_id}?s={s}&e={e}"
        return f"{base_url.rstrip('/')}/watch/movie/{tmdb_id}"
    return u


class CineKingService:
    """Queries CineKing's TMDB catalog and live sports feed safely."""

    def __init__(self, base_url: str = DEFAULT_CINEKING_BASE) -> None:
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "VideoKing/0.1.0"})

    def search_catalog(self, query: str) -> list[CineKingItem]:
        if not query.strip():
            return []
        for key in TMDB_API_KEYS:
            try:
                resp = self.session.get(
                    f"{TMDB_BASE_URL}/search/multi",
                    params={"api_key": key, "query": query.strip(), "include_adult": "false"},
                    timeout=10,
                )
                if resp.status_code in (401, 403):
                    continue
                resp.raise_for_status()
                items: list[CineKingItem] = []
                for entry in resp.json().get("results", [])[:20]:
                    mtype = entry.get("media_type")
                    if mtype not in ("movie", "tv"):
                        continue
                    tid = str(entry.get("id", ""))
                    title = entry.get("title") or entry.get("name") or "Untitled"
                    date = (entry.get("release_date") or entry.get("first_air_date") or "")[:4]
                    rating = entry.get("vote_average")
                    sub = f"{mtype.upper()} • {date}" if date else mtype.upper()
                    if rating:
                        sub += f" • ★ {rating:.1f}"
                    items.append(
                        CineKingItem(
                            title=title,
                            media_type=mtype,
                            item_id=tid,
                            subtitle=sub,
                            web_url=f"{self.base_url}/watch/{mtype}/{tid}",
                        )
                    )
                return items
            except Exception:
                continue
        return []

    def fetch_live_sports(self, query: str = "") -> list[CineKingItem]:
        resp = self.session.get(SPORTS_PROG_URL, timeout=10)
        resp.raise_for_status()
        q = query.strip().lower()
        items: list[CineKingItem] = []
        current_day = ""
        for raw in resp.text.splitlines():
            line = raw.strip()
            if not line:
                continue
            if line.upper() in ("SUNDAY", "MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY"):
                current_day = line.title()
                continue
            if "|" in line:
                left, url = line.split("|", 1)
                title = left.strip()
                stream = url.strip()
                if q and q not in title.lower():
                    continue
                items.append(
                    CineKingItem(
                        title=title,
                        media_type="sport",
                        item_id=stream,
                        subtitle=f"LIVE SPORT • {current_day}" if current_day else "LIVE SPORT",
                        stream_url=stream,
                        web_url=f"{self.base_url}/sports",
                    )
                )
        return items[:40]

"""CineKing integration service: TMDB movie/TV search, embed providers & IPTV live sports."""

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
IPTV_SPORTS_M3U = "https://iptv-org.github.io/iptv/categories/sports.m3u"
SPORTS_PROG_URL = "https://sportsonline.st/prog.txt"
DEFAULT_CINEKING_BASE = "https://cine-king.vercel.app"

STREAM_PROVIDERS: list[tuple[str, str]] = [
    ("vidapi", "VidAPI / VaPlayer (1080p)"),
    ("multiembed", "MultiEmbed (Backup)"),
]


@dataclass
class CineKingItem:
    title: str
    media_type: str  # "movie" | "tv" | "sport"
    item_id: str
    subtitle: str = ""
    stream_url: Optional[str] = None
    web_url: Optional[str] = None


def get_embed_url(
    media_type: str,
    item_id: str,
    season: int = 1,
    episode: int = 1,
    provider: str = "vidapi",
    base_url: str = DEFAULT_CINEKING_BASE,
) -> str:
    """Build the CineKing / embed player URL for a TMDB movie or TV episode."""
    kind = "tv" if media_type == "tv" else "movie"
    if provider == "multiembed":
        if kind == "tv":
            return f"https://multiembed.mov/?video_id={item_id}&tmdb=1&s={season}&e={episode}"
        return f"https://multiembed.mov/?video_id={item_id}&tmdb=1"
    if provider == "cineking":
        base = base_url.rstrip("/")
        if kind == "tv":
            return f"{base}/watch/tv/{item_id}?s={season}&e={episode}"
        return f"{base}/watch/movie/{item_id}"
    # Default: VidAPI / VaPlayer (CineKing primary engine)
    if kind == "tv":
        return f"https://vaplayer.ru/embed/tv/{item_id}/{season}/{episode}"
    return f"https://vaplayer.ru/embed/movie/{item_id}"


def is_web_embed_url(url: str) -> bool:
    """Return True if URL is an HTML/iframe player page rather than a direct LibVLC stream."""
    u = url.strip().lower()
    if any(ext in u for ext in (".m3u8", ".mp4", ".mkv", ".ts", ".webm", ".avi", "rtsp://", "rtp://")):
        return False
    return any(
        host in u
        for host in (
            "vaplayer.ru/embed/",
            "multiembed.mov/",
            "cine-king.vercel.app/watch/",
            "cineking.vercel.app/watch/",
        )
    )


def parse_cineking_url(
    url: str,
    base_url: str = DEFAULT_CINEKING_BASE,
    provider: str = "vidapi",
) -> Optional[str]:
    """Resolve a CineKing watch URL to an embed URL or pass through a direct stream URL."""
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
        s = int(qs.get("s", ["1"])[0] or 1)
        e = int(qs.get("e", ["1"])[0] or 1)
        return get_embed_url(kind, tmdb_id, season=s, episode=e, provider=provider, base_url=base_url)
    return u


class CineKingService:
    """Queries CineKing's TMDB catalog and direct IPTV live sports streams."""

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
                for entry in resp.json().get("results", [])[:25]:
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
                            stream_url=get_embed_url(mtype, tid, provider="vidapi", base_url=self.base_url),
                            web_url=f"{self.base_url}/watch/{mtype}/{tid}",
                        )
                    )
                return items
            except Exception:
                continue
        return []

    def fetch_live_sports(self, query: str = "") -> list[CineKingItem]:
        """Fetch direct .m3u8 live sports channels from IPTV-Org (native LibVLC playback)."""
        q = query.strip().lower()
        items: list[CineKingItem] = []

        try:
            resp = self.session.get(IPTV_SPORTS_M3U, timeout=12)
            resp.raise_for_status()
            pending_title: Optional[str] = None
            for raw in resp.text.splitlines():
                line = raw.strip()
                if not line:
                    continue
                if line.startswith("#EXTINF:"):
                    pending_title = line.split(",", 1)[-1].strip() or "Live Sports Channel"
                elif not line.startswith("#") and pending_title is not None:
                    title = pending_title
                    pending_title = None
                    if q and q not in title.lower():
                        continue
                    items.append(
                        CineKingItem(
                            title=title,
                            media_type="sport",
                            item_id=line,
                            subtitle="LIVE SPORT • Direct HLS (.m3u8)",
                            stream_url=line,
                            web_url=f"{self.base_url}/sports",
                        )
                    )
                    if len(items) >= 60:
                        break
        except Exception:
            pass

        return items

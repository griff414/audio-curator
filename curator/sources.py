"""Candidate gathering: Apple charts, podcast search, favorite shows, YouTube, news headlines."""
from __future__ import annotations

import hashlib
import logging
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import feedparser
import requests

log = logging.getLogger(__name__)
UA = {"User-Agent": "audio-curator/0.1 (personal podcast feed bot)"}
HTTP_TIMEOUT = 20


@dataclass
class Candidate:
    id: str                 # stable id used for dedupe
    kind: str               # "podcast" | "youtube"
    title: str
    show: str
    published: datetime | None
    minutes: float | None
    description: str = ""
    audio_url: str = ""     # direct enclosure (podcasts)
    page_url: str = ""      # episode/video page
    signals: list[str] = field(default_factory=list)  # why it surfaced: "chart:News #3", "views:1.2M"
    image: str = ""

    def short(self, n: int = 280) -> str:
        d = " ".join(self.description.split())
        return d[:n] + ("…" if len(d) > n else "")


def _get(url: str, **kw) -> requests.Response | None:
    for attempt in range(2):
        try:
            r = requests.get(url, headers=UA, timeout=HTTP_TIMEOUT, **kw)
            if r.status_code == 200:
                return r
            log.debug("GET %s -> %s", url, r.status_code)
        except requests.RequestException as e:
            log.debug("GET %s failed: %s", url, e)
        time.sleep(1 + attempt)
    return None


def _hid(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


def _parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(s)
    except (TypeError, ValueError):
        return None


def _duration_minutes(v) -> float | None:
    if v in (None, ""):
        return None
    s = str(v).strip()
    try:
        if ":" in s:
            secs = 0
            for part in s.split(":"):
                secs = secs * 60 + float(part)
            return secs / 60
        return float(s) / 60
    except ValueError:
        return None


# ---------------------------------------------------------------- podcasts

def _itunes_lookup_feeds(ids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i in range(0, len(ids), 150):
        r = _get("https://itunes.apple.com/lookup", params={"id": ",".join(ids[i:i + 150])})
        if not r:
            continue
        for res in r.json().get("results", []):
            if res.get("feedUrl"):
                out[str(res["collectionId"])] = res
    return out


def _episodes_from_feed(feed_url: str, show: str, since: datetime, signal: str, limit: int = 3) -> list[Candidate]:
    r = _get(feed_url)
    if not r:
        return []
    f = feedparser.parse(r.content)
    show = show or f.feed.get("title", "")
    image = (f.feed.get("image") or {}).get("href", "")
    out = []
    for e in f.entries[:limit]:
        pub = None
        if e.get("published_parsed"):
            pub = datetime(*e.published_parsed[:6], tzinfo=timezone.utc)
        if not pub or pub < since:
            continue
        audio = next((l.get("href") for l in e.get("links", [])
                      if l.get("rel") == "enclosure" and "audio" in (l.get("type") or "audio")), "")
        if not audio:
            continue
        out.append(Candidate(
            id=_hid("pod", audio.split("?")[0]),
            kind="podcast", title=e.get("title", ""), show=show, published=pub,
            minutes=_duration_minutes(e.get("itunes_duration")),
            description=e.get("summary", ""), audio_url=audio, page_url=e.get("link", ""),
            signals=[signal], image=image,
        ))
    return out


def chart_episodes(genres: dict[str, int], top_n: int, since: datetime) -> list[Candidate]:
    """Latest episodes from shows currently ranked on Apple Podcasts genre charts."""
    ranked: dict[str, str] = {}  # show id -> signal
    for name, gid in genres.items():
        r = _get(f"https://itunes.apple.com/us/rss/toppodcasts/limit={top_n}/genre={gid}/json")
        if not r:
            log.warning("chart %s unavailable", name)
            continue
        for rank, entry in enumerate(r.json().get("feed", {}).get("entry", []), 1):
            sid = entry["id"]["attributes"]["im:id"]
            ranked.setdefault(sid, f"Apple chart: {name} #{rank}")
    shows = _itunes_lookup_feeds(list(ranked))
    with ThreadPoolExecutor(12) as ex:
        results = ex.map(lambda sid: _episodes_from_feed(
            shows[sid]["feedUrl"], shows[sid].get("collectionName", ""), since, ranked[sid]), list(shows))
    return [c for batch in results for c in batch]


def favorite_episodes(names: list[str], since: datetime) -> list[Candidate]:
    def one(name: str) -> list[Candidate]:
        r = _get("https://itunes.apple.com/search", params={"term": name, "media": "podcast", "limit": 1})
        res = (r.json().get("results") if r else None) or []
        if not res or not res[0].get("feedUrl"):
            log.warning("favorite not found: %s", name)
            return []
        return _episodes_from_feed(res[0]["feedUrl"], res[0].get("collectionName", name), since, "favorite show")
    with ThreadPoolExecutor(8) as ex:
        return [c for batch in ex.map(one, names) for c in batch]


def searched_episodes(terms: list[str], since: datetime) -> list[Candidate]:
    def one(term: str) -> list[Candidate]:
        r = _get("https://itunes.apple.com/search",
                 params={"term": term, "media": "podcast", "entity": "podcastEpisode", "limit": 25})
        out = []
        for res in (r.json().get("results", []) if r else []):
            pub = _parse_dt(res.get("releaseDate"))
            audio = res.get("episodeUrl", "")
            if not audio or not pub or pub < since:
                continue
            ms = res.get("trackTimeMillis")
            out.append(Candidate(
                id=_hid("pod", audio.split("?")[0]), kind="podcast",
                title=res.get("trackName", ""), show=res.get("collectionName", ""), published=pub,
                minutes=ms / 60000 if ms else None, description=res.get("description", ""),
                audio_url=audio, page_url=res.get("trackViewUrl", ""),
                signals=[f'search: "{term}"'], image=res.get("artworkUrl600", ""),
            ))
        return out
    with ThreadPoolExecutor(6) as ex:
        return [c for batch in ex.map(one, terms) for c in batch]


# ---------------------------------------------------------------- youtube

def _fmt_views(n) -> str:
    if not n:
        return "views: ?"
    for div, suf in ((1e6, "M"), (1e3, "K")):
        if n >= div:
            return f"views: {n / div:.1f}{suf}"
    return f"views: {n}"


def _yt_entries(url: str, limit: int) -> tuple[list[dict], dict]:
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist",
            "playlistend": limit, "skip_download": True}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
        info = info or {}
        return [e for e in info.get("entries", []) if e], info
    except Exception as e:  # yt-dlp raises many types
        log.warning("youtube listing failed for %s: %s", url, str(e)[:200])
        return [], {}


def _yt_candidate(e: dict, signal: str, show: str = "") -> Candidate | None:
    vid = e.get("id")
    if not vid or e.get("live_status") in ("is_live", "is_upcoming"):
        return None
    ts = e.get("timestamp") or e.get("release_timestamp")
    pub = datetime.fromtimestamp(ts, timezone.utc) if ts else None
    return Candidate(
        id=_hid("yt", vid), kind="youtube", title=e.get("title", ""),
        show=e.get("channel") or e.get("uploader") or e.get("uploader_id") or show or "YouTube",
        published=pub,
        minutes=(e["duration"] / 60) if e.get("duration") else None,
        description=e.get("description") or "", page_url=f"https://www.youtube.com/watch?v={vid}",
        signals=[signal, _fmt_views(e.get("view_count"))],
        image=(e.get("thumbnails") or [{}])[-1].get("url", ""),
    )


def youtube_channel_videos(handles: list[str], since: datetime) -> list[Candidate]:
    """Recent uploads from each channel's Videos tab; publish dates come from the channel RSS feed."""
    def one(handle: str) -> list[Candidate]:
        h = handle if handle.startswith("@") else "@" + handle
        entries, info = _yt_entries(f"https://www.youtube.com/{h}/videos", 8)
        out = []
        for e in entries:
            c = _yt_candidate(e, f"channel you follow ({h})", show=info.get("channel") or h)
            if c:
                out.append(c)
        # Flat listings often lack dates; fill them from the channel RSS feed.
        cid = info.get("channel_id")
        if cid and any(c.published is None for c in out):
            dates = _channel_rss_dates(cid)
            for c in out:
                vid = c.page_url.rsplit("=", 1)[-1]
                c.published = c.published or dates.get(vid)
        return [c for c in out if c.published and c.published >= since]
    with ThreadPoolExecutor(6) as ex:
        return [c for batch in ex.map(one, handles) for c in batch]


def _channel_rss_dates(channel_id: str) -> dict[str, datetime]:
    r = _get("https://www.youtube.com/feeds/videos.xml", params={"channel_id": channel_id})
    if not r:
        return {}
    ns = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
    out = {}
    try:
        for entry in ET.fromstring(r.content).findall("a:entry", ns):
            vid = entry.findtext("yt:videoId", namespaces=ns)
            pub = _parse_dt(entry.findtext("a:published", namespaces=ns))
            if vid and pub:
                out[vid] = pub
    except ET.ParseError:
        pass
    return out


def youtube_search(terms: list[str]) -> list[Candidate]:
    """YouTube search restricted to uploads from this week, ordered by YouTube's relevance."""
    def one(term: str) -> list[Candidate]:
        # sp=EgIIAw%3D%3D is YouTube's "Upload date: This week" filter.
        url = "https://www.youtube.com/results?search_query=" + requests.utils.quote(term) + "&sp=EgIIAw%253D%253D"
        out = []
        for e in _yt_entries(url, 12)[0]:
            c = _yt_candidate(e, f'YouTube search: "{term}" (this week)')
            if c:
                out.append(c)
        return out
    with ThreadPoolExecutor(4) as ex:
        return [c for batch in ex.map(one, terms) for c in batch]


# ---------------------------------------------------------------- trending context

def trending_headlines(limit: int = 40) -> list[str]:
    """Top news + Hacker News headlines, given to Claude as 'what people are talking about'."""
    heads: list[str] = []
    r = _get("https://news.google.com/rss?hl=en-US&gl=US&ceid=US:en")
    if r:
        heads += [e.title for e in feedparser.parse(r.content).entries[:25]]
    r = _get("https://hn.algolia.com/api/v1/search", params={"tags": "front_page", "hitsPerPage": 20})
    if r:
        heads += ["[HN] " + h["title"] for h in r.json().get("hits", []) if h.get("title")]
    return heads[:limit]


def gather(cfg: dict) -> tuple[list[Candidate], list[str]]:
    since = datetime.now(timezone.utc) - timedelta(days=cfg.get("max_age_days", 4))
    steps = {
        "charts": lambda: chart_episodes(cfg.get("chart_genres", {}), cfg.get("chart_top_n", 15), since),
        "favorites": lambda: favorite_episodes(cfg.get("favorite_podcasts", []), since),
        "podcast search": lambda: searched_episodes(cfg.get("search_terms", []), since),
        "youtube channels": lambda: youtube_channel_videos(cfg.get("youtube_channels", []), since),
    }
    if cfg.get("youtube_search", False):
        steps["youtube search"] = lambda: youtube_search(cfg.get("search_terms", []))
    merged: dict[str, Candidate] = {}
    for name, fn in steps.items():
        t = time.time()
        found = fn()
        log.info("%-17s %4d candidates (%.0fs)", name, len(found), time.time() - t)
        for c in found:
            if c.id in merged:
                merged[c.id].signals += [s for s in c.signals if s not in merged[c.id].signals]
            else:
                merged[c.id] = c
    lo, hi = cfg.get("min_minutes", 4), cfg.get("max_minutes", 120)
    cands = [c for c in merged.values() if c.minutes is None or lo <= c.minutes <= hi]
    return cands, trending_headlines()

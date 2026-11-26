"""Add something you found yourself to the feed.

    python -m curator.add URL [--note "why I want it"]

Works with YouTube (and most sites yt-dlp supports: Vimeo, X, SoundCloud...),
Apple Podcasts episode links, and direct audio files (.mp3, .m4a). Manual adds
skip Claude entirely, so they cost nothing.
"""
from __future__ import annotations

import argparse
import hashlib
import logging
import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

import requests
import yaml

from . import audio
from .main import AUDIO_DIR, FEED, ROOT, feed_base_url, load_state, save_state
from .feed import write_feed

log = logging.getLogger("curator.add")
AUDIO_EXT = (".mp3", ".m4a", ".aac", ".mp4", ".wav", ".ogg")
UA = {"User-Agent": "AppleCoreMedia/1.0 audio-curator"}


def _id(url: str) -> str:
    return "manual-" + hashlib.sha1(url.encode()).hexdigest()[:12]


def _direct(url: str) -> dict:
    size = 0
    try:
        r = requests.head(url, headers=UA, allow_redirects=True, timeout=20)
        size = int(r.headers.get("Content-Length") or 0)
    except Exception:
        pass
    name = urlparse(url).path.rsplit("/", 1)[-1]
    return {"title": name or url, "show": urlparse(url).netloc, "audio_url": url,
            "bytes": size, "minutes": None, "description": "", "image": None}


def _apple(url: str) -> dict | None:
    """Apple Podcasts episode links look like .../id<show>?i=<episode>.
    iTunes can't look up an episode directly, so list the show's recent episodes."""
    ep = parse_qs(urlparse(url).query).get("i", [None])[0]
    show = re.search(r"/id(\d+)", url)
    if not (ep and show):
        return None
    r = requests.get("https://itunes.apple.com/lookup",
                     params={"id": show.group(1), "entity": "podcastEpisode", "limit": 300},
                     timeout=20).json()
    for res in r.get("results", []):
        if str(res.get("trackId")) == ep and res.get("episodeUrl"):
            return {"title": res.get("trackName", ""), "show": res.get("collectionName", ""),
                    "audio_url": res["episodeUrl"], "bytes": 0,
                    "minutes": (res.get("trackTimeMillis") or 0) / 60000 or None,
                    "description": res.get("description", ""),
                    "image": res.get("artworkUrl600")}
    return None


def _video(url: str, item_id: str) -> dict | None:
    """YouTube and anything else yt-dlp understands: download audio, host it."""
    import yt_dlp
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noplaylist": True}) as ydl:
        info = ydl.extract_info(url, download=False)
    path = audio.download_youtube_audio(url, AUDIO_DIR, item_id)
    if not path:
        return None
    return {"title": info.get("title") or url,
            "show": info.get("uploader") or info.get("channel") or urlparse(url).netloc,
            "audio_url": audio.publish(path), "bytes": path.stat().st_size,
            "minutes": (info.get("duration") or 0) / 60 or None,
            "description": (info.get("description") or "")[:1500],
            "image": info.get("thumbnail")}


def add(url: str, note: str = "") -> dict:
    url = url.strip()
    item_id = _id(url)
    state = load_state()
    if any(it["id"] == item_id for it in state["feed"]):
        raise SystemExit(f"Already in the feed: {url}")

    path = urlparse(url).path.lower()
    if path.endswith(AUDIO_EXT):
        meta = _direct(url)
    elif "podcasts.apple.com" in url and (m := _apple(url)):
        meta = m
    elif "podcasts.apple.com" in url:
        raise SystemExit(f"Couldn't find that episode (only recent episodes are listed): {url}")
    else:
        meta = _video(url, item_id)
    if not meta:
        raise SystemExit(f"Couldn't get audio from {url}")

    now = datetime.now(timezone.utc).isoformat()
    item = {"id": item_id, "kind": "manual", "page_url": url,
            "why": note or "You added this.", "topic": "Your pick", "added": now, **meta}
    state["feed"].append(item)
    state["delivered"][item_id] = {"title": f"{item['show']}: {item['title']}", "added": now}

    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    write_feed(state["feed"], cfg, feed_base_url(), FEED)
    save_state(state)
    log.info("added: %s — %s", item["show"], item["title"])
    return item


def first_url(text: str) -> str | None:
    m = re.search(r"https?://\S+", text or "")
    return m.group(0).rstrip(").,>]") if m else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("text", help="a URL, or any text containing one")
    ap.add_argument("--note", default="")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S")
    url = first_url(args.text)
    if not url:
        raise SystemExit(f"No URL found in: {args.text!r}")
    # Any other text sent along with the link becomes the note.
    note = args.note or " ".join(args.text.replace(url, " ").split())[:300]
    item = add(url, note)
    print(f"{item['show']}: {item['title']}")


if __name__ == "__main__":
    main()

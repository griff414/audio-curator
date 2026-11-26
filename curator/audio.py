"""YouTube audio extraction and hosting.

Podcast episodes need no hosting: the feed points at the publisher's own MP3.
YouTube videos are downloaded as audio and, on GitHub Actions, uploaded as assets
on a GitHub Release named "audio", which gives each file a stable public URL.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

log = logging.getLogger(__name__)
RELEASE_TAG = "audio"


def download_youtube_audio(url: str, out_dir: Path, file_stem: str) -> Path | None:
    import yt_dlp
    out_dir.mkdir(parents=True, exist_ok=True)
    opts = {
        "quiet": True, "no_warnings": True, "noprogress": True,
        # m4a needs no re-encoding and plays in every podcast app.
        "format": "bestaudio[ext=m4a]/bestaudio",
        "outtmpl": str(out_dir / f"{file_stem}.%(ext)s"),
        "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}],
    }
    cookies = os.environ.get("YT_COOKIES_FILE")
    if cookies and Path(cookies).exists():
        opts["cookiefile"] = cookies
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
    except Exception as e:
        log.warning("YouTube download failed for %s: %s", url, str(e)[:300])
        return None
    path = out_dir / f"{file_stem}.m4a"
    return path if path.exists() else None


def _gh(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=check)


def on_github() -> bool:
    return bool(os.environ.get("GITHUB_ACTIONS") and os.environ.get("GITHUB_REPOSITORY"))


def publish(path: Path) -> str:
    """Upload to the 'audio' release and return its public URL. Locally, return a file:// URL."""
    if not on_github():
        return path.resolve().as_uri()
    repo = os.environ["GITHUB_REPOSITORY"]
    if _gh("release", "view", RELEASE_TAG, "-R", repo, check=False).returncode != 0:
        _gh("release", "create", RELEASE_TAG, "-R", repo, "--title", "Feed audio",
            "--notes", "Audio files for the podcast feed. Managed by the bot.")
    _gh("release", "upload", RELEASE_TAG, str(path), "-R", repo, "--clobber")
    return f"https://github.com/{repo}/releases/download/{RELEASE_TAG}/{path.name}"


def prune_release(retention_days: int) -> None:
    """Delete release assets older than the feed retention window."""
    if not on_github():
        return
    repo = os.environ["GITHUB_REPOSITORY"]
    r = _gh("release", "view", RELEASE_TAG, "-R", repo, "--json", "assets", check=False)
    if r.returncode != 0:
        return
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    for a in json.loads(r.stdout).get("assets", []):
        created = datetime.fromisoformat(a["createdAt"].replace("Z", "+00:00"))
        if created < cutoff:
            _gh("release", "delete-asset", RELEASE_TAG, a["name"], "-R", repo, "-y", check=False)
            log.info("pruned old audio %s", a["name"])

"""Daily run: gather -> pick -> fetch audio -> update feed.

    python -m curator.main            # full run
    python -m curator.main --dry-run  # gather and pick, print the picks, change nothing
"""
from __future__ import annotations

import argparse
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from . import audio, rank, sources
from .feed import write_feed

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state" / "history.json"
FEED = ROOT / "docs" / "feed.xml"
AUDIO_DIR = ROOT / "build" / "audio"
log = logging.getLogger("curator")


def load_state() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"delivered": {}, "feed": []}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2, default=str))


def feed_base_url() -> str:
    if os.environ.get("FEED_BASE_URL"):
        return os.environ["FEED_BASE_URL"].rstrip("/")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in repo:
        owner, name = repo.split("/")
        return f"https://{owner.lower()}.github.io/{name}"
    return FEED.parent.resolve().as_uri()


def run(dry_run: bool) -> None:
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    state = load_state()
    now = datetime.now(timezone.utc)

    # The day has batch windows (morning, afternoon). Scheduled and backup runs fire
    # several times, and GitHub can fire them hours late, so a run skips if its
    # window already has picks. Windows use the listener's local clock, so a run that
    # fires at 6pm can't count as tomorrow morning's (UTC) picks. Manual runs always go.
    tz = ZoneInfo(cfg.get("timezone", "UTC"))
    starts = sorted(cfg.get("batch_start_hours", [0]))

    def window(t: datetime) -> tuple:
        t = t.astimezone(tz)
        return t.date(), max([h for h in starts if h <= t.hour], default=starts[0])

    current = window(now)
    if os.environ.get("ONLY_ONCE_A_DAY") and any(
            it["kind"] != "manual" and window(datetime.fromisoformat(it["added"])) == current
            for it in state["feed"]):
        log.info("This window's picks (%s, from %02d:00) are already in; nothing to do.", *current)
        return

    cands, headlines = sources.gather(cfg)
    fresh = [c for c in cands if c.id not in state["delivered"]]
    log.info("%d candidates after filters, %d not yet delivered, %d headlines",
             len(cands), len(fresh), len(headlines))
    if not fresh:
        log.warning("Nothing new to choose from today.")
        return

    recent = [v["title"] for v in sorted(state["delivered"].values(), key=lambda v: v["added"])]
    picks = rank.choose(fresh, headlines, cfg, recent)
    want = cfg.get("picks_per_day", 4)

    if dry_run:
        for i, (c, p) in enumerate(picks, 1):
            tag = "PICK  " if i <= want else "backup"
            mins = f"{c.minutes:.0f}m" if c.minutes else "?m"
            print(f"\n{tag} {i}. [{c.kind}] {c.show}: {c.title} ({mins})\n"
                  f"       {p.why}\n       {c.page_url or c.audio_url}")
        return

    added = 0
    for c, p in picks:
        if added >= want:
            break
        url, size = c.audio_url, 0
        if c.kind == "youtube":
            path = audio.download_youtube_audio(c.page_url, AUDIO_DIR, c.id)
            if not path:
                continue  # fall through to the next backup
            size = path.stat().st_size
            url = audio.publish(path)
        item = {
            "id": c.id, "kind": c.kind, "title": c.title, "show": c.show,
            "minutes": c.minutes, "description": c.short(1500), "audio_url": url,
            "page_url": c.page_url, "image": c.image, "bytes": size,
            "why": p.why, "topic": p.topic, "added": (now + timedelta(seconds=added)).isoformat(),
        }
        state["feed"].append(item)
        state["delivered"][c.id] = {"title": f"{c.show}: {c.title}", "added": item["added"]}
        added += 1
        log.info("added: %s — %s", c.show, c.title)

    cutoff = now - timedelta(days=cfg.get("feed_retention_days", 21))
    state["feed"] = [it for it in state["feed"] if datetime.fromisoformat(it["added"]) >= cutoff]
    # Remember delivered ids for 90 days so nothing repeats.
    keep = now - timedelta(days=90)
    state["delivered"] = {k: v for k, v in state["delivered"].items()
                          if datetime.fromisoformat(v["added"]) >= keep}
    audio.prune_release(cfg.get("feed_retention_days", 21))

    write_feed(state["feed"], cfg, feed_base_url(), FEED)
    save_state(state)
    log.info("added %d items; feed has %d; feed at %s/feed.xml", added, len(state["feed"]), feed_base_url())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("urllib3", "httpx", "anthropic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    run(args.dry_run)


if __name__ == "__main__":
    main()

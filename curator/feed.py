"""Writes the private podcast RSS feed."""
from __future__ import annotations

from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape

ITUNES = "http://www.itunes.com/dtds/podcast-1.0.dtd"


def _mime(url: str) -> str:
    u = url.split("?")[0].lower()
    if u.endswith(".m4a") or u.endswith(".mp4"):
        return "audio/mp4"
    return "audio/mpeg"


def write_feed(items: list[dict], cfg: dict, base_url: str, out: Path) -> None:
    title = escape(cfg.get("feed_title", "Daily Drive"))
    now = format_datetime(datetime.now(timezone.utc))
    entries = []
    for it in sorted(items, key=lambda x: x["added"], reverse=True):
        added = datetime.fromisoformat(it["added"])
        mins = int((it.get("minutes") or 0) * 60)
        notes = (f"Why: {it['why']}\n\nFrom: {it['show']}  ·  Topic: {it['topic']}\n"
                 f"Original: {it['page_url']}\n\n{it.get('description', '')[:1500]}")
        entries.append(f"""    <item>
      <title>{escape(it['title'])}</title>
      <itunes:author>{escape(it['show'])}</itunes:author>
      <description>{escape(notes)}</description>
      <link>{escape(it['page_url'] or it['audio_url'])}</link>
      <guid isPermaLink="false">{it['id']}</guid>
      <pubDate>{format_datetime(added)}</pubDate>
      <enclosure url="{escape(it['audio_url'])}" length="{it.get('bytes', 0)}" type="{_mime(it['audio_url'])}"/>
      {f'<itunes:duration>{mins}</itunes:duration>' if mins else ''}
      {f'<itunes:image href="{escape(it["image"])}"/>' if it.get('image') else ''}
    </item>""")
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="{ITUNES}">
  <channel>
    <title>{title}</title>
    <link>{escape(base_url)}</link>
    <description>Hand-picked daily listening, chosen by an AI curator.</description>
    <language>en-us</language>
    <itunes:author>Audio Curator</itunes:author>
    <itunes:block>Yes</itunes:block>
    <itunes:explicit>false</itunes:explicit>
    <lastBuildDate>{now}</lastBuildDate>
{chr(10).join(entries)}
  </channel>
</rss>
"""
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(xml, encoding="utf-8")

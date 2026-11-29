"""Claude picks the day's listening from the candidate pool."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import anthropic
from pydantic import BaseModel, Field

from .sources import Candidate

log = logging.getLogger(__name__)


class Pick(BaseModel):
    ref: int = Field(description="The [n] number of the chosen candidate")
    why: str = Field(description="The hook in at most 80 characters, so it fits two lines on a phone. A fragment, not a sentence: no 'This episode', no show or host names already in the title. E.g. 'How El Niño ripples from Peru\'s anchovies to your grocery bill'")
    topic: str = Field(description="Short topic label, e.g. 'DTC marketing', 'AI', 'News'")


class Picks(BaseModel):
    picks: list[Pick] = Field(description="Best first. Include extra backups beyond the requested count.")


SYSTEM = """You are a sharp, tasteful audio curator. Each day you choose what one person \
listens to in their car. You are given their profile, today's trending headlines, and a \
numbered pool of recently published podcast episodes and YouTube videos with the signals \
that surfaced them (chart rank, view counts, favorite show, search hit).

Choose for:
- Fit with the profile, and substance: specific, informed, well-made conversation or reporting.
- Timeliness: favor pieces about what is trending now, and breaking news when it matters.
- Audio-friendliness: skip things that depend on visuals (screen shares, reaction videos, \
"watch me" tutorials), trailers, ads, compilations, shorts and reuploads.
- Variety: mix topics and lengths across the set; avoid two picks from the same show or on \
the same story unless one is clearly exceptional.
- Popularity is a signal, not the goal. A niche gem that fits beats a viral clip that doesn't.

Never pick anything listed under "recently delivered" again, or a near-duplicate of it."""


def _line(i: int, c: Candidate) -> str:
    age = ""
    if c.published:
        hours = (datetime.now(timezone.utc) - c.published).total_seconds() / 3600
        age = f"{hours:.0f}h ago" if hours < 48 else f"{hours / 24:.0f}d ago"
    mins = f"{c.minutes:.0f}min" if c.minutes else "?min"
    return (f"[{i}] {c.kind.upper()} | {c.show} | {c.title} | {mins} | {age} | "
            f"{'; '.join(c.signals)}\n    {c.short()}")


def choose(cands: list[Candidate], headlines: list[str], cfg: dict, recent_titles: list[str]) -> list[tuple[Candidate, Pick]]:
    n = cfg.get("picks_per_day", 4)
    pool = "\n".join(_line(i, c) for i, c in enumerate(cands))
    prompt = f"""<profile>
{cfg['profile'].strip()}
</profile>

<trending_headlines>
{chr(10).join('- ' + h for h in headlines) or '(none)'}
</trending_headlines>

<recently_delivered>
{chr(10).join('- ' + t for t in recent_titles[-60:]) or '(none)'}
</recently_delivered>

<candidates>
{pool}
</candidates>

Choose today's {n} picks, best first, then add {n} backups in ranked order (I will use \
backups if a pick fails to download). Return {n * 2} picks in total."""

    try:
        client = anthropic.Anthropic()
    except anthropic.AnthropicError as e:
        raise SystemExit("No Anthropic credentials. Set ANTHROPIC_API_KEY "
                         "(locally: export it; on GitHub: add it as a repo secret).") from e
    resp = client.beta.messages.parse(
        model=cfg.get("model", "claude-opus-5-5"),
        max_tokens=16000,
        system=SYSTEM,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": "medium"},
        output_format=Picks,
        # If a safety classifier declines (unlikely here), rerun on a fallback model.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        raise RuntimeError(f"Claude returned no picks (stop_reason={resp.stop_reason})")
    u = resp.usage
    log.info("Claude usage: %s in / %s out tokens", u.input_tokens, u.output_tokens)

    out, seen = [], set()
    for p in resp.parsed_output.picks:
        if 0 <= p.ref < len(cands) and p.ref not in seen:
            seen.add(p.ref)
            out.append((cands[p.ref], p))
    return out

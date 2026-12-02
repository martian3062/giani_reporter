"""Market-trend signals and AI reel suggestions.

Signals, all free:
1. Google Trends daily trending searches (RSS) for TRENDS_GEO.
2. The newsroom's own scored news stories (research module).
3. This account's best-performing reels (from synced Instagram insights).

Muse ranks them against the niche and proposes reels. Without Muse, a
deterministic fallback still produces reviewable suggestions, labelled as such.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

import httpx

from .muse import MuseClient, MuseError
from .reels_config import ReelSettings
from .reels_store import ReelStore

GOOGLE_TRENDS_RSS = "https://trends.google.com/trending/rss?geo={geo}"

SYSTEM_PROMPT = """You are the content strategist for an Instagram Reels account.
Niche: {niche}.
You pick what to post from real trend signals and the account's own past results,
and you write prompts for an AI video generator that makes one 5-second vertical clip.

Rules:
- Only use the trends and stories provided. Never invent facts, numbers or quotes.
- Visuals must not depict real, identifiable people, celebrities, brand logos or trademarks.
- No on-screen text, captions or letters inside the visuals (the video model garbles text).
- image_prompt describes ONE striking vertical 9:16 still frame: subject, setting, lighting, style.
- motion_prompt describes 5 seconds of camera and subject motion starting from that frame.
- caption: 1-3 short lines, a hook first, no claims beyond the provided source, max 400 characters.
- hashtags: 3-6 relevant tags without the # sign.
- score: your predicted engagement from 1 to 10, honest, based on trend strength and past results.
Return ONLY JSON."""

SUGGEST_PROMPT = """Trend signals (Google Trends, {geo}):
{trends}

Newsroom stories (scored by the research desk):
{stories}

This account's best-performing recent posts:
{performance}

Propose exactly {count} reels, the most promising first. JSON format:
{{"reels": [{{"title": "...", "hook": "...", "concept": "why this works now, 1-2 sentences",
"trend_reference": "which signal above this is based on", "image_prompt": "...",
"motion_prompt": "...", "caption": "...", "hashtags": ["..."], "score": 7}}]}}"""

PROMPT_EXPAND = """The account owner wants a reel about:
"{prompt}"

Relevant trend signals right now:
{trends}

Turn it into exactly one reel. JSON format:
{{"reels": [{{"title": "...", "hook": "...", "concept": "...", "trend_reference": "the closest matching signal, or 'owner request'",
"image_prompt": "...", "motion_prompt": "...", "caption": "...", "hashtags": ["..."], "score": 7}}]}}"""


async def google_trends(geo: str, *, limit: int = 15, transport: httpx.AsyncBaseTransport | None = None) -> list[dict[str, Any]]:
    try:
        async with httpx.AsyncClient(timeout=12, transport=transport, follow_redirects=True) as client:
            response = await client.get(GOOGLE_TRENDS_RSS.format(geo=geo), headers={"User-Agent": "giani-reels/1.0"})
            response.raise_for_status()
        root = ET.fromstring(response.content)
    except (httpx.HTTPError, ET.ParseError):
        return []

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    items: list[dict[str, Any]] = []
    for item in root.iter():
        if local(item.tag) != "item":
            continue
        entry: dict[str, Any] = {"title": "", "traffic": "", "news": []}
        for child in item:
            name = local(child.tag)
            if name == "title":
                entry["title"] = (child.text or "").strip()
            elif name == "approx_traffic":
                entry["traffic"] = (child.text or "").strip()
            elif name == "news_item":
                for part in child:
                    if local(part.tag) == "news_item_title" and part.text:
                        entry["news"].append(part.text.strip())
        if entry["title"]:
            items.append(entry)
        if len(items) >= limit:
            break
    return items


def _format_trends(trends: list[dict[str, Any]]) -> str:
    if not trends:
        return "(no trend data available right now)"
    lines = []
    for t in trends:
        news = f" | headlines: {'; '.join(t['news'][:2])}" if t.get("news") else ""
        lines.append(f"- {t['title']} ({t.get('traffic') or 'n/a'} searches){news}")
    return "\n".join(lines)


def _format_stories(stories: list[Any]) -> str:
    if not stories:
        return "(none)"
    return "\n".join(
        f"- [{getattr(s, 'score', 0):.0f}] {getattr(s, 'title', '')} ({getattr(s, 'source', '')})"
        for s in stories
    )


def _format_performance(insights: list[dict[str, Any]]) -> str:
    ranked = sorted(insights, key=lambda r: (r.get("views") or 0) + 5 * (r.get("total_interactions") or 0), reverse=True)[:5]
    if not ranked:
        return "(no history yet)"
    return "\n".join(
        f"- {(r.get('caption') or '')[:90]!r}: {r.get('views', 0)} views, {r.get('total_interactions', 0)} interactions"
        for r in ranked
    )


def _clean(raw: dict[str, Any], settings: ReelSettings) -> dict[str, Any]:
    def text(key: str, limit: int) -> str:
        return str(raw.get(key) or "").strip()[:limit]

    hashtags = [str(h).lstrip("#").strip().replace(" ", "") for h in (raw.get("hashtags") or []) if str(h).strip()][:6]
    try:
        score = max(0.0, min(10.0, float(raw.get("score") or 0)))
    except (TypeError, ValueError):
        score = 0.0
    return {
        "title": text("title", 120) or "Untitled reel",
        "hook": text("hook", 200),
        "concept": text("concept", 500),
        "trend_reference": text("trend_reference", 200),
        "image_prompt": text("image_prompt", 1200),
        "video_prompt": text("motion_prompt", 800) or text("video_prompt", 800),
        "caption": text("caption", 400),
        "hashtags": hashtags,
        "score": score,
    }


def _fallback(trends: list[dict[str, Any]], stories: list[Any], count: int, settings: ReelSettings, prompt: str = "") -> list[dict[str, Any]]:
    """Deterministic ideas so the desk still works without Muse.

    Only the owner's prompt and the newsroom's own niche stories are used.
    Raw Google Trends titles are never turned into reels without Muse: they
    are often names of real people, which the visuals must not depict.
    """
    topics: list[tuple[str, str]] = []
    if prompt:
        topics.append((prompt, "owner request"))
    topics += [(getattr(s, "title", ""), f"newsroom story: {getattr(s, 'source', '')}") for s in stories]
    ideas = []
    for topic, reference in [t for t in topics if t[0]][:count]:
        ideas.append({
            "title": topic[:120],
            "hook": f"What's behind: {topic[:80]}?",
            "concept": "Fallback idea from trend data (Muse unavailable). Review before approving.",
            "trend_reference": reference,
            "image_prompt": (
                f"Cinematic vertical 9:16 editorial illustration about {topic[:160]}, "
                "abstract symbolic objects, dramatic soft lighting, rich colour, no text, no people's faces"
            ),
            "video_prompt": "Slow push-in camera move with gentle parallax and drifting light particles",
            "caption": f"{topic[:200]}\nWhat do you think?",
            "hashtags": ["ai", "technews", "trending"],
            "score": 0.0,
        })
    return ideas


class TrendEngine:
    def __init__(self, settings: ReelSettings, store: ReelStore, muse: MuseClient, list_stories):
        self.settings = settings
        self.store = store
        self.muse = muse
        self._list_stories = list_stories

    async def signals(self) -> dict[str, Any]:
        trends = await google_trends(self.settings.trends_geo)
        try:
            stories = [s for s in self._list_stories(limit=12) if not getattr(s, "is_demo", False)][:8]
        except Exception:
            stories = []
        insights = self.store.list_media_insights(limit=30)
        return {"trends": trends, "stories": stories, "insights": insights}

    async def suggest(self, *, prompt: str = "") -> tuple[list[dict[str, Any]], str, str]:
        """Return (ideas, source, warning). source is 'muse' or 'fallback'."""
        s = self.settings
        sig = await self.signals()
        count = 1 if prompt else s.suggestions_per_run
        try:
            if prompt:
                user = PROMPT_EXPAND.format(prompt=prompt[:600], trends=_format_trends(sig["trends"][:8]))
            else:
                user = SUGGEST_PROMPT.format(
                    geo=s.trends_geo,
                    trends=_format_trends(sig["trends"]),
                    stories=_format_stories(sig["stories"]),
                    performance=_format_performance(sig["insights"]),
                    count=count,
                )
            result = await self.muse.chat_json(
                SYSTEM_PROMPT.format(niche=s.niche), user, purpose="prompt" if prompt else "suggest"
            )
            raw = result.get("reels") if isinstance(result, dict) else result
            ideas = [_clean(item, s) for item in (raw or []) if isinstance(item, dict)][:count]
            if ideas:
                return ideas, "muse", ""
            warning = "Muse returned no usable ideas"
        except MuseError as exc:
            warning = str(exc)
        ideas = _fallback(sig["trends"], sig["stories"], count, s, prompt)
        if not ideas:
            warning += ". No newsroom stories to fall back on; refresh research or fix the Muse key."
        return ideas, "fallback", warning

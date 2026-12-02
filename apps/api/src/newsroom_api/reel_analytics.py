"""Instagram analytics sync for the dashboard.

Reel metrics follow Meta's current names: ``views`` replaced plays/impressions,
and ``reels_skip_rate`` and ``reposts`` are newer additions. Insight metrics
need the ``instagram_manage_insights`` permission. Without it, likes and
comments still sync from the media fields, and the missing permission is
reported in ``warnings`` instead of failing the sync.

Instagram rejects a whole request when one metric is unsupported, so the set
of metrics this account accepts is probed once per media type and cached.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from .config import Settings
from .instagram import InstagramClient, InstagramError
from .reels_store import ReelStore

REEL_METRICS = (
    "views", "reach", "likes", "comments", "shares", "saved", "total_interactions",
    "reposts", "follows", "profile_visits",
    "reels_skip_rate", "ig_reels_avg_watch_time", "ig_reels_video_view_total_time",
)
POST_METRICS = ("views", "reach", "likes", "comments", "shares", "saved", "total_interactions", "follows", "profile_visits")
ACCOUNT_METRICS = ("reach", "views", "follows_and_unfollows", "profile_links_taps", "website_clicks", "accounts_engaged", "profile_views")

_STATE_KEY = "instagram.supported_metrics"


def _value(row: dict[str, Any]) -> float:
    total = row.get("total_value")
    if isinstance(total, dict):
        if isinstance(total.get("breakdowns"), list):
            # follows_and_unfollows: keep only the FOLLOWER side.
            for breakdown in total["breakdowns"]:
                for result in breakdown.get("results") or []:
                    if "FOLLOWER" in (result.get("dimension_values") or []):
                        return float(result.get("value") or 0)
        if total.get("value") is not None:
            return float(total["value"])
    points = row.get("values") or []
    return float(points[-1].get("value") or 0) if points else 0.0


async def _insights(client: InstagramClient, media_id: str, metrics: tuple[str, ...]) -> dict[str, float]:
    body = await client._request("GET", f"{media_id}/insights", params={"metric": ",".join(metrics)})
    return {row.get("name"): _value(row) for row in body.get("data") or []}


async def _supported(client: InstagramClient, store: ReelStore, kind: str, media_id: str, wanted: tuple[str, ...]) -> tuple[tuple[str, ...], str]:
    """Metrics this account accepts for ``kind``; probed once, then cached."""
    cache = store.get_state(_STATE_KEY) or {}
    if kind in cache:
        return tuple(cache[kind]), ""
    try:
        await _insights(client, media_id, wanted)
        ok, note = wanted, ""
    except InstagramError as exc:
        if "permission" in str(exc).lower() or "(#10)" in str(exc):
            return (), "Instagram insights need the instagram_manage_insights permission"
        ok_list = []
        for metric in wanted:
            try:
                await _insights(client, media_id, (metric,))
                ok_list.append(metric)
            except InstagramError:
                continue
        ok = tuple(ok_list)
        missing = sorted(set(wanted) - set(ok))
        note = f"not offered for this account: {', '.join(missing)}" if missing else ""
    cache[kind] = list(ok)
    store.set_state(_STATE_KEY, cache)
    return ok, note


def _auto_tags(reel: dict[str, Any] | None, duration: int) -> dict[str, Any]:
    if not reel:
        return {}
    hook = (reel.get("hook") or "").strip()
    if hook.endswith("?"):
        hook_type = "Question"
    elif any(ch.isdigit() for ch in hook):
        hook_type = "Stat / Number"
    elif hook:
        hook_type = "Bold Claim"
    else:
        hook_type = ""
    return {
        "content_pillar": "Owner idea" if reel.get("origin") == "prompt" else "Trend news",
        "hook_type": hook_type,
        "audio_type": "AI generated",
        "duration_sec": duration,
    }


async def _account_day(client: InstagramClient, store: ReelStore, day: dt.date) -> tuple[dict[str, int], list[str]]:
    start = int(dt.datetime.combine(day, dt.time(), dt.timezone.utc).timestamp())
    values: dict[str, int] = {}
    problems: list[str] = []
    cache = store.get_state(_STATE_KEY) or {}
    metrics = cache.get("account", list(ACCOUNT_METRICS))
    usable = []
    for metric in metrics:
        params = {"metric": metric, "period": "day", "metric_type": "total_value", "since": str(start), "until": str(start + 86400)}
        if metric == "follows_and_unfollows":
            params["breakdown"] = "follow_type"
        try:
            body = await client._request("GET", f"{client.user_id}/insights", params=params)
        except InstagramError as exc:
            problems.append(f"{metric}: {exc}")
            continue
        usable.append(metric)
        for row in body.get("data") or []:
            name = "follows" if metric == "follows_and_unfollows" else metric
            values[name] = int(_value(row))
    if "account" not in cache and usable:
        cache["account"] = usable
        store.set_state(_STATE_KEY, cache)
    return values, problems


async def sync_analytics(app_settings: Settings, store: ReelStore, *, reel_duration: int = 5, backfill_days: int = 7) -> dict[str, Any]:
    if not app_settings.instagram_configured:
        return {"ok": False, "error": "Instagram keys are not set", "synced": 0}
    client = InstagramClient(app_settings)
    warnings: list[str] = []
    try:
        account = await client._request("GET", client.user_id, params={"fields": "username,followers_count,media_count"})
    except InstagramError as exc:
        return {"ok": False, "error": str(exc), "synced": 0}

    # Account-level daily numbers: today's follower count, plus complete past days.
    today = dt.datetime.now(dt.timezone.utc).date()
    have_days = {row["local_day"] for row in store.account_days((today - dt.timedelta(days=backfill_days)).isoformat())}
    account_problem = ""
    for offset in range(backfill_days, 0, -1):
        day = today - dt.timedelta(days=offset)
        if day.isoformat() in have_days and offset > 1:
            continue
        values, problems = await _account_day(client, store, day)
        account_problem = account_problem or (problems[0] if problems and not values else "")
        if values:
            store.upsert_account_snapshot(day=day.isoformat(), followers=account.get("followers_count", 0),
                                          media_count=account.get("media_count", 0), **values)
    store.upsert_account_snapshot(followers=account.get("followers_count", 0), media_count=account.get("media_count", 0))
    if account_problem:
        warnings.append(f"account insights: {account_problem}")

    reels = {r["ig_media_id"]: r for r in store.list_reels(("published",), limit=500) if r["ig_media_id"]}
    try:
        media = await client._request(
            "GET", f"{client.user_id}/media",
            params={"fields": "id,caption,media_type,media_product_type,permalink,timestamp,like_count,comments_count,thumbnail_url,media_url", "limit": "50"},
        )
    except InstagramError as exc:
        return {"ok": False, "error": str(exc), "synced": 0, "username": account.get("username", "")}

    synced = 0
    notes: set[str] = set()
    for item in media.get("data") or []:
        media_id = str(item.get("id") or "")
        if not media_id:
            continue
        is_reel = (item.get("media_product_type") or "") == "REELS"
        kind = "reel" if is_reel else "post"
        metrics, note = await _supported(client, store, kind, media_id, REEL_METRICS if is_reel else POST_METRICS)
        if note:
            notes.add(note)
        values: dict[str, float] = {}
        if metrics:
            try:
                values = await _insights(client, media_id, metrics)
            except InstagramError as exc:
                notes.add(str(exc))
        likes = int(values.get("likes", item.get("like_count") or 0))
        comments = int(values.get("comments", item.get("comments_count") or 0))
        reel = reels.get(media_id)
        store.upsert_media_insight({
            "media_id": media_id,
            "reel_id": reel["id"] if reel else "",
            "media_type": item.get("media_product_type") or item.get("media_type") or "",
            "caption": (item.get("caption") or "")[:500],
            "permalink": item.get("permalink") or "",
            "posted_at": item.get("timestamp") or "",
            "thumbnail_url": item.get("thumbnail_url") or (item.get("media_url") if item.get("media_type") == "IMAGE" else "") or "",
            "metrics_note": "; ".join(sorted(notes))[:300],
            "views": int(values.get("views", 0)),
            "reach": int(values.get("reach", 0)),
            "likes": likes,
            "comments": comments,
            "shares": int(values.get("shares", 0)),
            "saved": int(values.get("saved", 0)),
            "total_interactions": int(values.get("total_interactions", likes + comments)),
            "reposts": int(values.get("reposts", 0)),
            "follows": int(values.get("follows", 0)),
            "profile_visits": int(values.get("profile_visits", 0)),
            "skip_rate": float(values["reels_skip_rate"]) if "reels_skip_rate" in values else -1,
            "avg_watch_ms": int(values.get("ig_reels_avg_watch_time", 0)),
            "total_watch_ms": int(values.get("ig_reels_video_view_total_time", 0)),
            **_auto_tags(reel, reel_duration),
        })
        synced += 1
    if notes:
        warnings.append("post insights: " + "; ".join(sorted(notes)))
    return {"ok": True, "synced": synced, "username": account.get("username", ""), "warnings": warnings}

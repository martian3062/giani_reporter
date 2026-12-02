"""Instagram Reels dashboard: five layers computed from synced data.

1. Executive KPIs (vs the previous period of the same length)
2. Hook & retention    3. Engagement & virality
4. Business funnel     5. Reel-by-reel table with diagnostics

Formulas (per reel, and on totals for the account):
    Hook_Rate        = 100 - reels_skip_rate
    Watch_Ratio      = avg_watch_time_sec / video_duration_sec * 100
    Views_Per_Viewer = views / reach
    ERR              = (likes + comments + shares + saves + reposts) / reach * 100
    Share_Rate       = (shares + reposts) / views * 100
    Save_Rate        = saves / reach * 100
    Follow_Rate      = follows / reach * 100
    Link_CTR         = website_clicks / profile_visits * 100

Instagram keeps account insights for ~90 days; the SQLite tables keep them
for as long as the app runs, so long ranges work once history accumulates.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from .reels_store import ReelStore


def _pct(numerator: float, denominator: float) -> float | None:
    return round(numerator / denominator * 100, 2) if denominator else None


def _ratio(numerator: float, denominator: float) -> float | None:
    return round(numerator / denominator, 2) if denominator else None


def _change(current: float | None, previous: float | None) -> float | None:
    if current is None or previous in (None, 0):
        return None
    return round((current - previous) / previous * 100, 1)


def _parse(ts: str) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(ts.replace("Z", "+00:00").replace("+0000", "+00:00"))
    except (ValueError, AttributeError):
        return None


def reel_formulas(row: dict[str, Any]) -> dict[str, Any]:
    skip = row.get("skip_rate", -1)
    skip = None if skip is None or skip < 0 else float(skip)
    avg_watch_s = (row.get("avg_watch_ms") or 0) / 1000
    duration = row.get("duration_sec") or 0
    reach = row.get("reach") or 0
    views = row.get("views") or 0
    engaged = sum(row.get(k) or 0 for k in ("likes", "comments", "shares", "saved", "reposts"))
    return {
        "skip_rate": skip,
        "hook_rate": None if skip is None else round(100 - skip, 2),
        "avg_watch_s": round(avg_watch_s, 2) if avg_watch_s else None,
        "watch_ratio": _pct(avg_watch_s, duration) if avg_watch_s else None,
        "views_per_viewer": _ratio(views, reach),
        "err": _pct(engaged, reach),
        "share_rate": _pct((row.get("shares") or 0) + (row.get("reposts") or 0), views),
        "save_rate": _pct(row.get("saved") or 0, reach),
        "follow_rate": _pct(row.get("follows") or 0, reach),
        "link_ctr": _pct(row.get("website_clicks") or 0, row.get("profile_visits") or 0),
    }


def diagnose(row: dict[str, Any], f: dict[str, Any]) -> list[str]:
    """The cheat-sheet rules, applied to one reel."""
    out: list[str] = []
    skip, watch = f["skip_rate"], f["watch_ratio"]
    if skip is not None and skip > 50:
        out.append("Weak hook: over half skip in the first 3 seconds. Rework the opening visual or text.")
    if skip is not None and skip <= 50 and watch is not None and watch < 50:
        out.append("Strong hook, weak middle: viewers stay past 3 s but leave early. Tighten pacing or deliver the promise sooner.")
    if (row.get("views") or 0) >= 500 and (f["follow_rate"] or 0) < 0.5:
        out.append("Entertaining but not converting: high views, few follows. Sharpen positioning and add a follow CTA.")
    high_value = (f["save_rate"] or 0) >= 2 or (f["share_rate"] or 0) >= 2
    if high_value and (row.get("profile_visits") or 0) > 0 and (f["link_ctr"] or 0) < 1:
        out.append("High value, weak funnel: saves/shares are strong but few link taps. Add a clearer next step (comment-to-DM, direct CTA).")
    if watch is not None and watch >= 100:
        out.append("Replays: average watch time exceeds the reel length.")
    return out


def _length_bucket(seconds: int) -> str:
    if not seconds:
        return "Unknown"
    if seconds < 30:
        return "<30s"
    if seconds <= 60:
        return "30–60s"
    return "60s+"


def build_dashboard(store: ReelStore, *, days: int = 30, pillar: str = "all", media: str = "reels") -> dict[str, Any]:
    now = dt.datetime.now(dt.timezone.utc)
    start, prev_start = now - dt.timedelta(days=days), now - dt.timedelta(days=2 * days)
    rows = store.list_media_insights(limit=1000)
    if media == "reels":
        rows = [r for r in rows if (r.get("media_type") or "").upper() == "REELS"]
    pillars = sorted({r["content_pillar"] for r in rows if r.get("content_pillar")})
    if pillar != "all":
        rows = [r for r in rows if (r.get("content_pillar") or "Untagged") == pillar]

    def window(lo: dt.datetime, hi: dt.datetime) -> list[dict[str, Any]]:
        return [r for r in rows if (p := _parse(r.get("posted_at") or "")) and lo <= p < hi]

    current, previous = window(start, now), window(prev_start, start)
    account_now = store.account_days((start.date()).isoformat())
    account_prev = [d for d in store.account_days(prev_start.date().isoformat()) if d["local_day"] < start.date().isoformat()]

    def totals(items: list[dict[str, Any]], account: list[dict[str, Any]]) -> dict[str, float | None]:
        views = sum(r.get("views") or 0 for r in items)
        skips = [(r["skip_rate"], r.get("views") or 0) for r in items if (r.get("skip_rate") or -1) >= 0]
        weight = sum(w for _, w in skips)
        avg_skip = (sum(s * w for s, w in skips) / weight if weight else (sum(s for s, _ in skips) / len(skips))) if skips else None
        acct_follows = sum(d.get("follows") or 0 for d in account)
        acct_taps = sum(d.get("profile_links_taps") or 0 for d in account)
        return {
            "views": views,
            "reach": sum(r.get("reach") or 0 for r in items),
            "avg_skip_rate": round(avg_skip, 2) if avg_skip is not None else None,
            "new_follows": acct_follows or sum(r.get("follows") or 0 for r in items),
            "profile_link_taps": acct_taps or sum(r.get("website_clicks") or 0 for r in items),
            "reels": len(items),
        }

    cur, prev = totals(current, account_now), totals(previous, account_prev)
    kpis = {
        key: {"value": cur[key], "previous": prev[key], "change_pct": _change(cur[key], prev[key])}
        for key in ("views", "reach", "avg_skip_rate", "new_follows", "profile_link_taps", "reels")
    }

    # Row 2: views vs reach over time (account daily data, else by reel publish day).
    by_day: dict[str, dict[str, Any]] = {}
    for d in account_now:
        by_day[d["local_day"]] = {"day": d["local_day"], "views": d.get("views") or 0, "reach": d.get("reach") or 0, "source": "account"}
    if not any(v["views"] or v["reach"] for v in by_day.values()):
        by_day = {}
        for r in current:
            day = (r.get("posted_at") or "")[:10]
            e = by_day.setdefault(day, {"day": day, "views": 0, "reach": 0, "source": "reels"})
            e["views"] += r.get("views") or 0
            e["reach"] += r.get("reach") or 0
    series = sorted(by_day.values(), key=lambda e: e["day"])

    table = []
    for r in current:
        f = reel_formulas(r)
        table.append({
            "media_id": r["media_id"], "reel_id": r.get("reel_id", ""), "permalink": r.get("permalink", ""),
            "thumbnail_url": r.get("thumbnail_url", ""), "posted_at": r.get("posted_at", ""),
            "title": ((r.get("caption") or "").split("\n")[0] or "Untitled")[:90],
            "content_pillar": r.get("content_pillar") or "", "hook_type": r.get("hook_type") or "",
            "audio_type": r.get("audio_type") or "", "duration_sec": r.get("duration_sec") or 0,
            "is_boosted": bool(r.get("is_boosted")),
            **{k: r.get(k) or 0 for k in ("views", "reach", "likes", "comments", "shares", "saved", "reposts",
                                         "follows", "profile_visits", "website_clicks", "leads",
                                         "ad_spend", "attributed_revenue")},
            **f,
            "diagnostics": diagnose(r, f),
        })
    table.sort(key=lambda t: t["posted_at"], reverse=True)

    # Row 3: interactions by type, and performance by pillar / length.
    interactions = {k: sum(t[k] for t in table) for k in ("likes", "comments", "saved", "shares", "reposts")}
    groups: dict[str, dict[str, dict[str, Any]]] = {"pillar": {}, "length": {}}
    for t in table:
        for kind, key in (("pillar", t["content_pillar"] or "Untagged"), ("length", _length_bucket(t["duration_sec"]))):
            g = groups[kind].setdefault(key, {"name": key, "reels": 0, "views": 0, "reach": 0, "engaged": 0})
            g["reels"] += 1
            g["views"] += t["views"]
            g["reach"] += t["reach"]
            g["engaged"] += sum(t[k] for k in ("likes", "comments", "shares", "saved", "reposts"))
    breakdown = {
        kind: sorted(
            ({**g, "avg_views": round(g["views"] / g["reels"]), "err": _pct(g["engaged"], g["reach"])} for g in items.values()),
            key=lambda g: g["avg_views"], reverse=True,
        )
        for kind, items in groups.items()
    }

    # Row 4: funnel. Profile visits/link taps prefer account data; leads are manual.
    views = cur["views"] or 0
    profile_visits = sum(d.get("profile_views") or 0 for d in account_now) or sum(t["profile_visits"] for t in table)
    link_taps = (cur["profile_link_taps"] or 0) or sum(t["website_clicks"] for t in table)
    leads = sum(t["leads"] for t in table)
    funnel = [
        {"stage": "Views", "value": views, "pct_of_views": 100.0 if views else None, "step_pct": None},
        {"stage": "Profile visits", "value": profile_visits, "pct_of_views": _pct(profile_visits, views), "step_pct": _pct(profile_visits, views)},
        {"stage": "Link / bio taps", "value": link_taps, "pct_of_views": _pct(link_taps, views), "step_pct": _pct(link_taps, profile_visits)},
        {"stage": "Leads / sales", "value": leads, "pct_of_views": _pct(leads, views), "step_pct": _pct(leads, link_taps)},
    ]

    sums = {k: sum(t[k] for t in table) for k in ("views", "reach", "likes", "comments", "shares", "saved", "reposts", "follows", "profile_visits", "website_clicks")}
    sums.update(skip_rate=cur["avg_skip_rate"] if cur["avg_skip_rate"] is not None else -1,
                avg_watch_ms=(sum(t["avg_watch_s"] or 0 for t in table) / len(table) * 1000) if table else 0,
                duration_sec=(sum(t["duration_sec"] for t in table) / len(table)) if table else 0)
    account_formulas = reel_formulas(sums)

    latest = store.account_history(days=1)
    notes = sorted({r.get("metrics_note") for r in rows if r.get("metrics_note")})
    return {
        "range": {"days": days, "start": start.isoformat(), "end": now.isoformat(), "pillar": pillar, "media": media},
        "account": {"followers": latest[-1]["followers"] if latest else 0, "last_sync": latest[-1]["fetched_at"] if latest else ""},
        "pillars": pillars,
        "kpis": kpis,
        "formulas": account_formulas,
        "series": series,
        "retention": [{"title": t["title"][:28], "skip_rate": t["skip_rate"], "avg_watch_s": t["avg_watch_s"], "hook_rate": t["hook_rate"]} for t in reversed(table)],
        "interactions": interactions,
        "interactions_by_reel": [{"title": t["title"][:24], **{k: t[k] for k in ("likes", "comments", "saved", "shares", "reposts")}} for t in reversed(table)],
        "breakdown": breakdown,
        "funnel": funnel,
        "reels": table,
        "data_notes": notes,
    }

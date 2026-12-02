"""Instagram Reels dashboard: formulas, periods, funnel, tags, migration."""

from __future__ import annotations

import datetime as dt
import sqlite3

import pytest

from newsroom_api.insta_dashboard import build_dashboard, diagnose, reel_formulas
from newsroom_api.reels_store import ReelStore

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _iso(days_ago: float) -> str:
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%S+0000")


def _reel(media_id: str, days_ago: float, **metrics) -> dict:
    base = {"media_id": media_id, "media_type": "REELS", "caption": f"Reel {media_id}\nmore", "posted_at": _iso(days_ago),
            "permalink": f"https://instagram.com/reel/{media_id}"}
    return {**base, **metrics}


@pytest.fixture
def store(tmp_path) -> ReelStore:
    return ReelStore(tmp_path / "t.sqlite3", IST)


def test_formulas_match_the_spec():
    row = {"views": 1000, "reach": 800, "likes": 40, "comments": 8, "shares": 12, "saved": 16, "reposts": 4,
           "follows": 6, "profile_visits": 50, "website_clicks": 5, "skip_rate": 35.0, "avg_watch_ms": 12000,
           "duration_sec": 10}
    f = reel_formulas(row)
    assert f["hook_rate"] == 65.0                      # 100 - skip
    assert f["watch_ratio"] == 120.0                   # 12 s / 10 s
    assert f["views_per_viewer"] == 1.25               # 1000 / 800
    assert f["err"] == 10.0                            # (40+8+12+16+4) / 800
    assert f["share_rate"] == 1.6                      # (12+4) / 1000
    assert f["save_rate"] == 2.0                       # 16 / 800
    assert f["follow_rate"] == 0.75                    # 6 / 800
    assert f["link_ctr"] == 10.0                       # 5 / 50
    assert any("Replays" in d for d in diagnose(row, f))


def test_missing_metrics_stay_unknown_not_zero():
    f = reel_formulas({"views": 0, "reach": 0, "skip_rate": -1})
    assert f["hook_rate"] is None and f["err"] is None and f["watch_ratio"] is None


def test_diagnostics_follow_the_cheat_sheet():
    weak_hook = {"skip_rate": 62, "views": 100, "reach": 90}
    assert any("Weak hook" in d for d in diagnose(weak_hook, reel_formulas(weak_hook)))
    weak_middle = {"skip_rate": 20, "avg_watch_ms": 3000, "duration_sec": 15, "views": 100, "reach": 90}
    assert any("weak middle" in d for d in diagnose(weak_middle, reel_formulas(weak_middle)))
    no_follows = {"views": 5000, "reach": 4000, "follows": 2}
    assert any("not converting" in d for d in diagnose(no_follows, reel_formulas(no_follows)))


def test_dashboard_compares_periods_and_builds_funnel(store):
    store.upsert_media_insight(_reel("a", 3, views=1000, reach=800, likes=50, follows=8, profile_visits=40, skip_rate=30, content_pillar="Trend news", duration_sec=5))
    store.upsert_media_insight(_reel("b", 10, views=500, reach=400, likes=20, follows=2, profile_visits=10, skip_rate=60, content_pillar="Owner idea", duration_sec=45))
    store.upsert_media_insight(_reel("old", 40, views=750, reach=600, likes=10))  # previous 30-day window
    store.upsert_media_insight({**_reel("img", 2, views=9999), "media_type": "FEED"})  # not a reel
    store.update_media_tags("a", website_clicks=6, leads=2)

    d = build_dashboard(store, days=30)
    assert d["kpis"]["views"]["value"] == 1500 and d["kpis"]["views"]["previous"] == 750
    assert d["kpis"]["views"]["change_pct"] == 100.0
    assert d["kpis"]["avg_skip_rate"]["value"] == pytest.approx(40.0)  # view-weighted (30*1000 + 60*500) / 1500
    assert d["kpis"]["reels"]["value"] == 2
    stages = {s["stage"]: s for s in d["funnel"]}
    assert stages["Profile visits"]["value"] == 50 and stages["Link / bio taps"]["value"] == 6
    assert stages["Leads / sales"]["value"] == 2 and stages["Leads / sales"]["step_pct"] == pytest.approx(33.33)
    lengths = {g["name"]: g for g in d["breakdown"]["length"]}
    assert set(lengths) == {"<30s", "30–60s"}
    assert any("Weak hook" in x for r in d["reels"] if r["media_id"] == "b" for x in r["diagnostics"])

    only_trend = build_dashboard(store, days=30, pillar="Trend news")
    assert [r["media_id"] for r in only_trend["reels"]] == ["a"]


def test_sync_never_overwrites_hand_set_tags(store):
    store.upsert_media_insight(_reel("x", 1, views=10, content_pillar="Trend news", hook_type="Question", duration_sec=5))
    store.update_media_tags("x", content_pillar="Educational", duration_sec=30, leads=4)
    store.upsert_media_insight(_reel("x", 1, views=99, content_pillar="Trend news", hook_type="Question", duration_sec=5))
    row = store.update_media_tags("x")
    assert row["views"] == 99 and row["content_pillar"] == "Educational"
    assert row["duration_sec"] == 30 and row["leads"] == 4


def test_old_database_is_migrated_in_place(tmp_path):
    path = tmp_path / "old.sqlite3"
    c = sqlite3.connect(path)
    c.execute("""CREATE TABLE media_insights (media_id TEXT PRIMARY KEY, reel_id TEXT NOT NULL DEFAULT '',
        media_type TEXT NOT NULL DEFAULT '', caption TEXT NOT NULL DEFAULT '', permalink TEXT NOT NULL DEFAULT '',
        posted_at TEXT NOT NULL DEFAULT '', views INTEGER NOT NULL DEFAULT 0, reach INTEGER NOT NULL DEFAULT 0,
        likes INTEGER NOT NULL DEFAULT 0, comments INTEGER NOT NULL DEFAULT 0, shares INTEGER NOT NULL DEFAULT 0,
        saved INTEGER NOT NULL DEFAULT 0, total_interactions INTEGER NOT NULL DEFAULT 0, fetched_at TEXT NOT NULL)""")
    c.execute("INSERT INTO media_insights (media_id, media_type, views, fetched_at) VALUES ('keep', 'REELS', 7, 'x')")
    c.commit()
    c.close()
    store = ReelStore(path, IST)
    row = store.update_media_tags("keep", leads=1)
    assert row["views"] == 7 and row["leads"] == 1 and row["skip_rate"] == -1

"""A/B tests for reels: one variable changed, a primary metric, real statistics.

A test pairs reel A and reel B that differ in exactly one variable (hook,
caption or visual). Muse writes variant B by rewriting only that variable.
Both are approved together; after they are published, results come from the
synced Instagram insights.

Statistics: every metric is a proportion (successes / trials), compared with
a two-sided two-proportion z-test. A result is only called when both arms have
at least ``MIN_TRIALS`` trials and p < ``ALPHA``; otherwise the test reports
how many trials per arm it would need to detect a 20% relative lift with 80%
power. Instagram distributes each reel differently, so one test is evidence,
not proof: repeat a winning change before making it the default.
"""

from __future__ import annotations

import math
import uuid
from typing import Any

from .reels_store import ReelStore, utc_now

ALPHA = 0.05
POWER_Z = 0.8416           # 80% power
ALPHA_Z = 1.96             # two-sided 5%
MIN_TRIALS = 100
MDE_RELATIVE = 0.20

VARIABLES = {
    "hook": "the opening hook line and the first-frame idea (keep the topic, caption and visual style)",
    "caption": "the caption and hashtags only (keep the hook and visuals)",
    "visual": "the opening frame and motion prompts only (keep the hook and caption)",
}

# metric -> (label, successes, trials, trial unit)
METRICS = {
    "hook_rate": ("Hook rate (3-second hold)", lambda r: r["views"] * (1 - r["skip_rate"] / 100) if r.get("skip_rate", -1) >= 0 else None, lambda r: r["views"], "views"),
    "err": ("Engagement rate by reach", lambda r: sum(r.get(k) or 0 for k in ("likes", "comments", "shares", "saved", "reposts")), lambda r: r["reach"], "reach"),
    "share_rate": ("Share rate", lambda r: (r.get("shares") or 0) + (r.get("reposts") or 0), lambda r: r["views"], "views"),
    "save_rate": ("Save rate", lambda r: r.get("saved") or 0, lambda r: r["reach"], "reach"),
    "follow_rate": ("Follow rate", lambda r: r.get("follows") or 0, lambda r: r["reach"], "reach"),
}


def _phi(z: float) -> float:
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def required_per_arm(p_base: float, relative_lift: float = MDE_RELATIVE) -> int | None:
    """Trials per arm to detect ``relative_lift`` over ``p_base`` (alpha .05, power .8)."""
    p2 = min(0.999, p_base * (1 + relative_lift))
    if p_base <= 0 or p2 <= p_base:
        return None
    p_bar = (p_base + p2) / 2
    n = ((ALPHA_Z * math.sqrt(2 * p_bar * (1 - p_bar)) + POWER_Z * math.sqrt(p_base * (1 - p_base) + p2 * (1 - p2))) ** 2) / (p2 - p_base) ** 2
    return math.ceil(n)


def two_proportion(sa: float, na: float, sb: float, nb: float) -> dict[str, Any]:
    sa, sb = min(sa, na), min(sb, nb)
    pa, pb = (sa / na if na else 0.0), (sb / nb if nb else 0.0)
    out: dict[str, Any] = {"p_a": pa, "p_b": pb, "diff": pb - pa, "lift": ((pb - pa) / pa) if pa else None,
                           "z": None, "p_value": None, "ci95": None}
    if na <= 0 or nb <= 0:
        return out
    pooled = (sa + sb) / (na + nb)
    se_pooled = math.sqrt(pooled * (1 - pooled) * (1 / na + 1 / nb))
    se_diff = math.sqrt(pa * (1 - pa) / na + pb * (1 - pb) / nb)
    if se_pooled > 0:
        z = (pb - pa) / se_pooled
        out.update(z=z, p_value=2 * (1 - _phi(abs(z))))
    out["ci95"] = (pb - pa - ALPHA_Z * se_diff, pb - pa + ALPHA_Z * se_diff)
    return out


def verdict(stats: dict[str, Any], na: float, nb: float) -> tuple[str, str]:
    """Return (state, sentence)."""
    if min(na, nb) < MIN_TRIALS:
        return "collecting", f"Collecting data: each variant needs at least {MIN_TRIALS} trials (A {int(na)}, B {int(nb)})."
    p = stats["p_value"]
    if p is None:
        return "collecting", "Not enough variation to test yet."
    if p < ALPHA:
        winner = "B" if stats["diff"] > 0 else "A"
        lift = stats["lift"]
        lift_text = f" ({lift * 100:+.1f}% relative)" if lift is not None else ""
        return f"winner_{winner.lower()}", f"Variant {winner} wins (p = {p:.3f}){lift_text}."
    return "no_difference", f"No significant difference yet (p = {p:.2f}). Keep collecting or call it a tie."


class ABTests:
    def __init__(self, store: ReelStore):
        self.store = store
        self._ready = False

    def _init(self) -> None:
        if self._ready:
            return
        with self.store.connect() as c:
            c.execute(
                """CREATE TABLE IF NOT EXISTS experiments (
                    id TEXT PRIMARY KEY, created_at TEXT NOT NULL, name TEXT NOT NULL,
                    hypothesis TEXT NOT NULL DEFAULT '', variable TEXT NOT NULL, metric TEXT NOT NULL,
                    status TEXT NOT NULL, reel_a TEXT NOT NULL DEFAULT '', reel_b TEXT NOT NULL DEFAULT '',
                    media_a TEXT NOT NULL DEFAULT '', media_b TEXT NOT NULL DEFAULT '',
                    winner TEXT NOT NULL DEFAULT '', concluded_at TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT ''
                )"""
            )
        self._ready = True

    def create(self, **fields: Any) -> dict[str, Any]:
        self._init()
        record = {"id": f"exp_{uuid.uuid4().hex[:10]}", "created_at": utc_now(), "status": "draft", "hypothesis": "",
                  "reel_a": "", "reel_b": "", "media_a": "", "media_b": "", **fields}
        cols = list(record)
        with self.store.connect() as c:
            c.execute(f"INSERT INTO experiments ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})", [record[k] for k in cols])
        return self.get(record["id"])  # type: ignore[return-value]

    def update(self, exp_id: str, **fields: Any) -> dict[str, Any] | None:
        self._init()
        if fields:
            with self.store.connect() as c:
                c.execute(f"UPDATE experiments SET {', '.join(f'{k} = ?' for k in fields)} WHERE id = ?", [*fields.values(), exp_id])
        return self.get(exp_id)

    def get(self, exp_id: str) -> dict[str, Any] | None:
        self._init()
        with self.store.connect() as c:
            row = c.execute("SELECT * FROM experiments WHERE id = ?", (exp_id,)).fetchone()
        return dict(row) if row else None

    def list(self) -> list[dict[str, Any]]:
        self._init()
        with self.store.connect() as c:
            rows = c.execute("SELECT * FROM experiments ORDER BY created_at DESC").fetchall()
        return [self.with_results(dict(r)) for r in rows]

    def _media_for(self, exp: dict[str, Any], arm: str) -> dict[str, Any] | None:
        media_id = exp[f"media_{arm}"]
        if not media_id and exp[f"reel_{arm}"]:
            reel = self.store.get_reel(exp[f"reel_{arm}"])
            media_id = (reel or {}).get("ig_media_id", "")
        if not media_id:
            return None
        with self.store.connect() as c:
            row = c.execute("SELECT * FROM media_insights WHERE media_id = ?", (media_id,)).fetchone()
        return dict(row) if row else {"media_id": media_id, "views": 0, "reach": 0, "skip_rate": -1}

    def with_results(self, exp: dict[str, Any]) -> dict[str, Any]:
        label, succ, trials, unit = METRICS[exp["metric"]]
        arms: dict[str, Any] = {}
        for arm in ("a", "b"):
            reel = self.store.get_reel(exp[f"reel_{arm}"]) if exp[f"reel_{arm}"] else None
            media = self._media_for(exp, arm)
            s = succ(media) if media else None
            n = trials(media) if media else 0
            arms[arm] = {
                "reel": {k: reel[k] for k in ("id", "status", "title", "hook", "caption", "image_prompt", "video_prompt", "ig_permalink", "error")} if reel else None,
                "media_id": (media or {}).get("media_id", ""),
                "permalink": (media or {}).get("permalink", "") or (reel or {}).get("ig_permalink", ""),
                "successes": None if s is None else round(s, 2), "trials": n, "unit": unit,
                "rate": (s / n * 100) if (s is not None and n) else None,
            }
        a, b = arms["a"], arms["b"]
        result: dict[str, Any] = {"metric_label": label, "arms": arms}
        if a["successes"] is not None and b["successes"] is not None and a["trials"] and b["trials"]:
            stats = two_proportion(a["successes"], a["trials"], b["successes"], b["trials"])
            state, sentence = verdict(stats, a["trials"], b["trials"])
            base = stats["p_a"] or stats["p_b"]
            need = required_per_arm(base) if base else None
            result.update(
                p_value=stats["p_value"], z=stats["z"], lift=stats["lift"],
                diff_pp=stats["diff"] * 100,
                ci95_pp=[x * 100 for x in stats["ci95"]] if stats["ci95"] else None,
                state=state, verdict=sentence, needed_per_arm=need,
                more_needed=max(0, (need or 0) - int(min(a["trials"], b["trials"]))) if need else None,
            )
        else:
            published = sum(1 for arm in (a, b) if arm["media_id"])
            result.update(state="waiting", verdict=(
                "Waiting for both variants to be published and synced." if published < 2
                else "Waiting for insight data (sync Instagram)."
            ), p_value=None, lift=None, diff_pp=None, ci95_pp=None, needed_per_arm=None, more_needed=None)
        return {**exp, "results": result}

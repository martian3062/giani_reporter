"""SQLite storage for Reels: suggestions/jobs, the spend ledger, analytics.

Lives in the newsroom's SQLite file but in its own tables, so the newsroom
schema is untouched.

Reel lifecycle (``status``)::

    suggested --approve--> approved --> generating --> generated --> publishing
        |                                                               |
        +--reject--> rejected                     published / unclear / failed

``generated`` is also where a reel waits while Instagram publishing is
switched off (INSTAGRAM_PUBLISH_ENABLED=false).
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

ACTIVE_STATUSES = ("approved", "generating", "generated", "publishing", "unclear")
TERMINAL_STATUSES = ("published", "failed", "rejected")
ALL_STATUSES = ("suggested", *ACTIVE_STATUSES, *TERMINAL_STATUSES)

_REEL_COLUMNS = (
    "id", "created_at", "updated_at", "origin", "status", "title", "hook",
    "concept", "image_prompt", "video_prompt", "caption", "hashtags", "trend_reference",
    "rationale", "score", "user_prompt", "reasoning_source",
    "image_request_id", "image_url", "video_request_id", "video_url",
    "estimated_credits", "credits_spent", "ig_container_id", "ig_media_id", "ig_permalink",
    "error", "approved_at", "published_at", "attempts",
)


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class ReelStore:
    def __init__(self, database_path: Path, tz: dt.tzinfo):
        self.database_path = database_path
        self.tz = tz
        self._initialized = False

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        if not self._initialized:
            self.initialize()
        connection = sqlite3.connect(self.database_path, timeout=10, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 10000")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        """Create the tables on first use (not at import time)."""
        self._initialized = True
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS reels (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    origin TEXT NOT NULL,
                    status TEXT NOT NULL,
                    title TEXT NOT NULL,
                    hook TEXT NOT NULL DEFAULT '',
                    concept TEXT NOT NULL DEFAULT '',
                    image_prompt TEXT NOT NULL DEFAULT '',
                    video_prompt TEXT NOT NULL DEFAULT '',
                    caption TEXT NOT NULL DEFAULT '',
                    hashtags TEXT NOT NULL DEFAULT '[]',
                    trend_reference TEXT NOT NULL DEFAULT '',
                    rationale TEXT NOT NULL DEFAULT '',
                    score REAL NOT NULL DEFAULT 0,
                    user_prompt TEXT NOT NULL DEFAULT '',
                    reasoning_source TEXT NOT NULL DEFAULT '',
                    image_request_id TEXT NOT NULL DEFAULT '',
                    image_url TEXT NOT NULL DEFAULT '',
                    video_request_id TEXT NOT NULL DEFAULT '',
                    video_url TEXT NOT NULL DEFAULT '',
                    estimated_credits REAL NOT NULL DEFAULT 0,
                    credits_spent REAL NOT NULL DEFAULT 0,
                    ig_container_id TEXT NOT NULL DEFAULT '',
                    ig_media_id TEXT NOT NULL DEFAULT '',
                    ig_permalink TEXT NOT NULL DEFAULT '',
                    error TEXT NOT NULL DEFAULT '',
                    approved_at TEXT NOT NULL DEFAULT '',
                    published_at TEXT NOT NULL DEFAULT '',
                    attempts INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS reels_status ON reels(status);

                CREATE TABLE IF NOT EXISTS spend_ledger (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    service TEXT NOT NULL,
                    local_day TEXT NOT NULL,
                    local_month TEXT NOT NULL,
                    amount REAL NOT NULL,
                    state TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT '',
                    reel_id TEXT NOT NULL DEFAULT '',
                    request_id TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS spend_day ON spend_ledger(service, local_day);
                CREATE INDEX IF NOT EXISTS spend_month ON spend_ledger(service, local_month);

                CREATE TABLE IF NOT EXISTS media_insights (
                    media_id TEXT PRIMARY KEY,
                    reel_id TEXT NOT NULL DEFAULT '',
                    media_type TEXT NOT NULL DEFAULT '',
                    caption TEXT NOT NULL DEFAULT '',
                    permalink TEXT NOT NULL DEFAULT '',
                    posted_at TEXT NOT NULL DEFAULT '',
                    views INTEGER NOT NULL DEFAULT 0,
                    reach INTEGER NOT NULL DEFAULT 0,
                    likes INTEGER NOT NULL DEFAULT 0,
                    comments INTEGER NOT NULL DEFAULT 0,
                    shares INTEGER NOT NULL DEFAULT 0,
                    saved INTEGER NOT NULL DEFAULT 0,
                    total_interactions INTEGER NOT NULL DEFAULT 0,
                    fetched_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS account_snapshots (
                    local_day TEXT PRIMARY KEY,
                    followers INTEGER NOT NULL DEFAULT 0,
                    media_count INTEGER NOT NULL DEFAULT 0,
                    reach INTEGER NOT NULL DEFAULT 0,
                    views INTEGER NOT NULL DEFAULT 0,
                    profile_views INTEGER NOT NULL DEFAULT 0,
                    fetched_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS integration_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS automation_runs (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    ok INTEGER NOT NULL,
                    detail TEXT NOT NULL DEFAULT ''
                );
                """
            )
            self._migrate(c)

    # Columns added after the first release; ALTER TABLE keeps existing rows.
    _MEDIA_EXTRA = {
        "reposts": "INTEGER NOT NULL DEFAULT 0",
        "follows": "INTEGER NOT NULL DEFAULT 0",
        "profile_visits": "INTEGER NOT NULL DEFAULT 0",
        "skip_rate": "REAL NOT NULL DEFAULT -1",          # -1 = not reported
        "avg_watch_ms": "INTEGER NOT NULL DEFAULT 0",
        "total_watch_ms": "INTEGER NOT NULL DEFAULT 0",
        "thumbnail_url": "TEXT NOT NULL DEFAULT ''",
        "metrics_note": "TEXT NOT NULL DEFAULT ''",
        # Tags: auto-filled for autopilot reels, editable on the dashboard.
        "content_pillar": "TEXT NOT NULL DEFAULT ''",
        "hook_type": "TEXT NOT NULL DEFAULT ''",
        "audio_type": "TEXT NOT NULL DEFAULT ''",
        "duration_sec": "INTEGER NOT NULL DEFAULT 0",
        "is_boosted": "INTEGER NOT NULL DEFAULT 0",
        # Business numbers Instagram cannot know (UTM / shop / CRM), entered by hand.
        "website_clicks": "INTEGER NOT NULL DEFAULT 0",
        "leads": "INTEGER NOT NULL DEFAULT 0",
        "ad_spend": "REAL NOT NULL DEFAULT 0",
        "attributed_revenue": "REAL NOT NULL DEFAULT 0",
    }
    _ACCOUNT_EXTRA = {
        "follows": "INTEGER NOT NULL DEFAULT 0",
        "profile_links_taps": "INTEGER NOT NULL DEFAULT 0",
        "website_clicks": "INTEGER NOT NULL DEFAULT 0",
        "accounts_engaged": "INTEGER NOT NULL DEFAULT 0",
    }
    TAG_FIELDS = ("content_pillar", "hook_type", "audio_type", "duration_sec", "is_boosted",
                  "website_clicks", "leads", "ad_spend", "attributed_revenue")

    def _migrate(self, c: sqlite3.Connection) -> None:
        for table, extra in (("media_insights", self._MEDIA_EXTRA), ("account_snapshots", self._ACCOUNT_EXTRA)):
            have = {row["name"] for row in c.execute(f"PRAGMA table_info({table})").fetchall()}
            for column, ddl in extra.items():
                if column not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")

    # --- time helpers ------------------------------------------------------

    def local_day(self, when: dt.datetime | None = None) -> str:
        return (when or dt.datetime.now(dt.timezone.utc)).astimezone(self.tz).strftime("%Y-%m-%d")

    def local_month(self, when: dt.datetime | None = None) -> str:
        return (when or dt.datetime.now(dt.timezone.utc)).astimezone(self.tz).strftime("%Y-%m")

    # --- reels -------------------------------------------------------------

    @staticmethod
    def _row_to_reel(row: sqlite3.Row) -> dict[str, Any]:
        reel = dict(row)
        try:
            reel["hashtags"] = json.loads(reel.get("hashtags") or "[]")
        except ValueError:
            reel["hashtags"] = []
        return reel

    def create_reel(self, **fields: Any) -> dict[str, Any]:
        now = utc_now()
        record = {
            "id": f"reel_{uuid.uuid4().hex[:12]}",
            "created_at": now,
            "updated_at": now,
            "origin": "trend",
            "status": "suggested",
            "title": "Untitled reel",
        }
        record.update({k: v for k, v in fields.items() if k in _REEL_COLUMNS})
        record["hashtags"] = json.dumps(list(record.get("hashtags") or []))
        columns = ", ".join(record)
        marks = ", ".join("?" for _ in record)
        with self.connect() as c:
            c.execute(f"INSERT INTO reels ({columns}) VALUES ({marks})", list(record.values()))
        return self.get_reel(record["id"])  # type: ignore[return-value]

    def get_reel(self, reel_id: str) -> dict[str, Any] | None:
        with self.connect() as c:
            row = c.execute("SELECT * FROM reels WHERE id = ?", (reel_id,)).fetchone()
        return self._row_to_reel(row) if row else None

    def list_reels(self, statuses: tuple[str, ...] | None = None, limit: int = 100) -> list[dict[str, Any]]:
        query = "SELECT * FROM reels"
        params: list[Any] = []
        if statuses:
            query += f" WHERE status IN ({', '.join('?' for _ in statuses)})"
            params.extend(statuses)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        with self.connect() as c:
            rows = c.execute(query, params).fetchall()
        return [self._row_to_reel(row) for row in rows]

    def update_reel(self, reel_id: str, *, expect_status: str | tuple[str, ...] | None = None, **fields: Any) -> dict[str, Any] | None:
        """Update fields; with ``expect_status`` it is a compare-and-set.

        Returns the updated reel, or None when the status no longer matches
        (another worker already moved it), so a step never runs twice.
        """
        fields = {k: v for k, v in fields.items() if k in _REEL_COLUMNS and k != "id"}
        if "hashtags" in fields:
            fields["hashtags"] = json.dumps(list(fields["hashtags"] or []))
        fields["updated_at"] = utc_now()
        assignments = ", ".join(f"{k} = ?" for k in fields)
        params: list[Any] = list(fields.values())
        query = f"UPDATE reels SET {assignments} WHERE id = ?"
        params.append(reel_id)
        if expect_status is not None:
            expected = (expect_status,) if isinstance(expect_status, str) else expect_status
            query += f" AND status IN ({', '.join('?' for _ in expected)})"
            params.extend(expected)
        with self.connect() as c:
            changed = c.execute(query, params).rowcount
        return self.get_reel(reel_id) if changed else None

    def published_today(self) -> int:
        day = self.local_day()
        with self.connect() as c:
            rows = c.execute(
                "SELECT published_at FROM reels WHERE status = 'published' AND published_at != ''"
            ).fetchall()
        count = 0
        for row in rows:
            try:
                if self.local_day(dt.datetime.fromisoformat(row["published_at"])) == day:
                    count += 1
            except ValueError:
                continue
        return count

    def claim_post_slot(self, reel_id: str, limit: int) -> bool:
        """Atomically take one of today's Instagram post slots for ``reel_id``.

        A slot is used by every reel published today and by every reel already
        past the gate (``publishing`` / ``unclear``), so concurrent reels cannot
        both pass the check while one slot remains. The check and the move
        ``generated -> publishing`` share one ``BEGIN IMMEDIATE`` transaction.
        Returns False when the limit is reached or the reel is no longer
        ``generated`` (another worker has it).
        """
        if not self._initialized:
            self.initialize()
        connection = sqlite3.connect(self.database_path, timeout=10, isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA busy_timeout = 10000")
            connection.execute("BEGIN IMMEDIATE")
            day = self.local_day()
            used = 0
            for row in connection.execute(
                "SELECT status, published_at FROM reels WHERE status IN ('publishing', 'unclear', 'published')"
            ).fetchall():
                if row["status"] != "published":
                    used += 1
                    continue
                try:
                    if self.local_day(dt.datetime.fromisoformat(row["published_at"])) == day:
                        used += 1
                except ValueError:
                    continue
            if used >= limit:
                connection.execute("ROLLBACK")
                return False
            moved = connection.execute(
                "UPDATE reels SET status = 'publishing', ig_container_id = '', error = '', updated_at = ? "
                "WHERE id = ? AND status = 'generated'",
                (utc_now(), reel_id),
            ).rowcount
            if not moved:
                connection.execute("ROLLBACK")
                return False
            connection.execute("COMMIT")
            return True
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    def status_counts(self) -> dict[str, int]:
        with self.connect() as c:
            rows = c.execute("SELECT status, COUNT(*) AS n FROM reels GROUP BY status").fetchall()
        return {row["status"]: row["n"] for row in rows}

    # --- spend ledger --------------------------------------------------------
    # ``amount`` is USD for service "muse" and Higgsfield credits for "higgsfield".

    def record_spend(
        self,
        service: str,
        amount: float,
        *,
        state: str = "charged",
        detail: str = "",
        reel_id: str = "",
        request_id: str = "",
    ) -> str:
        entry_id = f"spend_{uuid.uuid4().hex[:12]}"
        with self.connect() as c:
            c.execute(
                """INSERT INTO spend_ledger
                   (id, created_at, service, local_day, local_month, amount, state, detail, reel_id, request_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (entry_id, utc_now(), service, self.local_day(), self.local_month(),
                 round(float(amount), 6), state, detail[:300], reel_id, request_id),
            )
        return entry_id

    def reserve_spend(
        self,
        service: str,
        amount: float,
        *,
        limit: float,
        day: str | None = None,
        month: str | None = None,
        month_limit: float | None = None,
        detail: str = "",
        reel_id: str = "",
    ) -> str | None:
        """Atomically check a cap and reserve ``amount`` against it.

        The read of current spend and the insert happen inside one
        ``BEGIN IMMEDIATE`` transaction, so concurrent callers (tasks or
        processes) cannot both pass the same check. Returns the ledger entry
        id, or None when the reservation would exceed ``limit``.
        """
        if not self._initialized:
            self.initialize()
        connection = sqlite3.connect(self.database_path, timeout=10, isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA busy_timeout = 10000")
            connection.execute("BEGIN IMMEDIATE")
            query = "SELECT COALESCE(SUM(amount), 0) AS total FROM spend_ledger WHERE service = ? AND state != 'refunded'"
            params: list[Any] = [service]
            if day:
                query += " AND local_day = ?"
                params.append(day)
            if month:
                query += " AND local_month = ?"
                params.append(month)
            spent = float(connection.execute(query, params).fetchone()["total"])
            if spent + amount > limit + 1e-9:
                connection.execute("ROLLBACK")
                return None
            if month_limit is not None:
                month_spent = float(connection.execute(
                    "SELECT COALESCE(SUM(amount), 0) AS total FROM spend_ledger "
                    "WHERE service = ? AND state != 'refunded' AND local_month = ?",
                    (service, self.local_month()),
                ).fetchone()["total"])
                if month_spent + amount > month_limit + 1e-9:
                    connection.execute("ROLLBACK")
                    return None
            entry_id = f"spend_{uuid.uuid4().hex[:12]}"
            connection.execute(
                """INSERT INTO spend_ledger
                   (id, created_at, service, local_day, local_month, amount, state, detail, reel_id, request_id)
                   VALUES (?, ?, ?, ?, ?, ?, 'reserved', ?, ?, '')""",
                (entry_id, utc_now(), service, self.local_day(), self.local_month(),
                 round(float(amount), 6), detail[:300], reel_id),
            )
            connection.execute("COMMIT")
            return entry_id
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    def finalize_spend(
        self,
        entry_id: str,
        *,
        state: str,
        amount: float | None = None,
        request_id: str | None = None,
        detail: str | None = None,
    ) -> None:
        """Settle a reservation: real amount, final state, provider request id."""
        fields: dict[str, Any] = {"state": state}
        if amount is not None:
            fields["amount"] = round(float(amount), 6)
        if request_id is not None:
            fields["request_id"] = request_id
        if detail is not None:
            fields["detail"] = detail[:300]
        assignments = ", ".join(f"{k} = ?" for k in fields)
        with self.connect() as c:
            c.execute(f"UPDATE spend_ledger SET {assignments} WHERE id = ?", [*fields.values(), entry_id])

    def settle_spend(self, request_id: str, state: str) -> None:
        """Turn a reservation into ``charged`` or ``refunded``."""
        if not request_id:
            return
        with self.connect() as c:
            c.execute(
                "UPDATE spend_ledger SET state = ? WHERE request_id = ? AND state = 'reserved'",
                (state, request_id),
            )

    def release_holds(self, reel_id: str) -> None:
        """Refund a reel's budget holds once it can no longer reach that step."""
        with self.connect() as c:
            c.execute(
                "UPDATE spend_ledger SET state = 'refunded' WHERE reel_id = ? AND state = 'reserved' AND request_id LIKE 'hold-%'",
                (reel_id,),
            )

    def spent(self, service: str, *, day: str | None = None, month: str | None = None) -> float:
        query = "SELECT COALESCE(SUM(amount), 0) AS total FROM spend_ledger WHERE service = ? AND state != 'refunded'"
        params: list[Any] = [service]
        if day:
            query += " AND local_day = ?"
            params.append(day)
        if month:
            query += " AND local_month = ?"
            params.append(month)
        with self.connect() as c:
            return float(c.execute(query, params).fetchone()["total"])

    def daily_spend(self, days: int = 30) -> list[dict[str, Any]]:
        with self.connect() as c:
            rows = c.execute(
                """SELECT local_day, service, SUM(amount) AS amount FROM spend_ledger
                   WHERE state != 'refunded' GROUP BY local_day, service
                   ORDER BY local_day DESC LIMIT ?""",
                (days * 2,),
            ).fetchall()
        by_day: dict[str, dict[str, Any]] = {}
        for row in rows:
            entry = by_day.setdefault(
                row["local_day"], {"day": row["local_day"], "muse_usd": 0.0, "higgsfield_credits": 0.0}
            )
            key = "muse_usd" if row["service"] == "muse" else "higgsfield_credits"
            entry[key] = round(float(row["amount"]), 4)
        return sorted(by_day.values(), key=lambda item: item["day"])

    # --- analytics -----------------------------------------------------------

    def upsert_media_insight(self, row: dict[str, Any]) -> None:
        """Metrics are refreshed on every sync; tags only fill empty slots,
        so anything set by hand on the dashboard is never overwritten."""
        metrics = (
            "reel_id", "media_type", "caption", "permalink", "posted_at", "thumbnail_url", "metrics_note",
            "views", "reach", "likes", "comments", "shares", "saved", "total_interactions",
            "reposts", "follows", "profile_visits", "skip_rate", "avg_watch_ms", "total_watch_ms",
        )
        tags = ("content_pillar", "hook_type", "audio_type", "duration_sec")
        text = {"reel_id", "media_type", "caption", "permalink", "posted_at", "thumbnail_url", "metrics_note",
                "content_pillar", "hook_type", "audio_type"}
        columns = ("media_id", *metrics, *tags)
        values = [row.get(col, "" if col in text else (-1 if col == "skip_rate" else 0)) for col in columns]
        fill_empty = [
            f"{col} = CASE WHEN media_insights.{col} IN ('', 0) THEN excluded.{col} ELSE media_insights.{col} END"
            for col in tags
        ]
        with self.connect() as c:
            c.execute(
                f"""INSERT INTO media_insights ({', '.join(columns)}, fetched_at)
                    VALUES ({', '.join('?' for _ in columns)}, ?)
                    ON CONFLICT(media_id) DO UPDATE SET
                    {', '.join(f'{col} = excluded.{col}' for col in metrics)},
                    {', '.join(fill_empty)},
                    fetched_at = excluded.fetched_at""",
                [*values, utc_now()],
            )

    def update_media_tags(self, media_id: str, **tags: Any) -> dict[str, Any] | None:
        fields = {k: v for k, v in tags.items() if k in self.TAG_FIELDS and v is not None}
        if fields:
            with self.connect() as c:
                c.execute(
                    f"UPDATE media_insights SET {', '.join(f'{k} = ?' for k in fields)} WHERE media_id = ?",
                    [*fields.values(), media_id],
                )
        with self.connect() as c:
            row = c.execute("SELECT * FROM media_insights WHERE media_id = ?", (media_id,)).fetchone()
        return dict(row) if row else None

    def list_media_insights(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as c:
            rows = c.execute(
                "SELECT * FROM media_insights ORDER BY posted_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def upsert_account_snapshot(self, *, day: str | None = None, **values: Any) -> None:
        columns = ("followers", "media_count", "reach", "views", "profile_views",
                   "follows", "profile_links_taps", "website_clicks", "accounts_engaged")
        row = [day or self.local_day(), *(int(values.get(col, 0) or 0) for col in columns), utc_now()]
        with self.connect() as c:
            c.execute(
                f"""INSERT INTO account_snapshots (local_day, {', '.join(columns)}, fetched_at)
                    VALUES ({', '.join('?' for _ in row)})
                    ON CONFLICT(local_day) DO UPDATE SET
                    {', '.join(f'{col} = excluded.{col}' for col in columns)},
                    fetched_at = excluded.fetched_at""",
                row,
            )

    def account_days(self, since_day: str) -> list[dict[str, Any]]:
        with self.connect() as c:
            rows = c.execute(
                "SELECT * FROM account_snapshots WHERE local_day >= ? ORDER BY local_day", (since_day,)
            ).fetchall()
        return [dict(row) for row in rows]

    def account_history(self, days: int = 30) -> list[dict[str, Any]]:
        with self.connect() as c:
            rows = c.execute(
                "SELECT * FROM account_snapshots ORDER BY local_day DESC LIMIT ?", (days,)
            ).fetchall()
        return [dict(row) for row in reversed(rows)]

    # --- integration state (OAuth tokens, MCP session details) -----------------

    def get_state(self, key: str) -> Any:
        with self.connect() as c:
            row = c.execute("SELECT value FROM integration_state WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else None

    def set_state(self, key: str, value: Any) -> None:
        with self.connect() as c:
            if value is None:
                c.execute("DELETE FROM integration_state WHERE key = ?", (key,))
                return
            c.execute(
                """INSERT INTO integration_state (key, value, updated_at) VALUES (?, ?, ?)
                   ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at""",
                (key, json.dumps(value), utc_now()),
            )

    # --- automation log --------------------------------------------------------

    def log_run(self, kind: str, ok: bool, detail: str = "") -> None:
        with self.connect() as c:
            c.execute(
                "INSERT INTO automation_runs (id, created_at, kind, ok, detail) VALUES (?, ?, ?, ?, ?)",
                (f"run_{uuid.uuid4().hex[:12]}", utc_now(), kind, int(ok), detail[:500]),
            )

    def recent_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.connect() as c:
            rows = c.execute(
                "SELECT * FROM automation_runs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [{**dict(row), "ok": bool(row["ok"])} for row in rows]

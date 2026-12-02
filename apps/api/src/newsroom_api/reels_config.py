"""Settings for the Reels autopilot: Muse reasoning, Higgsfield video, budgets.

Kept separate from ``config.Settings`` so the Reels feature can be configured,
tested and switched off without touching the newsroom's own settings.
Every external call in the Reels path is gated on a budget defined here.
"""

from __future__ import annotations

import datetime as dt
import os
from dataclasses import dataclass
from zoneinfo import ZoneInfo


def _str(name: str, default: str = "") -> str:
    value = os.getenv(name)
    return value.strip() if value is not None and value.strip() else default


def _float(name: str, default: float) -> float:
    try:
        return float(_str(name) or default)
    except ValueError:
        return default


def _int(name: str, default: int) -> int:
    try:
        return int(_str(name) or default)
    except ValueError:
        return default


def _bool(name: str, default: bool) -> bool:
    value = _str(name)
    if not value:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


@dataclass(slots=True)
class ReelSettings:
    # --- Meta Muse (OpenAI-compatible chat completions) -------------------
    muse_api_key: str = ""
    muse_base_url: str = "https://api.meta.ai/v1"
    muse_model: str = "muse-spark-1.3"
    # USD per million tokens. Check Meta's live price list and override.
    muse_input_price_per_m: float = 1.25
    muse_output_price_per_m: float = 4.25
    # Muse Spark is a reasoning model: thinking tokens count against this
    # limit, so it must leave room for the answer after the reasoning.
    muse_max_output_tokens: int = 6000
    # "low" keeps reasoning short (~$0.01 and ~15 s per idea run); "" omits it.
    muse_reasoning_effort: str = "low"
    reasoning_monthly_budget_usd: float = 30.0

    # --- Higgsfield via the owner's subscription (official MCP connector) --
    # Cheapest 5 s 9:16 model found by Higgsfield's own quotes (Nov 2026):
    # grok_video_v15_lite = 5 credits; kling_4_0_flash / wan2_6 = 7.5.
    higgsfield_model: str = "grok_video_v15_lite"
    higgsfield_video_duration: int = 5
    higgsfield_daily_credit_limit: float = 20.0
    # Hard cap per calendar month (IST), checked together with the daily cap.
    higgsfield_monthly_credit_limit: float = 20.0
    # Used only if Higgsfield's quote cannot be read.
    higgsfield_fallback_credits: float = 10.0

    # --- Suggestions --------------------------------------------------------
    niche: str = "AI and technology news"
    trends_geo: str = "IN"
    suggestions_per_run: int = 3
    caption_disclosure: str = "Made with AI."
    timezone: str = "Asia/Kolkata"

    # --- Access ------------------------------------------------------------
    dashboard_user: str = "operator"
    dashboard_password: str = ""
    # Shared secret n8n sends as X-Automation-Key. Never sent to the browser.
    automation_api_key: str = ""
    # Up to 3 sign-in accounts: "email=pbkdf2hash;email=pbkdf2hash" (scripts/dashboard_users.py).
    dashboard_accounts: str = ""
    # Signs session cookies. Falls back to a value derived from AUTOMATION_API_KEY.
    session_secret: str = ""
    # True on Railway. Without a password the API then refuses to serve.
    require_auth: bool = False

    # --- Hosting budget (display + alerting only; Railway bills) -----------
    hosting_total_budget_usd: float = 5.0
    hosting_app_budget_usd: float = 2.0
    hosting_n8n_budget_usd: float = 2.0

    # --- Pipeline timing -----------------------------------------------------
    poll_interval_seconds: float = 6.0
    run_timeout_seconds: float = 1500.0

    def __post_init__(self) -> None:
        self.muse_base_url = self.muse_base_url.rstrip("/")

    @classmethod
    def from_env(cls) -> "ReelSettings":
        on_railway = bool(os.getenv("RAILWAY_ENVIRONMENT") or os.getenv("RAILWAY_PROJECT_ID"))
        return cls(
            muse_api_key=_str("MUSE_API_KEY"),
            muse_base_url=_str("MUSE_BASE_URL", "https://api.meta.ai/v1"),
            muse_model=_str("MUSE_MODEL", "muse-spark-1.3"),
            muse_input_price_per_m=_float("MUSE_INPUT_PRICE_PER_M", 1.25),
            muse_output_price_per_m=_float("MUSE_OUTPUT_PRICE_PER_M", 4.25),
            muse_max_output_tokens=_int("MUSE_MAX_OUTPUT_TOKENS", 6000),
            muse_reasoning_effort=_str("MUSE_REASONING_EFFORT", "low"),
            reasoning_monthly_budget_usd=_float("REASONING_MONTHLY_BUDGET_USD", 30.0),
            higgsfield_model=_str("HIGGSFIELD_MODEL", "grok_video_v15_lite"),
            higgsfield_video_duration=_int("HIGGSFIELD_VIDEO_DURATION", 5),
            higgsfield_daily_credit_limit=_float("HIGGSFIELD_DAILY_CREDIT_LIMIT", 20.0),
            higgsfield_monthly_credit_limit=_float("HIGGSFIELD_MONTHLY_CREDIT_LIMIT", 20.0),
            higgsfield_fallback_credits=_float("HIGGSFIELD_FALLBACK_CREDITS", 10.0),
            niche=_str("REELS_NICHE", "AI and technology news"),
            trends_geo=_str("TRENDS_GEO", "IN"),
            suggestions_per_run=max(1, min(_int("REELS_SUGGESTIONS_PER_RUN", 3), 6)),
            caption_disclosure=_str("REELS_CAPTION_DISCLOSURE", "Made with AI."),
            timezone=_str("REELS_TIMEZONE", "Asia/Kolkata"),
            dashboard_user=_str("DASHBOARD_USER", "operator"),
            dashboard_password=_str("DASHBOARD_PASSWORD"),
            automation_api_key=_str("AUTOMATION_API_KEY"),
            dashboard_accounts=_str("DASHBOARD_ACCOUNTS"),
            session_secret=_str("SESSION_SECRET"),
            require_auth=_bool("REQUIRE_AUTH", on_railway),
            hosting_total_budget_usd=_float("HOSTING_TOTAL_BUDGET_USD", 5.0),
            hosting_app_budget_usd=_float("HOSTING_APP_BUDGET_USD", 2.0),
            hosting_n8n_budget_usd=_float("HOSTING_N8N_BUDGET_USD", 2.0),
            poll_interval_seconds=_float("REELS_POLL_INTERVAL_SECONDS", 6.0),
            run_timeout_seconds=_float("REELS_RUN_TIMEOUT_SECONDS", 1500.0),
        )

    # --- derived -----------------------------------------------------------

    @property
    def tz(self) -> dt.tzinfo:
        try:
            return ZoneInfo(self.timezone)
        except Exception:
            # No tz database (e.g. Windows without tzdata): IST has no DST.
            if self.timezone == "Asia/Kolkata":
                return dt.timezone(dt.timedelta(hours=5, minutes=30), "IST")
            return dt.timezone.utc

    @property
    def muse_configured(self) -> bool:
        return bool(self.muse_api_key and self.muse_base_url and self.muse_model)

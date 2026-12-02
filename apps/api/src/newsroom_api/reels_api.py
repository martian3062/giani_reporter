"""HTTP routes for the Reels autopilot, the access gate, and the dashboard.

Access gate:
* The browser signs in once with HTTP Basic (DASHBOARD_USER / DASHBOARD_PASSWORD).
* n8n authenticates with the ``X-Automation-Key`` header (AUTOMATION_API_KEY).
* ``/api/health`` and ``/api/public/media/*`` stay open; Railway's health check
  and Instagram's media fetcher carry no credentials.
* With REQUIRE_AUTH (default on Railway) and no password set, everything else
  answers 503: the service fails closed rather than exposing the Approve button.
"""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
from pathlib import Path
from urllib.parse import quote
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from .ab_tests import METRICS, VARIABLES, ABTests
from .auth import COOKIE_NAME, SESSION_SECONDS, Authenticator, parse_accounts
from .config import Settings
from .higgsfield_mcp import HiggsfieldMCP, HiggsfieldMCPError, HiggsfieldVideo
from .muse import MuseClient, MuseError
from .insta_dashboard import build_dashboard
from .reel_analytics import sync_analytics
from .reel_pipeline import ReelPipeline
from .reels_config import ReelSettings
from .reels_store import ACTIVE_STATUSES, ALL_STATUSES, ReelStore

OPEN_PREFIXES = ("/api/health", "/api/public/media/", "/api/auth/")


class MediaTags(BaseModel):
    content_pillar: str | None = Field(default=None, max_length=60)
    hook_type: str | None = Field(default=None, max_length=60)
    audio_type: str | None = Field(default=None, max_length=40)
    duration_sec: int | None = Field(default=None, ge=0, le=3600)
    is_boosted: bool | None = None
    website_clicks: int | None = Field(default=None, ge=0)
    leads: int | None = Field(default=None, ge=0)
    ad_spend: float | None = Field(default=None, ge=0)
    attributed_revenue: float | None = Field(default=None, ge=0)


class LoginBody(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=200)


class ExperimentBody(BaseModel):
    reel_id: str = Field(min_length=3, max_length=40)
    variable: str = Field(pattern="^(hook|caption|visual)$")
    metric: str = Field(pattern="^(hook_rate|err|share_rate|save_rate|follow_rate)$")
    name: str = Field(default="", max_length=120)
    hypothesis: str = Field(default="", max_length=400)


class LinkExperimentBody(BaseModel):
    media_a: str = Field(min_length=3, max_length=40)
    media_b: str = Field(min_length=3, max_length=40)
    variable: str = Field(default="hook", pattern="^(hook|caption|visual|other)$")
    metric: str = Field(pattern="^(hook_rate|err|share_rate|save_rate|follow_rate)$")
    name: str = Field(min_length=2, max_length=120)
    hypothesis: str = Field(default="", max_length=400)


class ConcludeBody(BaseModel):
    winner: str = Field(pattern="^(a|b|tie)$")
    notes: str = Field(default="", max_length=400)


VARIANT_PROMPT = """You are running an A/B test on an Instagram Reel. Change ONLY {what}.
Everything else must stay identical, so the test isolates one variable.
Make variant B a genuinely different, plausible alternative (not a paraphrase).
Same rules as before: no real identifiable people, no logos, no on-screen text in visuals, no invented facts.

Variant A:
{reel}

Return ONLY JSON with the same keys: {{"title": "...", "hook": "...", "caption": "...", "hashtags": ["..."],
"image_prompt": "...", "motion_prompt": "..."}}"""


class PromptBody(BaseModel):
    prompt: str = Field(min_length=3, max_length=600)


def _authorized(request: Request, rs: ReelSettings, auth: Authenticator) -> bool:
    key = request.headers.get("x-automation-key", "")
    if rs.automation_api_key and key and secrets.compare_digest(key, rs.automation_api_key):
        return True
    if auth.read(request.cookies.get(COOKIE_NAME)):
        return True
    header = request.headers.get("authorization", "")
    # The shared operator password only works until the email accounts exist.
    if not auth.enabled and rs.dashboard_password and header.lower().startswith("basic "):
        try:
            user, _, password = base64.b64decode(header[6:]).decode("utf-8").partition(":")
        except (ValueError, UnicodeDecodeError):
            return False
        return secrets.compare_digest(user, rs.dashboard_user) and secrets.compare_digest(password, rs.dashboard_password)
    return False


def register_reels(api: FastAPI, app_settings: Settings, repository: Any, rs: ReelSettings) -> None:
    store = ReelStore(Path(app_settings.database_path), rs.tz)
    muse = MuseClient(rs, store)
    mcp = HiggsfieldMCP(store)
    pipeline = ReelPipeline(app_settings, rs, store, mcp)
    from .trends import TrendEngine

    engine = TrendEngine(rs, store, muse, repository.list_stories)
    api.state.reel_store = store
    api.state.reel_pipeline = pipeline
    api.state.higgsfield = mcp
    api.state.trend_engine = engine
    secret = rs.session_secret or (
        hashlib.sha256(f"session:{rs.automation_api_key}".encode()).hexdigest() if rs.automation_api_key else ""
    )
    auth = Authenticator(parse_accounts(rs.dashboard_accounts), secret, secure_cookie=rs.require_auth)
    api.state.auth = auth

    # --- access gate -------------------------------------------------------------

    @api.middleware("http")
    async def access_gate(request: Request, call_next):
        path = request.url.path
        # Only the API holds data. The app shell (login page, JS, CSS) is public.
        if request.method == "OPTIONS" or not path.startswith("/api") or path.startswith(OPEN_PREFIXES):
            return await call_next(request)
        if not auth.enabled and not rs.dashboard_password and not rs.automation_api_key:
            if rs.require_auth:
                return JSONResponse(
                    {"detail": "Set DASHBOARD_ACCOUNTS and AUTOMATION_API_KEY before this service can be used."},
                    status_code=503,
                )
            return await call_next(request)
        if _authorized(request, rs, auth):
            return await call_next(request)
        return JSONResponse({"detail": "Sign in required"}, status_code=401)

    # --- sign-in -----------------------------------------------------------------

    @api.post("/api/auth/login")
    def login(body: LoginBody, request: Request, response: Response) -> dict[str, Any]:
        if not auth.enabled:
            raise HTTPException(503, "No dashboard accounts are configured (DASHBOARD_ACCOUNTS).")
        client = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (request.client.host if request.client else "?")
        token, reason = auth.login(body.email, body.password, client)
        if not token:
            store.log_run("login", False, f"failed sign-in for {body.email.strip().lower()[:80]}")
            raise HTTPException(401, reason)
        response.set_cookie(
            COOKIE_NAME, token, max_age=SESSION_SECONDS, httponly=True,
            secure=auth.secure_cookie, samesite="lax", path="/",
        )
        store.log_run("login", True, f"{body.email.strip().lower()[:80]} signed in")
        return {"email": body.email.strip().lower()}

    @api.post("/api/auth/logout")
    def logout(response: Response) -> dict[str, bool]:
        response.delete_cookie(COOKIE_NAME, path="/")
        return {"ok": True}

    @api.get("/api/auth/me")
    def me(request: Request) -> dict[str, Any]:
        email = auth.read(request.cookies.get(COOKIE_NAME))
        if email:
            return {"email": email, "accounts_configured": True}
        if not auth.enabled and not rs.require_auth:
            return {"email": "local", "accounts_configured": False}  # local dev without accounts
        raise HTTPException(401, "Sign in required")

    # --- helpers -----------------------------------------------------------------

    async def _create_from_ideas(prompt: str = "") -> dict[str, Any]:
        ideas, source, warning = await engine.suggest(prompt=prompt)
        created = [
            store.create_reel(origin="prompt" if prompt else "trend", user_prompt=prompt, reasoning_source=source, **idea)
            for idea in ideas
        ]
        store.log_run("prompt" if prompt else "suggest", bool(created), f"{len(created)} idea(s) via {source}. {warning}".strip())
        return {"created": created, "source": source, "warning": warning}

    def _readiness() -> dict[str, Any]:
        return {
            "muse": rs.muse_configured,
            "higgsfield": mcp.connected,
            "instagram": app_settings.instagram_configured,
            "instagram_publish_enabled": app_settings.instagram_publish_enabled,
            "r2": app_settings.s3_configured,
            "dashboard_password": bool(rs.dashboard_password),
            "automation_key": bool(rs.automation_api_key),
        }

    # --- reels ---------------------------------------------------------------------

    @api.get("/api/reels")
    def list_reels(status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        statuses = tuple(s for s in (status or "").split(",") if s in ALL_STATUSES) or None
        return store.list_reels(statuses, limit=max(1, min(limit, 200)))

    @api.post("/api/reels/suggest")
    async def suggest() -> dict[str, Any]:
        return await _create_from_ideas()

    @api.post("/api/reels/prompt")
    async def from_prompt(body: PromptBody) -> dict[str, Any]:
        return await _create_from_ideas(body.prompt.strip())

    @api.post("/api/reels/{reel_id}/approve")
    async def approve(reel_id: str) -> dict[str, Any]:
        from .reels_store import utc_now

        reel = store.update_reel(reel_id, expect_status="suggested", status="approved", approved_at=utc_now(), error="")
        if not reel:
            raise HTTPException(409, "Only a suggested reel can be approved")
        pipeline.start(reel_id)
        return reel

    @api.post("/api/reels/{reel_id}/reject")
    def reject(reel_id: str) -> dict[str, Any]:
        reel = store.update_reel(reel_id, expect_status="suggested", status="rejected")
        if not reel:
            raise HTTPException(409, "Only a suggested reel can be rejected")
        return reel

    @api.post("/api/reels/{reel_id}/cancel")
    def cancel(reel_id: str) -> dict[str, Any]:
        """Withdraw an approval before anything was generated (no credits spent)."""
        current = store.get_reel(reel_id)
        if not current or current["status"] != "approved" or current["video_request_id"]:
            raise HTTPException(409, "Only an approved reel that has not started generating can be cancelled")
        reel = store.update_reel(reel_id, expect_status="approved", status="rejected", error="Cancelled before generation")
        if not reel:
            raise HTTPException(409, "Reel changed, refresh and try again")
        return reel

    @api.post("/api/reels/{reel_id}/retry")
    async def retry(reel_id: str) -> dict[str, Any]:
        current = store.get_reel(reel_id)
        if not current or current["status"] != "failed":
            raise HTTPException(409, "Only a failed reel can be retried")
        target = "generated" if current["video_url"] else "approved"
        reel = store.update_reel(
            reel_id, expect_status="failed", status=target, error="",
            video_request_id="" if target == "approved" else current["video_request_id"],
            ig_container_id="",
        )
        if not reel:
            raise HTTPException(409, "Reel changed, refresh and try again")
        pipeline.start(reel_id)
        return reel

    @api.post("/api/reels/tick")
    async def tick() -> dict[str, Any]:
        result = await pipeline.tick()
        store.log_run("tick", True, f"{result['active']} active, {result['steps']} step(s)")
        return result

    # --- Higgsfield connection (owner's own subscription) ------------------------------

    def _callback_url(request: Request) -> str:
        base = (app_settings.public_base_url or str(request.base_url)).rstrip("/")
        return f"{base}/api/higgsfield/callback"

    @api.get("/api/higgsfield/status")
    async def higgsfield_status() -> dict[str, Any]:
        info = {**mcp.connection_info(), "model": rs.higgsfield_model, "daily_credit_limit": rs.higgsfield_daily_credit_limit}
        info.pop("tools", None)
        if mcp.connected:
            try:
                balance = await HiggsfieldVideo(mcp).balance()
                info.update(credits=balance.get("credits"), plan=balance.get("subscription_plan_type"))
            except HiggsfieldMCPError as exc:
                info.update(error=str(exc), needs_reconnect=exc.auth)
        return info

    @api.post("/api/higgsfield/connect")
    async def higgsfield_connect(request: Request) -> dict[str, str]:
        try:
            return {"authorize_url": await mcp.authorization_url(_callback_url(request))}
        except HiggsfieldMCPError as exc:
            raise HTTPException(502, str(exc)) from exc

    @api.get("/api/higgsfield/callback", include_in_schema=False)
    async def higgsfield_callback(code: str = "", state: str = "", error: str = "", error_description: str = ""):
        if error:
            return RedirectResponse(f"/reels?higgsfield=error&reason={quote((error_description or error)[:200])}", status_code=303)
        try:
            await mcp.complete_authorization(code, state)
            await mcp.list_tools()
        except HiggsfieldMCPError as exc:
            store.log_run("higgsfield-connect", False, str(exc))
            return RedirectResponse(f"/reels?higgsfield=error&reason={quote(str(exc)[:200])}", status_code=303)
        store.log_run("higgsfield-connect", True, "Connected with the owner's Higgsfield account")
        for reel in store.list_reels(("approved",), limit=20):
            pipeline.start(reel["id"])
        return RedirectResponse("/reels?higgsfield=connected", status_code=303)

    @api.post("/api/higgsfield/disconnect")
    def higgsfield_disconnect() -> dict[str, bool]:
        mcp.disconnect()
        store.log_run("higgsfield-disconnect", True, "Signed out of Higgsfield")
        return {"connected": False}

    # --- A/B tests -------------------------------------------------------------------

    experiments = ABTests(store)
    api.state.experiments = experiments

    @api.get("/api/experiments")
    def list_experiments() -> dict[str, Any]:
        return {
            "experiments": experiments.list(),
            "variables": VARIABLES,
            "metrics": {k: v[0] for k, v in METRICS.items()},
        }

    @api.post("/api/experiments")
    async def create_experiment(body: ExperimentBody) -> dict[str, Any]:
        reel_a = store.get_reel(body.reel_id)
        if not reel_a or reel_a["status"] != "suggested":
            raise HTTPException(409, "Start an A/B test from an idea that is still waiting for your yes")
        fields = {k: reel_a[k] for k in ("title", "hook", "caption", "hashtags", "image_prompt", "video_prompt")}
        prompt = VARIANT_PROMPT.format(what=VARIABLES[body.variable], reel={**fields, "motion_prompt": fields.pop("video_prompt")})
        try:
            raw = await muse.chat_json("You write precise A/B test variants for short-form video.", prompt, purpose="ab-variant")
        except MuseError as exc:
            raise HTTPException(502, f"Muse could not write variant B: {exc}") from exc
        if not isinstance(raw, dict):
            raise HTTPException(502, "Muse returned no variant")
        changed = {
            "hook": ("title", "hook", "image_prompt"),
            "caption": ("caption", "hashtags"),
            "visual": ("image_prompt", "video_prompt"),
        }[body.variable]
        variant = {k: reel_a[k] for k in ("title", "hook", "concept", "image_prompt", "video_prompt", "caption", "hashtags", "trend_reference", "score", "origin", "user_prompt")}
        for key in changed:
            source = raw.get("motion_prompt") if key == "video_prompt" else raw.get(key)
            if key == "hashtags" and isinstance(source, list):
                variant[key] = [str(t).lstrip("#").replace(" ", "") for t in source if str(t).strip()][:6]
            elif isinstance(source, str) and source.strip():
                variant[key] = source.strip()[:1200]
        reel_b = store.create_reel(**variant, reasoning_source="muse-variant")
        exp = experiments.create(
            name=body.name or f"{body.variable.title()} test: {reel_a['title'][:60]}",
            hypothesis=body.hypothesis, variable=body.variable, metric=body.metric,
            reel_a=reel_a["id"], reel_b=reel_b["id"],
        )
        store.log_run("ab-test", True, f"created {exp['id']} ({body.variable}, {body.metric})")
        return experiments.with_results(exp)

    @api.post("/api/experiments/link")
    def link_experiment(body: LinkExperimentBody) -> dict[str, Any]:
        if body.media_a == body.media_b:
            raise HTTPException(422, "Pick two different posts")
        exp = experiments.create(name=body.name, hypothesis=body.hypothesis, variable=body.variable,
                                 metric=body.metric, media_a=body.media_a, media_b=body.media_b, status="running")
        return experiments.with_results(exp)

    @api.post("/api/experiments/{exp_id}/approve")
    def approve_experiment(exp_id: str) -> dict[str, Any]:
        from .reels_store import utc_now as _now

        exp = experiments.get(exp_id)
        if not exp or exp["status"] != "draft":
            raise HTTPException(409, "Only a draft test can be approved")
        for arm in ("reel_a", "reel_b"):
            if store.update_reel(exp[arm], expect_status="suggested", status="approved", approved_at=_now(), error=""):
                pipeline.start(exp[arm])
        return experiments.with_results(experiments.update(exp_id, status="running"))  # type: ignore[arg-type]

    @api.post("/api/experiments/{exp_id}/discard")
    def discard_experiment(exp_id: str) -> dict[str, Any]:
        exp = experiments.get(exp_id)
        if not exp or exp["status"] != "draft":
            raise HTTPException(409, "Only a draft test can be discarded")
        for arm in ("reel_a", "reel_b"):
            store.update_reel(exp[arm], expect_status="suggested", status="rejected")
        return experiments.update(exp_id, status="discarded") or {}

    @api.post("/api/experiments/{exp_id}/conclude")
    def conclude_experiment(exp_id: str, body: ConcludeBody) -> dict[str, Any]:
        from .reels_store import utc_now as _now

        exp = experiments.get(exp_id)
        if not exp or exp["status"] != "running":
            raise HTTPException(409, "Only a running test can be concluded")
        return experiments.with_results(experiments.update(exp_id, status="concluded", winner=body.winner, notes=body.notes, concluded_at=_now()))  # type: ignore[arg-type]

    # --- analytics -------------------------------------------------------------------

    @api.get("/api/instagram/dashboard")
    def instagram_dashboard(days: int = 30, pillar: str = "all", media: str = "reels") -> dict[str, Any]:
        days = max(1, min(days, 730))
        return build_dashboard(store, days=days, pillar=pillar[:60], media="all" if media == "all" else "reels")

    @api.patch("/api/instagram/media/{media_id}")
    def tag_media(media_id: str, body: MediaTags) -> dict[str, Any]:
        tags = body.model_dump(exclude_none=True)
        if "is_boosted" in tags:
            tags["is_boosted"] = int(tags["is_boosted"])
        row = store.update_media_tags(media_id, **tags)
        if not row:
            raise HTTPException(404, "Unknown media id; sync Instagram first")
        return row

    @api.post("/api/analytics/sync")
    async def analytics_sync() -> dict[str, Any]:
        result = await sync_analytics(app_settings, store, reel_duration=rs.higgsfield_video_duration)
        store.log_run("analytics", bool(result.get("ok")), result.get("error") or "; ".join(result.get("warnings") or []) or f"{result.get('synced', 0)} posts")
        return result

    @api.get("/api/reels/dashboard")
    def dashboard() -> dict[str, Any]:
        for reel in store.list_reels(("generating", "publishing", "unclear"), limit=20):
            pipeline.start(reel["id"])
        posts = store.list_media_insights(limit=50)
        history = store.account_history(days=30)
        totals = {m: sum(int(p.get(m) or 0) for p in posts) for m in ("views", "reach", "likes", "comments", "shares", "saved", "total_interactions")}
        reach = totals["reach"] or 0
        hf_spent = pipeline.credits_spent_today()
        return {
            "readiness": _readiness(),
            "counts": {s: store.status_counts().get(s, 0) for s in ALL_STATUSES},
            "active": len(store.list_reels(ACTIVE_STATUSES, limit=200)),
            "published_today": store.published_today(),
            "daily_post_limit": app_settings.instagram_daily_post_limit,
            "budgets": {
                "higgsfield": {
                    "connected": mcp.connected,
                    "credits_used_today": round(hf_spent, 2),
                    "credit_limit": rs.higgsfield_daily_credit_limit,
                    "credits_used_month": round(pipeline.credits_spent_month(), 2),
                    "monthly_credit_limit": rs.higgsfield_monthly_credit_limit,
                    "model": rs.higgsfield_model,
                    "duration": rs.higgsfield_video_duration,
                },
                "reasoning": {
                    "usd_used_month": round(muse.month_spent(), 4),
                    "usd_limit": rs.reasoning_monthly_budget_usd,
                    "model": rs.muse_model,
                },
                "hosting": {
                    "total_usd": rs.hosting_total_budget_usd,
                    "app_usd": rs.hosting_app_budget_usd,
                    "n8n_usd": rs.hosting_n8n_budget_usd,
                },
            },
            "analytics": {
                "totals": totals,
                "engagement_rate": round(totals["total_interactions"] / reach * 100, 2) if reach else 0.0,
                "followers": history[-1]["followers"] if history else 0,
                "history": history,
                "top_posts": sorted(posts, key=lambda p: p.get("views") or 0, reverse=True)[:8],
                "posts": posts,
            },
            "spend_by_day": store.daily_spend(days=30),
            "runs": store.recent_runs(limit=15),
        }

    # --- dashboard (built React app) ----------------------------------------------------

    dist_value = os.getenv("NEWSROOM_WEB_DIST", "").strip()
    dist = Path(dist_value).resolve() if dist_value else None
    if dist and (dist / "index.html").is_file():

        @api.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(404)
            candidate = (dist / full_path).resolve()
            if full_path and candidate.is_file() and dist in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})

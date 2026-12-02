"""Approve-once Reels pipeline: Higgsfield (owner's subscription) -> Instagram Reel.

The operator's single "Yes, make it" click is the only human step. After it,
``step`` advances one reel by at most one external action and is safe to call
again at any time (n8n's tick, the in-process runner, a restart): every
transition is a compare-and-set on ``status``, so no step runs twice.

Spending guards, checked before any paid call:
* Higgsfield: Higgsfield's own quote must fit today's credit cap
  (HIGGSFIELD_DAILY_CREDIT_LIMIT) and the live account balance. The job is
  then submitted from that quote, so exactly the quoted request runs.
* Instagram: INSTAGRAM_PUBLISH_ENABLED must be true, and the daily post limit holds.

A publish whose answer never arrived is ``unclear``. It is resolved from the
container's own status, never by blindly re-posting.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time
from pathlib import Path
from typing import Any

import httpx

from .config import Settings
from .higgsfield_mcp import FAILED_STATES, HiggsfieldMCP, HiggsfieldMCPError, HiggsfieldVideo
from .instagram import InstagramClient, InstagramError
from .media_host import MediaHostError, _upload_to_s3
from .reels_config import ReelSettings
from .reels_store import ACTIVE_STATUSES, ReelStore, utc_now

log = logging.getLogger("giani.reels")

WAITING = False
PROGRESSED = True


def build_caption(reel: dict[str, Any], settings: ReelSettings) -> str:
    parts = [reel.get("caption", "").strip()]
    if settings.caption_disclosure:
        parts.append(settings.caption_disclosure)
    tags = " ".join(f"#{t}" for t in (reel.get("hashtags") or [])[:10])
    if tags:
        parts.append(tags)
    return "\n\n".join(p for p in parts if p)[:2200]


def video_prompt(reel: dict[str, Any]) -> str:
    """One text-to-video prompt from the planned opening frame and motion."""
    frame = (reel.get("image_prompt") or reel.get("title") or "").strip().rstrip(".")
    motion = (reel.get("video_prompt") or "slow cinematic push-in").strip().rstrip(".")
    return f"{frame}. {motion}. Vertical 9:16, no on-screen text, no logos."[:1800]


class ReelPipeline:
    def __init__(self, app_settings: Settings, settings: ReelSettings, store: ReelStore, mcp: HiggsfieldMCP):
        self.app_settings = app_settings
        self.settings = settings
        self.store = store
        self.mcp = mcp
        self._budget_lock = asyncio.Lock()
        self._running: set[str] = set()
        self.video_factory = lambda: HiggsfieldVideo(mcp)
        self.instagram_factory = lambda: InstagramClient(app_settings)

    # --- budget -----------------------------------------------------------------

    def credits_spent_today(self) -> float:
        return self.store.spent("higgsfield", day=self.store.local_day())

    def credits_spent_month(self) -> float:
        return self.store.spent("higgsfield", month=self.store.local_month())

    def credits_left_today(self) -> float:
        return max(0.0, self.settings.higgsfield_daily_credit_limit - self.credits_spent_today())

    def _note(self, reel: dict[str, Any], message: str) -> None:
        if reel.get("error") != message:
            self.store.update_reel(reel["id"], error=message)

    def _fail(self, reel_id: str, message: str) -> bool:
        reel = self.store.get_reel(reel_id) or {}
        if reel.get("video_request_id"):
            self.store.settle_spend(reel["video_request_id"], "refunded")
        self.store.update_reel(reel_id, status="failed", error=message)
        return PROGRESSED

    # --- one step -----------------------------------------------------------------

    async def step(self, reel_id: str) -> bool:
        reel = self.store.get_reel(reel_id)
        if not reel or reel["status"] not in ACTIVE_STATUSES:
            return WAITING
        handler = getattr(self, f"_step_{reel['status']}")
        try:
            return await handler(reel)
        except HiggsfieldMCPError as exc:
            if exc.auth:
                self._note(reel, f"Waiting for Higgsfield: {exc}")
                return WAITING
            if exc.retryable:
                self._note(reel, f"Higgsfield busy, will retry: {exc}")
                return WAITING
            return self._fail(reel_id, str(exc))
        except InstagramError as exc:
            if exc.ambiguous and reel["status"] == "publishing":
                self.store.update_reel(reel_id, expect_status="publishing", status="unclear", error=f"Publish answer unclear, verifying: {exc}")
                return PROGRESSED
            if exc.ambiguous:
                self._note(reel, f"Instagram unreachable, will retry: {exc}")
                return WAITING
            return self._fail(reel_id, f"Instagram: {exc}")

    async def _step_approved(self, reel: dict[str, Any]) -> bool:
        if not self.mcp.connected:
            self._note(reel, "Waiting for Higgsfield: press Connect Higgsfield on the Reels page.")
            return WAITING
        s = self.settings
        video = self.video_factory()
        params = video.params(s.higgsfield_model, video_prompt(reel), s.higgsfield_video_duration)
        async with self._budget_lock:
            try:
                credits, quote_ref = await video.quote(params)
            except HiggsfieldMCPError as exc:
                if exc.auth or exc.retryable:
                    raise
                credits, quote_ref = s.higgsfield_fallback_credits, ""
            balance = await video.balance()
            available = float(balance.get("credits") or 0)
            if credits > available:
                self._note(reel, f"Higgsfield balance too low: {available:g} credits left, this reel needs {credits:g}.")
                return WAITING
            # Check the daily and monthly caps and reserve in one atomic database step.
            entry = self.store.reserve_spend(
                "higgsfield", credits, limit=s.higgsfield_daily_credit_limit, day=self.store.local_day(),
                month_limit=s.higgsfield_monthly_credit_limit,
                detail=f"{s.higgsfield_model} {s.higgsfield_video_duration}s", reel_id=reel["id"],
            )
            if entry is None:
                month_used = self.credits_spent_month()
                if month_used + credits > s.higgsfield_monthly_credit_limit:
                    message = (
                        f"Monthly Higgsfield limit: {month_used:g} of {s.higgsfield_monthly_credit_limit:g} "
                        f"credits used this month, this reel needs {credits:g}. It waits for next month or a higher limit."
                    )
                else:
                    message = (
                        f"Daily Higgsfield limit: {self.credits_spent_today():g} of {s.higgsfield_daily_credit_limit:g} "
                        f"credits used, this reel needs {credits:g}. It starts automatically tomorrow."
                    )
                self._note(reel, message)
                return WAITING
            try:
                job_id = await video.submit(params, quote_ref)
            except HiggsfieldMCPError as exc:
                # A clear refusal spent nothing. A timeout may have started a job,
                # so its reservation keeps counting against today's cap.
                if not exc.retryable:
                    self.store.finalize_spend(entry, state="refunded", detail=f"submit refused: {exc}"[:300])
                raise
            self.store.finalize_spend(entry, state="reserved", request_id=job_id)
        self.store.update_reel(
            reel["id"], expect_status="approved", status="generating", video_request_id=job_id,
            estimated_credits=credits, error="", attempts=reel["attempts"] + 1,
        )
        return PROGRESSED

    async def _step_generating(self, reel: dict[str, Any]) -> bool:
        status, url, error = await self.video_factory().job(reel["video_request_id"])
        if status in FAILED_STATES:
            return self._fail(reel["id"], f"Higgsfield video {status}: {error or 'no detail'} (credits are refunded by Higgsfield)")
        if status != "completed":
            return WAITING
        if not url:
            raise HiggsfieldMCPError("Higgsfield finished without a video link")
        self.store.settle_spend(reel["video_request_id"], "charged")
        url = await self._host_video(reel["id"], url)
        self.store.update_reel(
            reel["id"], expect_status="generating", status="generated", video_url=url,
            credits_spent=reel["estimated_credits"], error="",
        )
        return PROGRESSED

    async def _host_video(self, reel_id: str, source_url: str) -> str:
        """Copy to R2/S3 when configured; otherwise Instagram fetches Higgsfield's link."""
        if not self.app_settings.s3_configured:
            return source_url
        target = Path(self.app_settings.data_dir) / "reels" / f"{reel_id}.mp4"
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            async with httpx.AsyncClient(timeout=120, follow_redirects=True) as client:
                response = await client.get(source_url)
                response.raise_for_status()
            target.write_bytes(response.content)
            return await _upload_to_s3(self.app_settings, target, f"reels/{reel_id}.mp4", "video/mp4")
        except (httpx.HTTPError, MediaHostError) as exc:
            log.warning("R2 copy failed for %s, using Higgsfield link: %s", reel_id, exc)
            return source_url
        finally:
            target.unlink(missing_ok=True)

    async def _step_generated(self, reel: dict[str, Any]) -> bool:
        a = self.app_settings
        if not a.instagram_configured:
            self._note(reel, "Video ready. Waiting for Instagram keys (INSTAGRAM_USER_ID / INSTAGRAM_ACCESS_TOKEN).")
            return WAITING
        if not a.instagram_publish_enabled:
            self._note(reel, "Video ready. Instagram posting is switched off (INSTAGRAM_PUBLISH_ENABLED=false).")
            return WAITING
        # Claim today's slot atomically BEFORE creating the container, so two reels
        # cannot both pass a count check while only one slot remains.
        if not self.store.claim_post_slot(reel["id"], a.instagram_daily_post_limit):
            current = self.store.get_reel(reel["id"])
            if current and current["status"] == "generated":
                self._note(reel, f"Video ready. Today's post limit ({a.instagram_daily_post_limit}) is reached; posts tomorrow.")
            return WAITING
        client = self.instagram_factory()
        try:
            container_id = await client.create_video_container(
                video_url=reel["video_url"], caption=build_caption(reel, self.settings), media_type="REELS", share_to_feed=True,
            )
        except BaseException:
            # No container was recorded: give the slot back so another reel can use it.
            self.store.update_reel(reel["id"], expect_status="publishing", status="generated")
            raise
        self.store.update_reel(reel["id"], expect_status="publishing", ig_container_id=container_id, error="")
        return PROGRESSED

    STALE_CLAIM_SECONDS = 120

    def _claim_is_stale(self, reel: dict[str, Any]) -> bool:
        try:
            updated = dt.datetime.fromisoformat(reel["updated_at"])
        except (ValueError, KeyError):
            return True
        return (dt.datetime.now(dt.timezone.utc) - updated).total_seconds() > self.STALE_CLAIM_SECONDS

    async def _step_publishing(self, reel: dict[str, Any]) -> bool:
        if not reel["ig_container_id"]:
            # A slot was claimed but no container was recorded (the process stopped in
            # between). Once the claim is clearly abandoned, release it for a retry.
            if self._claim_is_stale(reel):
                self.store.update_reel(reel["id"], expect_status="publishing", status="generated")
                return PROGRESSED
            return WAITING
        client = self.instagram_factory()
        state = await client.container_status(reel["ig_container_id"])
        if state in ("ERROR", "EXPIRED"):
            return self._fail(reel["id"], f"Instagram could not process the video ({state})")
        if state == "PUBLISHED":
            self.store.update_reel(reel["id"], expect_status="publishing", status="unclear")
            return PROGRESSED
        if state != "FINISHED":
            return WAITING
        media_id = await client.publish(reel["ig_container_id"])
        await self._mark_published(client, reel, media_id, expect="publishing")
        return PROGRESSED

    async def _step_unclear(self, reel: dict[str, Any]) -> bool:
        client = self.instagram_factory()
        state = await client.container_status(reel["ig_container_id"])
        if state == "FINISHED":
            # Not published yet: a container publishes at most once, so retrying is safe.
            media_id = await client.publish(reel["ig_container_id"])
            await self._mark_published(client, reel, media_id, expect="unclear")
            return PROGRESSED
        if state in ("ERROR", "EXPIRED"):
            return self._fail(reel["id"], f"Instagram container {state} after an unclear publish")
        if state == "PUBLISHED":
            marker = build_caption(reel, self.settings)[:60]
            for media in await client.recent_media(limit=15):
                if (media.get("caption") or "").startswith(marker):
                    await self._mark_published(client, reel, str(media["id"]), expect="unclear")
                    return PROGRESSED
            self._note(reel, "Instagram says it is published; looking for the post in your feed.")
        return WAITING

    async def _mark_published(self, client: InstagramClient, reel: dict[str, Any], media_id: str, *, expect: str) -> None:
        permalink = ""
        try:
            permalink = str((await client.media_details(media_id)).get("permalink") or "")
        except InstagramError:
            pass
        self.store.update_reel(
            reel["id"], expect_status=expect, status="published", ig_media_id=media_id,
            ig_permalink=permalink, published_at=utc_now(), error="",
        )

    # --- drivers ------------------------------------------------------------------

    async def run(self, reel_id: str) -> None:
        """Drive one reel until it finishes or has to wait on something slow."""
        if reel_id in self._running:
            return
        self._running.add(reel_id)
        deadline = time.monotonic() + self.settings.run_timeout_seconds
        waits = 0
        try:
            while time.monotonic() < deadline:
                progressed = await self.step(reel_id)
                reel = self.store.get_reel(reel_id)
                if not reel or reel["status"] not in ACTIVE_STATUSES:
                    return
                if progressed:
                    waits = 0
                    continue
                # Waiting on a budget, a sign-in or a switch: no point polling.
                if reel["status"] in ("approved", "generated") and reel.get("error"):
                    return
                waits += 1
                await asyncio.sleep(min(self.settings.poll_interval_seconds * (1 + waits // 5), 30))
        except Exception:  # pragma: no cover - logged, retried by the next tick
            log.exception("reel %s pipeline crashed", reel_id)
        finally:
            self._running.discard(reel_id)

    def start(self, reel_id: str) -> None:
        if reel_id not in self._running:
            asyncio.get_running_loop().create_task(self.run(reel_id))

    async def tick(self) -> dict[str, Any]:
        """One pass over every active reel, as n8n's schedule calls it."""
        moved = 0
        reels = self.store.list_reels(ACTIVE_STATUSES, limit=50)
        for reel in reels:
            if reel["id"] in self._running:
                continue
            self._running.add(reel["id"])  # a reel is advanced by one worker at a time
            try:
                for _ in range(4):
                    if not await self.step(reel["id"]):
                        break
                    moved += 1
            finally:
                self._running.discard(reel["id"])
            current = self.store.get_reel(reel["id"])
            if current and current["status"] in ("generating", "publishing", "unclear"):
                self.start(reel["id"])
        return {"active": len(reels), "steps": moved}

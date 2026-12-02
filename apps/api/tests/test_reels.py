"""Reels autopilot: budgets, the approve-once pipeline, Higgsfield sign-in, the access gate."""

from __future__ import annotations

import base64
import json
from dataclasses import replace
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from newsroom_api import trends
from newsroom_api.config import Settings
from newsroom_api.higgsfield_mcp import HiggsfieldMCP, HiggsfieldMCPError, _parse_rpc_response
from newsroom_api.instagram import InstagramError
from newsroom_api.main import create_app
from newsroom_api.reels_config import ReelSettings


class FakeVideo:
    """Stands in for HiggsfieldVideo (the owner's subscription via MCP)."""

    def __init__(self, *, final="completed", credits=5.0, balance=67.0):
        self.final = final
        self.credits = credits
        self.available = balance
        self.submitted: list[tuple[dict, str]] = []

    @staticmethod
    def params(model, prompt, duration):
        return {"model": model, "prompt": prompt, "aspect_ratio": "9:16", "duration": duration}

    async def quote(self, params):
        return self.credits, "quote:abc"

    async def balance(self):
        return {"credits": self.available, "subscription_plan_type": "lite"}

    async def submit(self, params, quote_ref=""):
        self.submitted.append((params, quote_ref))
        return "6f1c2d3e-0000-4000-8000-000000000001"

    async def job(self, job_id):
        if self.final != "completed":
            return self.final, "", "blocked by filter"
        return "completed", "https://cdn.test/reel.mp4", ""


class FakeInstagram:
    def __init__(self, *, container_states=("FINISHED",), publish_error=None):
        self.states = list(container_states)
        self.publish_error = publish_error
        self.published: list[str] = []
        self.captions: list[str] = []

    async def create_video_container(self, *, video_url, caption, media_type, share_to_feed):
        self.captions.append(caption)
        return "container-1"

    async def container_status(self, container_id):
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    async def publish(self, container_id):
        if self.publish_error:
            error, self.publish_error = self.publish_error, None
            raise error
        self.published.append(container_id)
        return "media-1"

    async def media_details(self, media_id):
        return {"permalink": "https://instagram.com/reel/abc"}

    async def recent_media(self, limit=25):
        return []


def muse_transport(reels: list[dict]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "choices": [{"message": {"content": json.dumps({"reels": reels})}}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 500},
        })
    return httpx.MockTransport(handler)


IDEA = {
    "title": "Chips that think", "hook": "Your phone is getting a brain", "concept": "Trend",
    "trend_reference": "AI chips", "image_prompt": "glowing chip on a desk", "motion_prompt": "slow push in",
    "caption": "On-device AI is here.", "hashtags": ["#ai", "tech"], "score": 8,
}


@pytest.fixture
def app_settings(settings: Settings) -> Settings:
    return replace(settings, instagram_user_id="1784", instagram_access_token="tok", instagram_publish_enabled=True)


@pytest.fixture
def reel_settings() -> ReelSettings:
    return ReelSettings(muse_api_key="muse-key", higgsfield_daily_credit_limit=20)


@pytest.fixture(autouse=True)
def no_network_trends(monkeypatch):
    async def fake_trends(geo, **_):
        return [{"title": "AI chips", "traffic": "50K+", "news": ["Chipmaker unveils NPU"]}]
    monkeypatch.setattr(trends, "google_trends", fake_trends)


def make_client(app_settings, reel_settings, *, video=None, instagram=None, connected=True, muse_reels=(IDEA,)):
    app = create_app(app_settings, reel_settings)
    pipeline = app.state.reel_pipeline
    pipeline.start = lambda reel_id: None  # drive steps explicitly in tests
    fake_video = video or FakeVideo()
    ig = instagram or FakeInstagram()
    pipeline.video_factory = lambda: fake_video
    pipeline.instagram_factory = lambda: ig
    app.state.trend_engine.muse._transport = muse_transport(list(muse_reels))
    if connected:
        app.state.reel_store.set_state("higgsfield.tokens", {"refresh_token": "r", "access_token": "a", "expires_at": 9e12})
    return app, fake_video, ig


def drive(client: TestClient, times: int = 8) -> None:
    for _ in range(times):
        client.post("/api/reels/tick")


def test_suggest_approve_publish_end_to_end(app_settings, reel_settings):
    app, video, ig = make_client(app_settings, reel_settings)
    with TestClient(app) as client:
        created = client.post("/api/reels/suggest").json()
        assert created["source"] == "muse"
        reel = created["created"][0]
        assert reel["status"] == "suggested" and reel["hashtags"] == ["ai", "tech"]

        assert client.post(f"/api/reels/{reel['id']}/approve").json()["status"] == "approved"
        drive(client)
        final = client.get("/api/reels").json()[0]
        dash = client.get("/api/reels/dashboard").json()

    assert final["status"] == "published", final["error"]
    assert final["ig_permalink"] == "https://instagram.com/reel/abc"
    params, quote_ref = video.submitted[0]
    assert len(video.submitted) == 1 and quote_ref == "quote:abc"
    assert params["model"] == "grok_video_v15_lite" and params["aspect_ratio"] == "9:16" and params["duration"] == 5
    assert "glowing chip on a desk" in params["prompt"] and "slow push in" in params["prompt"]
    assert "Made with AI." in ig.captions[0] and "#ai" in ig.captions[0]
    assert dash["budgets"]["higgsfield"]["credits_used_today"] == 5
    store = app.state.reel_store
    assert store.spent("muse", month=store.local_month()) > 0


def test_daily_credit_cap_blocks_generation(app_settings, reel_settings):
    tight = replace(reel_settings, higgsfield_daily_credit_limit=4)  # quote is 5 credits
    app, video, _ = make_client(app_settings, tight)
    with TestClient(app) as client:
        reel = client.post("/api/reels/suggest").json()["created"][0]
        client.post(f"/api/reels/{reel['id']}/approve")
        drive(client, 3)
        current = client.get("/api/reels").json()[0]
    assert current["status"] == "approved"
    assert "Daily Higgsfield limit" in current["error"] and "tomorrow" in current["error"]
    assert video.submitted == []


class SlowInstagram(FakeInstagram):
    """create_video_container yields to the event loop, so concurrent steps interleave."""

    def __init__(self, *, fail_with=None, **kwargs):
        super().__init__(**kwargs)
        self.fail_with = fail_with

    async def create_video_container(self, **kwargs):
        import asyncio

        await asyncio.sleep(0.05)
        if self.fail_with:
            raise self.fail_with
        return await super().create_video_container(**kwargs)


def _ready_reel(store, title):
    return store.create_reel(title=title, status="generated", video_url="https://cdn.test/v.mp4", caption="c")


def test_concurrent_reels_cannot_exceed_the_daily_post_limit(app_settings, reel_settings):
    import asyncio

    one_slot = replace(app_settings, instagram_daily_post_limit=1)
    ig = SlowInstagram()
    app, _, _ = make_client(one_slot, reel_settings, instagram=ig)
    store, pipeline = app.state.reel_store, app.state.reel_pipeline
    first, second = _ready_reel(store, "one"), _ready_reel(store, "two")

    async def race():
        return await asyncio.gather(pipeline.step(first["id"]), pipeline.step(second["id"]))

    asyncio.run(race())
    assert len(ig.captions) == 1  # exactly one container was created
    statuses = sorted(store.get_reel(r["id"])["status"] for r in (first, second))
    assert statuses == ["generated", "publishing"]
    waiting = next(r for r in (first, second) if store.get_reel(r["id"])["status"] == "generated")
    assert "post limit" in store.get_reel(waiting["id"])["error"]


def test_a_reel_already_publishing_counts_against_the_limit(app_settings, reel_settings):
    app, _, _ = make_client(replace(app_settings, instagram_daily_post_limit=1), reel_settings)
    store = app.state.reel_store
    store.create_reel(title="in flight", status="publishing", ig_container_id="c-1")
    ready = _ready_reel(store, "next")
    assert store.claim_post_slot(ready["id"], 1) is False
    assert store.get_reel(ready["id"])["status"] == "generated"


def test_a_failed_container_gives_the_slot_back(app_settings, reel_settings):
    import asyncio

    from newsroom_api.instagram import InstagramError

    ig = SlowInstagram(fail_with=InstagramError("temporary", ambiguous=True))
    app, _, _ = make_client(replace(app_settings, instagram_daily_post_limit=1), reel_settings, instagram=ig)
    store, pipeline = app.state.reel_store, app.state.reel_pipeline
    first, second = _ready_reel(store, "one"), _ready_reel(store, "two")
    asyncio.run(pipeline.step(first["id"]))
    assert store.get_reel(first["id"])["status"] == "generated"  # slot released, not lost
    assert store.claim_post_slot(second["id"], 1) is True


def test_an_abandoned_claim_is_released_but_a_fresh_one_is_left_alone(app_settings, reel_settings):
    import asyncio

    app, _, _ = make_client(app_settings, reel_settings)
    store, pipeline = app.state.reel_store, app.state.reel_pipeline
    fresh = store.create_reel(title="fresh", status="publishing", ig_container_id="")
    stale = store.create_reel(title="stale", status="publishing", ig_container_id="")
    with store.connect() as c:
        c.execute("UPDATE reels SET updated_at = '2000-01-01T00:00:00+00:00' WHERE id = ?", (stale["id"],))
    asyncio.run(pipeline.step(fresh["id"]))
    asyncio.run(pipeline.step(stale["id"]))
    assert store.get_reel(fresh["id"])["status"] == "publishing"
    assert store.get_reel(stale["id"])["status"] == "generated"


def test_monthly_credit_cap_blocks_even_with_daily_room(app_settings, reel_settings):
    capped = replace(reel_settings, higgsfield_daily_credit_limit=20, higgsfield_monthly_credit_limit=20)
    app, video, _ = make_client(app_settings, capped)
    store = app.state.reel_store
    # 18 credits already spent earlier this month (a previous day).
    with store.connect() as c:
        c.execute(
            "INSERT INTO spend_ledger (id, created_at, service, local_day, local_month, amount, state) "
            "VALUES ('old', '2000-01-01', 'higgsfield', '2000-01-01', ?, 18, 'charged')",
            (store.local_month(),),
        )
    with TestClient(app) as client:
        reel = client.post("/api/reels/suggest").json()["created"][0]
        client.post(f"/api/reels/{reel['id']}/approve")
        drive(client, 2)
        current = client.get("/api/reels").json()[0]
        dash = client.get("/api/reels/dashboard").json()
    assert current["status"] == "approved" and "Monthly Higgsfield limit" in current["error"]
    assert video.submitted == []
    assert dash["budgets"]["higgsfield"]["credits_used_month"] == 18
    assert dash["budgets"]["higgsfield"]["monthly_credit_limit"] == 20


def test_four_reels_fit_twenty_credits_then_fifth_waits(app_settings, reel_settings):
    app, video, _ = make_client(app_settings, reel_settings, muse_reels=[{**IDEA, "title": f"Reel {i}"} for i in range(5)])
    rs = replace(reel_settings, suggestions_per_run=5)
    app.state.trend_engine.settings = rs
    with TestClient(app) as client:
        reels = client.post("/api/reels/suggest").json()["created"]
        for reel in reels:
            client.post(f"/api/reels/{reel['id']}/approve")
        drive(client)
        statuses = sorted(r["status"] for r in client.get("/api/reels").json())
    assert statuses.count("published") == 4 and statuses.count("approved") == 1
    assert len(video.submitted) == 4


def test_low_balance_waits(app_settings, reel_settings):
    app, video, _ = make_client(app_settings, reel_settings, video=FakeVideo(balance=3))
    with TestClient(app) as client:
        reel = client.post("/api/reels/suggest").json()["created"][0]
        client.post(f"/api/reels/{reel['id']}/approve")
        drive(client, 2)
        current = client.get("/api/reels").json()[0]
    assert current["status"] == "approved" and "balance too low" in current["error"]
    assert video.submitted == []


def test_not_connected_waits_for_sign_in(app_settings, reel_settings):
    app, video, _ = make_client(app_settings, reel_settings, connected=False)
    with TestClient(app) as client:
        reel = client.post("/api/reels/suggest").json()["created"][0]
        client.post(f"/api/reels/{reel['id']}/approve")
        drive(client, 2)
        current = client.get("/api/reels").json()[0]
        dash = client.get("/api/reels/dashboard").json()
    assert current["status"] == "approved" and "Connect Higgsfield" in current["error"]
    assert dash["readiness"]["higgsfield"] is False and video.submitted == []


def test_blocked_generation_is_refunded(app_settings, reel_settings):
    app, _, _ = make_client(app_settings, reel_settings, video=FakeVideo(final="nsfw"))
    with TestClient(app) as client:
        reel = client.post("/api/reels/suggest").json()["created"][0]
        client.post(f"/api/reels/{reel['id']}/approve")
        drive(client, 3)
        current = client.get("/api/reels").json()[0]
    store = app.state.reel_store
    assert current["status"] == "failed" and "nsfw" in current["error"]
    assert store.spent("higgsfield", day=store.local_day()) == 0


def test_publishing_switched_off_waits_with_video_ready(app_settings, reel_settings):
    off = replace(app_settings, instagram_publish_enabled=False)
    app, _, ig = make_client(off, reel_settings)
    with TestClient(app) as client:
        reel = client.post("/api/reels/suggest").json()["created"][0]
        client.post(f"/api/reels/{reel['id']}/approve")
        drive(client)
        current = client.get("/api/reels").json()[0]
    assert current["status"] == "generated"
    assert current["video_url"] == "https://cdn.test/reel.mp4"
    assert "switched off" in current["error"]
    assert ig.published == []


def test_unclear_publish_is_resolved_without_double_posting(app_settings, reel_settings):
    ig = FakeInstagram(publish_error=InstagramError("timeout", ambiguous=True))
    app, _, _ = make_client(app_settings, reel_settings, instagram=ig)
    with TestClient(app) as client:
        reel = client.post("/api/reels/suggest").json()["created"][0]
        client.post(f"/api/reels/{reel['id']}/approve")
        drive(client)
        current = client.get("/api/reels").json()[0]
    # The container was still FINISHED (never published), so one retry is safe.
    assert current["status"] == "published"
    assert ig.published == ["container-1"]


def test_muse_budget_exhausted_falls_back(app_settings, reel_settings):
    broke = replace(reel_settings, reasoning_monthly_budget_usd=0.0)
    app, _, _ = make_client(app_settings, broke)
    with TestClient(app) as client:
        result = client.post("/api/reels/suggest").json()
    assert result["source"] == "fallback"
    assert "budget" in result["warning"].lower()
    # Raw Google Trends titles (often real people) never become reels without Muse.
    assert result["created"] == []


def test_concurrent_muse_calls_cannot_overshoot_budget(app_settings, reel_settings):
    import asyncio

    from newsroom_api.muse import BudgetExceeded, MuseClient, _approx_tokens

    async def slow_answer(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.05)  # all three calls are in flight together
        return httpx.Response(200, json={
            "choices": [{"message": {"content": '{"ok": true}'}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10},
        })

    app, _, _ = make_client(app_settings, reel_settings)
    store = app.state.reel_store
    probe = MuseClient(reel_settings, store)
    worst = probe.cost(_approx_tokens("sys" + "user"), reel_settings.muse_max_output_tokens)
    muse = MuseClient(
        replace(reel_settings, reasoning_monthly_budget_usd=worst * 1.5), store,
        transport=httpx.MockTransport(slow_answer),
    )

    async def race():
        return await asyncio.gather(
            *(muse.chat_json("sys", "user", purpose="race") for _ in range(3)), return_exceptions=True
        )

    results = asyncio.run(race())
    assert sum(1 for r in results if r == {"ok": True}) == 1
    assert sum(1 for r in results if isinstance(r, BudgetExceeded)) == 2
    assert store.spent("muse", month=store.local_month()) <= worst * 1.5


def test_muse_asks_for_low_reasoning_and_explains_an_empty_answer(app_settings, reel_settings):
    import asyncio

    from newsroom_api.muse import MuseClient, MuseError

    bodies: list[dict] = []

    def thinking_only(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={
            "choices": [{"message": {"content": None}, "finish_reason": "length"}],
            "usage": {"prompt_tokens": 300, "completion_tokens": 6000},
        })

    app, _, _ = make_client(app_settings, reel_settings)
    muse = MuseClient(reel_settings, app.state.reel_store, transport=httpx.MockTransport(thinking_only))
    with pytest.raises(MuseError, match="reasoning"):
        asyncio.run(muse.chat_json("sys", "user", purpose="t"))
    assert bodies[0]["reasoning_effort"] == "low" and bodies[0]["max_tokens"] == 6000


def test_cancel_only_before_generation(app_settings, reel_settings):
    app, video, _ = make_client(app_settings, reel_settings, connected=False)
    with TestClient(app) as client:
        reel = client.post("/api/reels/suggest").json()["created"][0]
        assert client.post(f"/api/reels/{reel['id']}/cancel").status_code == 409  # not approved yet
        client.post(f"/api/reels/{reel['id']}/approve")
        cancelled = client.post(f"/api/reels/{reel['id']}/cancel").json()
        drive(client, 2)
    assert cancelled["status"] == "rejected" and video.submitted == []


def test_reservations_are_atomic_and_settle(app_settings, reel_settings):
    app, _, _ = make_client(app_settings, reel_settings)
    store = app.state.reel_store
    day = store.local_day()
    first = store.reserve_spend("higgsfield", 15, limit=20, day=day)
    assert first and store.reserve_spend("higgsfield", 6, limit=20, day=day) is None
    store.finalize_spend(first, state="refunded")
    second = store.reserve_spend("higgsfield", 6, limit=20, day=day)
    store.finalize_spend(second, state="charged", amount=5, request_id="job-1")
    assert store.spent("higgsfield", day=day) == 5


def test_fallback_uses_owner_prompt_only(app_settings, reel_settings):
    broke = replace(reel_settings, muse_api_key="")
    app, _, _ = make_client(app_settings, broke)
    with TestClient(app) as client:
        result = client.post("/api/reels/prompt", json={"prompt": "Why AI agents matter"}).json()
    assert result["source"] == "fallback"
    assert [r["title"] for r in result["created"]] == ["Why AI agents matter"]


def test_only_suggested_reels_can_be_approved(app_settings, reel_settings):
    app, _, _ = make_client(app_settings, reel_settings)
    with TestClient(app) as client:
        reel = client.post("/api/reels/suggest").json()["created"][0]
        assert client.post(f"/api/reels/{reel['id']}/reject").status_code == 200
        assert client.post(f"/api/reels/{reel['id']}/approve").status_code == 409


# --- Higgsfield sign-in (OAuth + PKCE against the official MCP server) -------------


def test_connect_registers_client_and_builds_pkce_link(app_settings, reel_settings):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.url.path == "/oauth2/register"
        return httpx.Response(201, json={"client_id": "client-123"})

    app, _, _ = make_client(app_settings, reel_settings, connected=False)
    app.state.higgsfield._transport = httpx.MockTransport(handler)
    with TestClient(app) as client:
        url = client.post("/api/higgsfield/connect").json()["authorize_url"]
        bad = client.get("/api/higgsfield/callback?code=x&state=forged", follow_redirects=False)
    query = parse_qs(urlparse(url).query)
    assert url.startswith("https://mcp.higgsfield.ai/oauth2/authorize?")
    assert query["client_id"] == ["client-123"] and query["code_challenge_method"] == ["S256"]
    assert query["redirect_uri"][0].endswith("/api/higgsfield/callback")
    assert "offline_access" in query["scope"][0]
    assert json.loads(seen[0].content)["redirect_uris"] == query["redirect_uri"]
    assert bad.status_code == 303 and "higgsfield=error" in bad.headers["location"]


def test_refresh_uses_the_client_that_issued_the_tokens(app_settings, reel_settings):
    forms: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        forms.append(dict(parse_qs(request.content.decode())))
        return httpx.Response(200, json={"access_token": "new", "expires_in": 3600})

    app, _, _ = make_client(app_settings, reel_settings, connected=False)
    store = app.state.reel_store
    store.set_state("higgsfield.tokens", {"refresh_token": "r", "access_token": "old", "expires_at": 0, "client_id": "issuer"})
    store.set_state("higgsfield.oauth_client", {"client_id": "newer-registration", "redirect_uris": ["https://x/cb"]})
    mcp = HiggsfieldMCP(store, transport=httpx.MockTransport(handler))
    import asyncio

    assert asyncio.run(mcp._access_token()) == "new"
    assert forms[0]["client_id"] == ["issuer"] and forms[0]["grant_type"] == ["refresh_token"]
    assert store.get_state("higgsfield.tokens")["client_id"] == "issuer"


def test_mcp_reads_json_and_event_stream_answers():
    sse = httpx.Response(200, headers={"content-type": "text/event-stream"},
                         text='event: message\ndata: {"jsonrpc":"2.0","id":7,"result":{"ok":true}}\n\n')
    plain = httpx.Response(200, json={"jsonrpc": "2.0", "id": 8, "result": {"ok": 1}})
    error = httpx.Response(200, json={"jsonrpc": "2.0", "id": 9, "error": {"code": -32602, "message": "bad"}})
    assert _parse_rpc_response(sse, 7) == {"ok": True}
    assert _parse_rpc_response(plain, 8) == {"ok": 1}
    with pytest.raises(HiggsfieldMCPError):
        _parse_rpc_response(error, 9)


# --- access gate ------------------------------------------------------------------


def _basic(user: str, password: str) -> dict[str, str]:
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def test_gate_fails_closed_without_password(app_settings):
    app = create_app(app_settings, ReelSettings(require_auth=True))
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/reels").status_code == 503


def test_gate_accepts_dashboard_login_and_automation_key(app_settings):
    rs = ReelSettings(require_auth=True, dashboard_password="long-password", automation_api_key="n8n-secret")
    app = create_app(app_settings, rs)
    with TestClient(app) as client:
        assert client.get("/api/reels").status_code == 401
        assert client.get("/api/reels", headers=_basic("operator", "wrong")).status_code == 401
        assert client.get("/api/reels", headers=_basic("operator", "long-password")).status_code == 200
        assert client.get("/api/reels", headers={"X-Automation-Key": "n8n-secret"}).status_code == 200
        assert client.get("/api/health").status_code == 200

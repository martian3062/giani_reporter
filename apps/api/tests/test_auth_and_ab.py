"""Email login (3-account allow-list) and A/B test statistics."""

from __future__ import annotations

import json
import math
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from newsroom_api import trends
from newsroom_api.ab_tests import required_per_arm, two_proportion, verdict
from newsroom_api.auth import Authenticator, hash_password, parse_accounts
from newsroom_api.config import Settings
from newsroom_api.main import create_app
from newsroom_api.reels_config import ReelSettings

PASSWORD = "correct-horse-battery-1"


def accounts(*emails: str) -> str:
    return ";".join(f"{e}={hash_password(PASSWORD, iterations=1000)}" for e in emails)


@pytest.fixture(autouse=True)
def no_network_trends(monkeypatch):
    async def fake_trends(geo, **_):
        return []
    monkeypatch.setattr(trends, "google_trends", fake_trends)


@pytest.fixture
def secured(settings: Settings):
    rs = ReelSettings(require_auth=True, automation_api_key="n8n-key", session_secret="s" * 64,
                      dashboard_accounts=accounts("a@x.com", "b@x.com", "c@x.com"), dashboard_password="old-shared")
    app = create_app(settings, rs)
    app.state.auth.secure_cookie = False  # TestClient talks plain http
    return app


# --- login ----------------------------------------------------------------------------


def test_only_listed_emails_can_sign_in(secured):
    with TestClient(secured) as client:
        assert client.get("/api/reels").status_code == 401
        assert client.get("/api/auth/me").status_code == 401
        assert client.get("/reels").status_code in (200, 404)  # app shell is public; data is not
        bad = client.post("/api/auth/login", json={"email": "intruder@x.com", "password": PASSWORD})
        assert bad.status_code == 401
        ok = client.post("/api/auth/login", json={"email": " B@X.com ", "password": PASSWORD})
        assert ok.status_code == 200 and ok.json()["email"] == "b@x.com"
        assert "httponly" in ok.headers["set-cookie"].lower()
        assert client.get("/api/auth/me").json()["email"] == "b@x.com"
        assert client.get("/api/reels").status_code == 200
        client.post("/api/auth/logout")
        client.cookies.clear()
        assert client.get("/api/reels").status_code == 401


def test_shared_basic_password_is_off_once_accounts_exist_but_n8n_key_works(secured):
    import base64

    basic = "Basic " + base64.b64encode(b"operator:old-shared").decode()
    with TestClient(secured) as client:
        assert client.get("/api/reels", headers={"Authorization": basic}).status_code == 401
        assert client.get("/api/reels", headers={"X-Automation-Key": "n8n-key"}).status_code == 200
        assert "www-authenticate" not in client.get("/api/reels").headers  # no browser pop-up


def test_wrong_password_is_rate_limited():
    auth = Authenticator(parse_accounts(accounts("a@x.com")), "secret")
    for _ in range(5):
        assert auth.login("a@x.com", "wrong", "1.2.3.4")[0] is None
    token, reason = auth.login("a@x.com", PASSWORD, "1.2.3.4")
    assert token is None and "Too many" in reason


def test_sessions_expire_are_tamper_proof_and_follow_the_allow_list():
    auth = Authenticator(parse_accounts(accounts("a@x.com")), "secret")
    token = auth.issue("a@x.com", now=1000)
    assert auth.read(token, now=2000) == "a@x.com"
    assert auth.read(token, now=1000 + 8 * 86400) is None          # expired
    assert auth.read(token[:-2] + "xx", now=2000) is None          # tampered
    assert Authenticator({}, "secret").read(token, now=2000) is None  # email removed


def test_more_than_three_accounts_is_rejected():
    with pytest.raises(ValueError):
        parse_accounts(accounts("a@x.com", "b@x.com", "c@x.com", "d@x.com"))


# --- A/B statistics ----------------------------------------------------------------------


def test_two_proportion_z_test_matches_textbook_values():
    # 200/1000 vs 250/1000: pooled p=.225, z = .05 / sqrt(.225*.775*.002) = .05 / .018675 = 2.6774
    s = two_proportion(200, 1000, 250, 1000)
    assert s["z"] == pytest.approx(2.6774, abs=1e-3)
    assert s["p_value"] == pytest.approx(0.0074, abs=3e-4)
    assert s["lift"] == pytest.approx(0.25)
    low, high = s["ci95"]
    assert low < 0.05 < high and low > 0
    state, sentence = verdict(s, 1000, 1000)
    assert state == "winner_b" and "B wins" in sentence


def test_small_samples_are_never_called():
    s = two_proportion(5, 20, 15, 20)
    assert verdict(s, 20, 20)[0] == "collecting"


def test_sample_size_for_20pct_lift_is_sane():
    n = required_per_arm(0.10)
    assert 3500 < n < 4200  # ~3,800 per arm for 10% -> 12% at alpha .05, power .8
    assert math.isclose(required_per_arm(0.5), required_per_arm(0.5))


def test_create_variant_approve_and_score_an_experiment(settings: Settings):
    reel_settings = ReelSettings(muse_api_key="k", higgsfield_daily_credit_limit=0)
    app = create_app(replace(settings), reel_settings)
    app.state.reel_pipeline.start = lambda _id: None
    variant = {"title": "Same topic", "hook": "Wait, your phone thinks now?", "caption": "CHANGED", "hashtags": ["x"],
               "image_prompt": "new first frame", "motion_prompt": "CHANGED"}

    def muse(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        content = json.dumps(variant if "A/B test" in body["messages"][1]["content"] else {"reels": [{
            "title": "Chips", "hook": "Phones get brains", "concept": "c", "trend_reference": "t", "image_prompt": "chip",
            "motion_prompt": "push in", "caption": "original caption", "hashtags": ["ai"], "score": 7}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": 10, "completion_tokens": 10}})

    app.state.trend_engine.muse._transport = httpx.MockTransport(muse)
    store = app.state.reel_store
    with TestClient(app) as client:
        reel = client.post("/api/reels/suggest").json()["created"][0]
        exp = client.post("/api/experiments", json={"reel_id": reel["id"], "variable": "hook", "metric": "hook_rate"}).json()
        b = store.get_reel(exp["reel_b"])
        assert b["hook"] == variant["hook"] and b["image_prompt"] == "new first frame"
        assert b["caption"] == "original caption" and b["video_prompt"] == "push in"  # untouched variables
        approved = client.post(f"/api/experiments/{exp['id']}/approve").json()
        assert approved["status"] == "running"
        assert store.get_reel(exp["reel_a"])["status"] == store.get_reel(exp["reel_b"])["status"] == "approved"

        # Simulate both published with insights: A 40% skip, B 25% skip over 1,000 views each.
        for arm, media, skip in (("reel_a", "ma", 40), ("reel_b", "mb", 25)):
            store.update_reel(exp[arm], status="published", ig_media_id=media)
            store.upsert_media_insight({"media_id": media, "media_type": "REELS", "views": 1000, "reach": 800, "skip_rate": skip})
        result = [e for e in client.get("/api/experiments").json()["experiments"] if e["id"] == exp["id"]][0]["results"]
    assert result["state"] == "winner_b" and result["p_value"] < 0.001
    assert result["arms"]["a"]["rate"] == pytest.approx(60.0) and result["arms"]["b"]["rate"] == pytest.approx(75.0)

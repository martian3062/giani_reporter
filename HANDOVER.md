# Handover: Giani Reels autopilot

State of the project on **2026-12-02**. Written for whoever runs or extends this next. It
contains no secrets; it says where each one lives.

## What this is

A dashboard that suggests Instagram Reels from market trends, makes the video after one human
**Yes**, posts it, and reports analytics. It extends the existing Giani newsroom API and web app.

```
n8n schedules ──► app (FastAPI + React dashboard) ──► Muse (ideas, captions)
                       │                           ──► Higgsfield (video, via your subscription)
                       │                           ──► Instagram Graph API (publish, insights)
                       └── SQLite on a Railway volume
```

| Piece | Where | Notes |
|---|---|---|
| `app` service | Railway project `giani-reporter` | API + built dashboard in one container ([infra/railway/app.Dockerfile](infra/railway/app.Dockerfile)). Volume `/data`. Sleeps when idle. |
| `n8n` service | same project | Official image. Volume `/home/node/.n8n`. Runs the three schedules. |
| Dashboard | the `app` service's public domain | Pages: Reels, IG Dashboard (full screen), A/B Tests, Analytics, plus the older newsroom pages. Light and dark theme. |

## Day-to-day flow

1. **08:30 IST**: n8n refreshes news, then asks Muse for reel ideas from Google Trends (India), the
   newsroom's stories and past results. Ideas appear on **Reels**.
2. A human clicks **Yes, make this reel** (or starts an **A/B test** from an idea).
3. The app gets Higgsfield's cost quote, checks it against the daily and monthly credit caps and the
   live balance, generates the video (9:16, 5 s), then creates the Instagram Reel container and
   publishes. Publishing only happens when `INSTAGRAM_PUBLISH_ENABLED=true`.
4. **09:15, 13:15, 19:15**: n8n calls `/api/reels/tick` to resume anything waiting (budget, sign-in).
5. **22:00**: n8n syncs Instagram insights into the **IG Dashboard**.

## Current state (read this first)

| Item | State |
|---|---|
| App and dashboard | Live and healthy. |
| Login | Email + password, **3 authorised accounts**. Sessions last 7 days. 5 wrong attempts lock sign-in for 15 minutes (counter resets on restart). |
| Instagram publishing | **Off** (`INSTAGRAM_PUBLISH_ENABLED=false`). One manual test reel was posted with `scripts/instagram_test_post.py`. |
| Higgsfield | Connected on a local machine only. **Daily cap is 0** (trial lock), monthly cap 20 credits. After deploying, press **Connect Higgsfield** on the live Reels page. |
| n8n | Running. Its data was wiped once by a misconfiguration (fixed, see Gotchas). Since then the **owner account exists** (the eraya address; its password is in the git-ignored `env/dashboard-passwords.txt`), an API key is in `env/.env`, and the **three workflows are imported but still inactive**. Open each one, run it once with **Execute workflow**, then switch it **Active**. |
| Meta token | A User token with `instagram_manage_insights`. **Expires 2027-01-31.** Renew it, or switch to a System User token with that permission (never expires). |
| Per-reel `follows` / `profile_visits` | Not offered by Meta for this account; shown as "—". |

## Setup from scratch

Prerequisites: Python 3.11+, Node 22+, Railway CLI (`npm i -g @railway/cli`, `railway login`).

```bash
# API
cd apps/api && python -m venv .venv && .venv/Scripts/python -m pip install -e ".[dev]"
.venv/Scripts/python -m pytest -q            # 153 tests
# Web
cd apps/web && npm ci && npx vitest run && npm run build   # 18 tests
```

Configuration lives in **`env/.env`** (copy [env/.env.example](env/.env.example); the real file is
git-ignored). Sections: `[N8N]`, `[HIGGSFIELD]`, `[META]`, `[REASONING]` (Meta Muse), `[MEDIA]`
(optional R2/S3), `[DASHBOARD]`, `[BUDGET]`.

| Script | Purpose |
|---|---|
| `scripts/railway_sync_env.py [--deploy]` | Copies `env/.env` to the `app` service over stdin (never printed). |
| `scripts/dashboard_users.py add\|remove\|list` | Manages the 3 login accounts. Hashes go to `env/.env`; generated passwords go to `env/dashboard-passwords.txt` (git- and Railway-ignored). |
| `scripts/n8n_import_workflows.py` | Imports `infra/n8n/workflows/reels-*.json` (inactive). |
| `scripts/instagram_test_post.py video.mp4 --caption "..."` | Posts a local file as a Reel (public!). |
| `scripts/gen_dark_theme.py` | Regenerates `theme-dark.generated.css` after editing the older stylesheets. |

Deploy code: `railway up --service app` (honours `.gitignore` / `.railwayignore`, so `env/` is never
uploaded). Full Railway steps and variables: [infra/railway/README.md](infra/railway/README.md).

## Spending limits (enforced in code)

| Limit | Default | Behaviour |
|---|---|---|
| Higgsfield daily credits | `HIGGSFIELD_DAILY_CREDIT_LIMIT` (now 0) | The check and the reservation are one atomic database step; reels over the cap wait. |
| Higgsfield monthly credits | `HIGGSFIELD_MONTHLY_CREDIT_LIMIT=20` | Checked together with the daily cap. |
| Muse (reasoning) | `REASONING_MONTHLY_BUDGET_USD=30` | Worst-case cost is reserved before each call; refunded if not sent. |
| Instagram posts per day | `INSTAGRAM_DAILY_POST_LIMIT=5` | A reel claims a slot atomically before creating its container; released on failure. |
| Hosting | $5/month Railway Hobby | Displayed only; Railway bills. |

Lightest video model by Higgsfield's own quotes: `grok_video_v15_lite`, 5 credits for a 5 s 9:16
clip (about 4 reels a day on 20 credits).

## Integrations: how they authenticate

- **Higgsfield:** the owner's subscription through Higgsfield's official MCP connector (OAuth, PKCE).
  No API key. The refresh token is stored in the app's SQLite file. Their terms allow use for your own
  business and make you responsible for what the connected app does.
- **Meta / Instagram:** `META_APP_ID`, `META_APP_SECRET`, `INSTAGRAM_USER_ID`, `INSTAGRAM_ACCESS_TOKEN`
  (Facebook-login mode, Graph API v25.0). Every call is signed with `appsecret_proof`.
- **Muse:** `MUSE_API_KEY` at `https://api.meta.ai/v1` (OpenAI-compatible). `muse-spark-1.3` is a
  reasoning model; `MUSE_REASONING_EFFORT=low` and a 6000-token limit keep a run near $0.01.
- **n8n to app:** shared secret `AUTOMATION_API_KEY`, sent as `X-Automation-Key`.

## Gotchas and lessons

1. **n8n lost all its data on restart.** With `RAILWAY_RUN_UID=0` n8n writes to `/root/.n8n`, which is
   not the volume. `N8N_USER_FOLDER=/home/node` fixes it. After any n8n change, restart once and check
   the logs do not show `InitialMigration` again. `N8N_ENCRYPTION_KEY` must never change.
2. **Muse returned empty answers** when `max_tokens` was small, because reasoning tokens count against
   it. Keep the limit at 6000 and effort at `low`.
3. **Meta blocked the whole app for about a day** ("API access blocked", code 200, subcode 5258005). It
   lifted by itself. Do not hammer the API while blocked.
4. **Railway config files are deprecated**, so none are shipped. The Dockerfile is selected by the
   `RAILWAY_DOCKERFILE_PATH` variable plus a service setting (see the Railway README).
5. **`INSTAGRAM_PUBLISH_ENABLED` is the master switch.** Keep it off until a reel has been reviewed.
6. Instagram's API cannot delete posts. Delete test posts in the app.

## Known limitations

- SQLite on one instance: do not scale the `app` service beyond one replica.
- Login rate limiting is in memory and resets on restart.
- Trend signals are Google Trends (India) plus the newsroom's own stories; no paid trend data.
- The A/B test statistics are a two-proportion z-test. One test is evidence, not proof: repeat a
  winning change. A result is only called at 100+ trials per variant and p < 0.05.
- The older newsroom pages (Studio, Research, Library...) only received the new theme; their behaviour
  is unchanged, and they were not re-checked visually in dark mode.

## Where things are

| Path | Contents |
|---|---|
| `apps/api/src/newsroom_api/reels_api.py` | Reels, auth, A/B, analytics, Higgsfield-connect routes and the access gate |
| `.../reel_pipeline.py` | Approve-once pipeline (quote, generate, post, confirm) and slot/budget guards |
| `.../reels_store.py` | SQLite tables, spend ledger, atomic reservations |
| `.../muse.py`, `higgsfield_mcp.py`, `instagram.py` | External clients |
| `.../auth.py`, `ab_tests.py`, `insta_dashboard.py`, `reel_analytics.py`, `trends.py` | Login, A/B stats, dashboard maths, insight sync, idea engine |
| `apps/web/src/pages/` | Reels, InstagramDashboard, Experiments, Analytics, Login |
| `apps/web/src/theme.css`, `theme.ts`, `components/ShaderBackground.tsx` | Clay + glass theme, light/dark switch, WebGL background |
| `infra/railway/`, `infra/n8n/workflows/reels-*.json` | Deployment guide, Dockerfiles, n8n schedules |

## Next steps

1. In n8n, run each of the three imported workflows once, then switch them Active. If n8n is ever
   wiped again: create the owner, make an API key, put it in `env/.env`, run
   `python scripts/n8n_import_workflows.py`.
2. Press **Connect Higgsfield** on the live Reels page; raise `HIGGSFIELD_DAILY_CREDIT_LIMIT` when the
   trial ends, then `python scripts/railway_sync_env.py --deploy`.
3. Approve one reel and watch it stop at "Video ready". If it looks right, set
   `INSTAGRAM_PUBLISH_ENABLED=true` and sync.
4. Put a reminder in the calendar for the Meta token expiry (2027-01-31).
5. Optional: Cloudflare R2 for media hosting (`[MEDIA]` keys) so Instagram fetches from your bucket
   instead of Higgsfield's link.

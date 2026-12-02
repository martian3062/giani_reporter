# Railway: Reels app + n8n

Two services in the `giani-reporter` Railway project, both live:

| Service | What it runs | Built from | Storage | Budget |
|---|---|---|---|---|
| `app` | FastAPI API **and** the built dashboard in one container (Reels pipeline, Higgsfield connect, analytics, newsroom) | [app.Dockerfile](app.Dockerfile) | volume at `/data` (SQLite) | ~$2/mo; sleeps when idle |
| `n8n` | Schedules: daily ideas, pipeline checks, analytics sync | the official image `docker.n8n.io/n8nio/n8n:2.30.5` | volume at `/home/node/.n8n` | ~$2/mo; always on |

Railway Hobby is $5/month including $5 of usage, so keeping both under that keeps the bill at $5.

**No config file, on purpose.** Railway deprecated config-as-code files (`railway.json` /
`railway.toml`) in favour of Infrastructure as Code (`.railway/railway.ts`). Its docs say existing
files only keep working until 2026-12-01 and that new services cannot opt in; its API also rejects
setting a config-file path (tried with a relative path). A `railway.json` here, with an absolute
path or not, would therefore not be loaded, and a reviewer suggesting one is working from older
docs. The Dockerfile is selected by the **`RAILWAY_DOCKERFILE_PATH`** variable, which Railway
documents, plus a service setting. The `app` service's build and deploy settings:

| Setting | Value |
|---|---|
| Dockerfile path | `infra/railway/app.Dockerfile`: variable `RAILWAY_DOCKERFILE_PATH` (set by `scripts/railway_sync_env.py`) and the service setting |
| Healthcheck path | `/api/health` (120 s timeout) |
| Serverless (sleep when idle) | on |
| Restart policy | on failure, 5 retries |

Set them in the dashboard (**app → Settings**) when recreating the service. There is no
Dockerfile at the repository root, so without the Dockerfile path the build will not work.

## How a reel gets made

```
08:30 n8n ─► /api/research/refresh ─► /api/reels/suggest ─► Muse reads Google Trends,
                                                            newsroom stories, past results
                                                            └─► ideas wait on the dashboard
You click "Yes, make this reel"
   └─► Higgsfield quote (estimate_video_cost) vs live balance and today's credit cap
       (cap check + reservation are one atomic database step)
       └─► generate exactly the quoted request: grok_video_v15_lite, 9:16, 5 s (5 credits)
           on YOUR Higgsfield subscription via the official MCP connector ─► (R2 copy if set)
           └─► Instagram REELS container ─► publish ─► confirmed permalink
09:15 / 13:15 / 19:15 n8n ─► /api/reels/tick  (resumes anything waiting)
22:00 n8n ─► /api/analytics/sync  (followers, reach, views, likes, shares, saves)
```

Safety rails, all in code: the daily Higgsfield credit cap and the monthly Muse cap (both
reserved atomically before any paid call), the Instagram daily post limit,
`INSTAGRAM_PUBLISH_ENABLED` as a master switch, and a publish whose answer is lost being
resolved from Instagram's container status rather than re-posted.

## Operator scripts

Run from the repository root with the Railway CLI logged in (`railway login`) and linked.

| Script | Uses | What it does |
|---|---|---|
| [../../scripts/railway_sync_env.py](../../scripts/railway_sync_env.py) | every app key in `env/.env` | Copies them to the `app` service over stdin (never printed). `--deploy` restarts the app. |
| [../../scripts/n8n_import_workflows.py](../../scripts/n8n_import_workflows.py) | `N8N_BASE_URL`, `N8N_API_KEY` | Imports the `reels-*.json` workflows into n8n (inactive), skipping ones that exist. |

`N8N_BASE_URL` and `N8N_API_KEY` are read only by the import script; the app never needs them.

## App service

Variables: everything in [../../env/.env.example](../../env/.env.example) except the `N8N_*`
keys, plus these, which the sync script sets for you:

```dotenv
PORT=8000
RAILWAY_RUN_UID=0                       # lets the app write to its /data volume
RAILWAY_DOCKERFILE_PATH=infra/railway/app.Dockerfile
REQUIRE_AUTH=true                       # refuse to serve until DASHBOARD_PASSWORD is set
NEWSROOM_LIVE_RESEARCH=true
NEWSROOM_PUBLIC_BASE_URL=https://<app-domain>
NEWSROOM_CORS_ORIGINS=https://<app-domain>
```

Deploy the code with `railway up --service app` (honours `.gitignore` and `.railwayignore`, so
`env/` is never uploaded), or connect the service to GitHub once pushes work.

After the first deploy, sign in to the dashboard and press **Connect Higgsfield** once.

## n8n service

Created from the image, not from this repository. [n8n.Dockerfile](n8n.Dockerfile) is the
alternative if you would rather build n8n from GitHub (it bakes the workflows into the image).

1. **New service → Docker image** `docker.n8n.io/n8nio/n8n:2.30.5`.
2. **Settings → Networking → Generate Domain**, target port `5678`.
3. **Add a Volume** mounted at `/home/node/.n8n`.
4. Variables (replace `your-n8n.up.railway.app`):

```dotenv
N8N_HOST=your-n8n.up.railway.app
N8N_PORT=5678
N8N_PROTOCOL=https
N8N_EDITOR_BASE_URL=https://your-n8n.up.railway.app/
WEBHOOK_URL=https://your-n8n.up.railway.app/
N8N_PROXY_HOPS=1
N8N_SECURE_COOKIE=true
N8N_ENCRYPTION_KEY=<generate>
N8N_USER_MANAGEMENT_JWT_SECRET=<generate>
N8N_ENFORCE_SETTINGS_FILE_PERMISSIONS=true
N8N_DIAGNOSTICS_ENABLED=false
N8N_PERSONALIZATION_ENABLED=false
N8N_BLOCK_ENV_ACCESS_IN_NODE=false
N8N_DEFAULT_BINARY_DATA_MODE=filesystem
EXECUTIONS_DATA_PRUNE=true
EXECUTIONS_DATA_MAX_AGE=336
GENERIC_TIMEZONE=Asia/Kolkata
TZ=Asia/Kolkata
RAILWAY_RUN_UID=0
N8N_USER_FOLDER=/home/node
TELEGRAM_ENABLED=false
REELS_APP_URL=https://<app-domain>
AUTOMATION_API_KEY=<same value as on the app service>
```

> **`N8N_USER_FOLDER=/home/node` is required with `RAILWAY_RUN_UID=0`.** Running as root
> moves n8n's default data folder to `/root/.n8n`, which is *not* the volume, so every
> restart silently wipes the owner account, API keys, workflows and credentials. With this
> variable n8n uses `/home/node/.n8n`, the volume mount. Check after setup: restart n8n and
> confirm the logs do not show `InitialMigration` again.

Generate the two secrets as two separate values (`python -c "import secrets; print(secrets.token_hex(32))"`).

- **`N8N_ENCRYPTION_KEY` must never change after first boot.** n8n encrypts every saved credential with it. Keep a copy in your password manager.
- `WEBHOOK_URL` is what n8n uses to build OAuth callback and webhook addresses.

5. Open the domain and **create the owner account immediately**: until you do, anyone who
   finds the URL can claim the instance.
6. **Settings → n8n API → Create an API key**, put it in `env/.env` as `N8N_API_KEY`, then
   `python scripts/n8n_import_workflows.py`. Run each workflow once with **Execute workflow**,
   then switch it to **Active**.

## Meta / Instagram

Instagram publishing runs in the `app` service, behind its safety gates, using the
`META_*` / `INSTAGRAM_*` keys in `env/.env`. n8n does not need Meta credentials. If you build
an n8n workflow that posts to Instagram directly, it bypasses those gates.

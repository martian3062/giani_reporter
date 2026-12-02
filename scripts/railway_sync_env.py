"""Copy env/.env into the Railway `app` service without printing any value.

Usage (from the repository root, with the Railway CLI logged in and linked):

    python scripts/railway_sync_env.py            # set changed/new variables
    python scripts/railway_sync_env.py --deploy   # ...then redeploy the app

Values travel to the Railway CLI on stdin, never on the command line, so they
do not appear in process lists or shell history. Empty values are skipped.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICE = "app"
APP_DOMAIN = "https://app-production-74c77112.up.railway.app"

# Variables the n8n service needs instead; never sent to the app.
SKIP = {"N8N_API_KEY", "N8N_BASE_URL"}

FIXED = {
    "PORT": "8000",
    "RAILWAY_RUN_UID": "0",
    "RAILWAY_DOCKERFILE_PATH": "infra/railway/app.Dockerfile",
    "REQUIRE_AUTH": "true",
    "NEWSROOM_LIVE_RESEARCH": "true",
    "NEWSROOM_PUBLIC_BASE_URL": APP_DOMAIN,
    "NEWSROOM_CORS_ORIGINS": APP_DOMAIN,
}


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("\"'")
    return values


def railway(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    exe = "railway.cmd" if sys.platform == "win32" else "railway"
    return subprocess.run([exe, *args], input=stdin, text=True, capture_output=True, cwd=ROOT)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--deploy", action="store_true", help="redeploy after setting variables")
    args = parser.parse_args()

    env = {k: v for k, v in read_env(ROOT / "env" / ".env").items() if v and k not in SKIP}
    env.update(FIXED)
    failed = []
    for key in sorted(env):
        result = railway("variable", "set", key, "--stdin", "--skip-deploys", "--service", SERVICE, stdin=env[key])
        status = "ok" if result.returncode == 0 else "FAILED"
        if result.returncode != 0:
            failed.append(key)
        print(f"{status:6} {key}")
    if failed:
        print(f"\n{len(failed)} variable(s) failed: {', '.join(failed)}")
        return 1
    print(f"\n{len(env)} variables set on '{SERVICE}'.")
    if args.deploy:
        result = railway("service", "redeploy", "--service", SERVICE, "--yes")
        print("redeploy:", "started" if result.returncode == 0 else result.stderr.strip()[:300])
    return 0


if __name__ == "__main__":
    sys.exit(main())

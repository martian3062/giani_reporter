"""Import the Reels workflows into n8n through its public API.

Reads N8N_BASE_URL and N8N_API_KEY from env/.env (the only consumer of those
two keys; the app itself never talks to the n8n API). Workflows arrive
inactive; run each once in n8n, then switch it to Active. Workflows that
already exist (same name) are skipped, so re-running is safe.

    python scripts/n8n_import_workflows.py
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((ROOT / "infra" / "n8n" / "workflows").glob("reels-*.json"))
SETTINGS_ALLOWED = ("executionOrder", "timezone", "saveManualExecutions", "saveExecutionProgress")


def read_env() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in (ROOT / "env" / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("\"'")
    return values


def main() -> int:
    env = read_env()
    base = env.get("N8N_BASE_URL", "").rstrip("/")
    key = env.get("N8N_API_KEY", "")
    if not base or not key:
        print("Set N8N_BASE_URL and N8N_API_KEY in env/.env first.")
        return 1

    def api(method: str, path: str, body: dict | None = None) -> dict:
        request = urllib.request.Request(
            f"{base}/api/v1{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"X-N8N-API-KEY": key, "Content-Type": "application/json", "Accept": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)

    try:
        existing = {w["name"]: w["id"] for w in api("GET", "/workflows?limit=250").get("data", [])}
    except urllib.error.HTTPError as exc:
        print(f"n8n refused the API key (HTTP {exc.code}). Create a new one: Settings -> n8n API.")
        return 1

    for path in WORKFLOWS:
        workflow = json.loads(path.read_text(encoding="utf-8"))
        name = workflow["name"]
        if name in existing:
            print(f"exists   {name}: {base}/workflow/{existing[name]}")
            continue
        body = {
            "name": name,
            "nodes": workflow["nodes"],
            "connections": workflow["connections"],
            "settings": {k: v for k, v in workflow.get("settings", {}).items() if k in SETTINGS_ALLOWED},
        }
        created = api("POST", "/workflows", body)
        print(f"created  {name}: {base}/workflow/{created['id']} (inactive)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

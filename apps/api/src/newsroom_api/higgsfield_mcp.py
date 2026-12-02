"""Connect to Higgsfield with the owner's own subscription, via Higgsfield's
official MCP server (https://mcp.higgsfield.ai/mcp).

Generations made this way spend the account's subscription credits at
standard rates (no API key, no USD API balance). Facts below come from the
server's published OAuth metadata:

* Protected resource: https://mcp.higgsfield.ai/mcp, scopes ``openid email offline_access``
* Authorization server: https://mcp.higgsfield.ai/oauth2 with dynamic client
  registration (``/register``), authorization code + PKCE (S256), refresh tokens.

Flow: the owner clicks "Connect Higgsfield" on the dashboard, signs in on
higgsfield.ai, and is redirected back to ``/api/higgsfield/callback``. The
refresh token is stored in the app's SQLite database; access tokens are
refreshed automatically. Disconnecting deletes them.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx

from .reels_store import ReelStore

MCP_URL = "https://mcp.higgsfield.ai/mcp"
OAUTH_BASE = "https://mcp.higgsfield.ai/oauth2"
SCOPES = "openid email offline_access"
PROTOCOL_VERSION = "2025-06-18"

_CLIENT_KEY = "higgsfield.oauth_client"
_TOKENS_KEY = "higgsfield.tokens"
_PENDING_KEY = "higgsfield.pending"
_TOOLS_KEY = "higgsfield.tools"


class HiggsfieldMCPError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool = False, auth: bool = False):
        super().__init__(message)
        self.retryable = retryable
        self.auth = auth


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def _parse_rpc_response(response: httpx.Response, request_id: int) -> dict[str, Any]:
    """Streamable HTTP answers with JSON or with an SSE stream of JSON-RPC messages."""
    content_type = response.headers.get("content-type", "")
    messages: list[Any] = []
    if "text/event-stream" in content_type:
        data_lines: list[str] = []
        for line in response.text.splitlines():
            if line.startswith("data:"):
                data_lines.append(line[5:].strip())
            elif not line.strip() and data_lines:
                messages.append(json.loads("\n".join(data_lines)))
                data_lines = []
        if data_lines:
            messages.append(json.loads("\n".join(data_lines)))
    elif response.content:
        body = response.json()
        messages = body if isinstance(body, list) else [body]
    for message in messages:
        if isinstance(message, dict) and message.get("id") == request_id:
            if "error" in message:
                error = message["error"] or {}
                raise HiggsfieldMCPError(f"MCP error {error.get('code')}: {error.get('message')}")
            return message.get("result") or {}
    raise HiggsfieldMCPError("MCP server sent no result", retryable=True)


class HiggsfieldMCP:
    def __init__(self, store: ReelStore, *, transport: httpx.AsyncBaseTransport | None = None):
        self.store = store
        self._transport = transport
        self._session_id: str | None = None
        self._next_id = 1

    # --- connection state ------------------------------------------------------

    @property
    def connected(self) -> bool:
        tokens = self.store.get_state(_TOKENS_KEY) or {}
        return bool(tokens.get("refresh_token") or tokens.get("access_token"))

    def connection_info(self) -> dict[str, Any]:
        tokens = self.store.get_state(_TOKENS_KEY) or {}
        tools = self.store.get_state(_TOOLS_KEY) or []
        return {
            "connected": self.connected,
            "account": tokens.get("account", ""),
            "connected_at": tokens.get("connected_at", ""),
            "tools": [t.get("name") for t in tools],
        }

    def disconnect(self) -> None:
        for key in (_TOKENS_KEY, _PENDING_KEY, _TOOLS_KEY):
            self.store.set_state(key, None)
        self._session_id = None

    # --- OAuth ---------------------------------------------------------------------

    async def _client_id(self, redirect_uri: str) -> str:
        client = self.store.get_state(_CLIENT_KEY) or {}
        if client.get("client_id") and redirect_uri in client.get("redirect_uris", []):
            return client["client_id"]
        async with httpx.AsyncClient(timeout=20, transport=self._transport) as http:
            response = await http.post(
                f"{OAUTH_BASE}/register",
                json={
                    "client_name": "Giani Reels Autopilot",
                    "redirect_uris": [redirect_uri],
                    "grant_types": ["authorization_code", "refresh_token"],
                    "response_types": ["code"],
                    "token_endpoint_auth_method": "none",
                    "scope": SCOPES,
                },
            )
        if response.status_code >= 400:
            raise HiggsfieldMCPError(f"Higgsfield client registration failed: HTTP {response.status_code} {response.text[:200]}")
        registered = response.json()
        self.store.set_state(_CLIENT_KEY, {"client_id": registered["client_id"], "redirect_uris": [redirect_uri]})
        return registered["client_id"]

    async def authorization_url(self, redirect_uri: str) -> str:
        client_id = await self._client_id(redirect_uri)
        verifier, challenge = _pkce()
        state = secrets.token_urlsafe(24)
        self.store.set_state(_PENDING_KEY, {"state": state, "verifier": verifier, "redirect_uri": redirect_uri, "at": time.time()})
        query = urlencode({
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": SCOPES,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "resource": MCP_URL,
            "prompt": "consent",
        })
        return f"{OAUTH_BASE}/authorize?{query}"

    async def complete_authorization(self, code: str, state: str) -> None:
        pending = self.store.get_state(_PENDING_KEY) or {}
        if not pending or not secrets.compare_digest(str(pending.get("state", "")), state or ""):
            raise HiggsfieldMCPError("This sign-in link is stale or was not started here. Press Connect again.", auth=True)
        if time.time() - float(pending.get("at", 0)) > 900:
            raise HiggsfieldMCPError("Sign-in took longer than 15 minutes. Press Connect again.", auth=True)
        client_id = await self._client_id(pending["redirect_uri"])
        await self._token_request({
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": pending["redirect_uri"],
            "client_id": client_id,
            "code_verifier": pending["verifier"],
            "resource": MCP_URL,
        })
        self.store.set_state(_PENDING_KEY, None)

    async def _token_request(self, form: dict[str, str]) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=20, transport=self._transport) as http:
            response = await http.post(f"{OAUTH_BASE}/token", data=form)
        if response.status_code >= 400:
            raise HiggsfieldMCPError(
                f"Higgsfield sign-in failed: HTTP {response.status_code} {response.text[:200]}",
                auth=response.status_code in (400, 401), retryable=response.status_code >= 500,
            )
        token = response.json()
        previous = self.store.get_state(_TOKENS_KEY) or {}
        stored = {
            "access_token": token["access_token"],
            "refresh_token": token.get("refresh_token") or previous.get("refresh_token", ""),
            "expires_at": time.time() + int(token.get("expires_in") or 3600) - 60,
            "connected_at": previous.get("connected_at") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "account": previous.get("account", ""),
            # The client that issued these tokens; refresh must use the same one
            # even if a later Connect registers a client for another address.
            "client_id": form.get("client_id") or previous.get("client_id", ""),
        }
        self.store.set_state(_TOKENS_KEY, stored)
        return stored

    async def _access_token(self) -> str:
        tokens = self.store.get_state(_TOKENS_KEY) or {}
        if not tokens:
            raise HiggsfieldMCPError("Higgsfield is not connected. Press Connect Higgsfield on the dashboard.", auth=True)
        if tokens.get("access_token") and time.time() < float(tokens.get("expires_at", 0)):
            return tokens["access_token"]
        if not tokens.get("refresh_token"):
            raise HiggsfieldMCPError("Higgsfield sign-in expired. Press Connect Higgsfield again.", auth=True)
        client_id = tokens.get("client_id") or (self.store.get_state(_CLIENT_KEY) or {}).get("client_id", "")
        refreshed = await self._token_request({
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": client_id,
            "resource": MCP_URL,
        })
        return refreshed["access_token"]

    # --- MCP (streamable HTTP, JSON-RPC 2.0) -----------------------------------------

    async def _post(self, payload: dict[str, Any], *, retry_auth: bool = True) -> httpx.Response:
        headers = {
            "Authorization": f"Bearer {await self._access_token()}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "MCP-Protocol-Version": PROTOCOL_VERSION,
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        try:
            async with httpx.AsyncClient(timeout=180, transport=self._transport) as http:
                response = await http.post(MCP_URL, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise HiggsfieldMCPError(f"Higgsfield unreachable: {type(exc).__name__}", retryable=True) from exc
        if response.status_code == 401 and retry_auth:
            tokens = self.store.get_state(_TOKENS_KEY) or {}
            tokens["expires_at"] = 0  # force a refresh once
            self.store.set_state(_TOKENS_KEY, tokens)
            return await self._post(payload, retry_auth=False)
        if response.status_code == 404 and self._session_id:
            self._session_id = None  # session expired server-side
            raise HiggsfieldMCPError("MCP session expired", retryable=True)
        if response.status_code == 401:
            raise HiggsfieldMCPError("Higgsfield rejected the sign-in. Press Connect Higgsfield again.", auth=True)
        if response.status_code >= 400:
            raise HiggsfieldMCPError(
                f"Higgsfield MCP HTTP {response.status_code}: {response.text[:200]}",
                retryable=response.status_code in (429, 500, 502, 503, 504),
            )
        return response

    async def _ensure_session(self) -> None:
        if self._session_id is not None:
            return
        request_id = self._take_id()
        response = await self._post({
            "jsonrpc": "2.0", "id": request_id, "method": "initialize",
            "params": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "giani-reels", "version": "1.0"},
            },
        })
        _parse_rpc_response(response, request_id)
        self._session_id = response.headers.get("mcp-session-id", "")
        await self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _take_id(self) -> int:
        self._next_id += 1
        return self._next_id

    async def rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        await self._ensure_session()
        request_id = self._take_id()
        try:
            response = await self._post({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}})
        except HiggsfieldMCPError as exc:
            if exc.retryable and self._session_id is None:
                await self._ensure_session()
                response = await self._post({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}})
            else:
                raise
        return _parse_rpc_response(response, request_id)

    async def list_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        cursor = None
        for _ in range(10):
            result = await self.rpc("tools/list", {"cursor": cursor} if cursor else {})
            tools.extend(result.get("tools") or [])
            cursor = result.get("nextCursor")
            if not cursor:
                break
        self.store.set_state(_TOOLS_KEY, [{"name": t.get("name"), "description": t.get("description", ""), "inputSchema": t.get("inputSchema", {})} for t in tools])
        return tools

    def cached_tools(self) -> list[dict[str, Any]]:
        return self.store.get_state(_TOOLS_KEY) or []

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Call a tool; returns structuredContent if given, else parsed text content."""
        result = await self.rpc("tools/call", {"name": name, "arguments": arguments})
        texts = [c.get("text", "") for c in result.get("content") or [] if c.get("type") == "text"]
        if result.get("isError"):
            raise HiggsfieldMCPError(f"Higgsfield {name}: {' '.join(texts)[:300] or 'tool error'}")
        if isinstance(result.get("structuredContent"), dict):
            return result["structuredContent"]
        joined = "\n".join(texts).strip()
        try:
            parsed = json.loads(joined)
            return parsed if isinstance(parsed, dict) else {"value": parsed, "text": joined}
        except ValueError:
            return {"text": joined}


# --- reel video on top of the MCP tools ----------------------------------------
# Shapes verified against the live server (Nov 2026):
#   estimate_video_cost -> {"cost": {"credits": 5, ...}, "quote_ref": "quote:..."}
#   job_status          -> {"generation": {"status": "completed", "results": {"rawUrl": "...mp4"}}}
#   balance             -> {"credits": 67, "subscription_plan_type": "lite"}

FAILED_STATES = {"failed", "nsfw", "ip_detected", "canceled", "cancelled", "error", "rejected"}
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


class HiggsfieldVideo:
    """The four calls the reel pipeline needs, on the owner's own account."""

    def __init__(self, mcp: HiggsfieldMCP):
        self.mcp = mcp

    @staticmethod
    def params(model: str, prompt: str, duration: int) -> dict[str, Any]:
        return {"model": model, "prompt": prompt, "aspect_ratio": "9:16", "duration": duration}

    async def quote(self, params: dict[str, Any]) -> tuple[float, str]:
        result = await self.mcp.call_tool("estimate_video_cost", {"params": params})
        cost = result.get("cost")
        credits = cost.get("credits") if isinstance(cost, dict) else cost
        try:
            return float(credits), str(result.get("quote_ref") or "")
        except (TypeError, ValueError) as exc:
            raise HiggsfieldMCPError("Higgsfield quote had no credit cost") from exc

    async def submit(self, params: dict[str, Any], quote_ref: str = "") -> str:
        """Start one headless generation; with a quote_ref, exactly the quoted request."""
        request = {"index": 0, "params": {"ref": quote_ref} if quote_ref else params}
        result = await self.mcp.call_tool("generate_video_batch", {"requests": [request]})
        for key in ("jobs", "results", "items", "requests"):
            for item in result.get(key) or []:
                if isinstance(item, dict):
                    if item.get("error") and not (item.get("job_id") or item.get("id")):
                        raise HiggsfieldMCPError(f"Higgsfield refused the generation: {item['error']}")
                    job_id = item.get("job_id") or item.get("jobId") or item.get("id")
                    if job_id:
                        return str(job_id)
        found = _UUID.search(json.dumps(result))
        if found:
            return found.group(0)
        raise HiggsfieldMCPError(f"Higgsfield returned no job id: {json.dumps(result)[:200]}")

    async def job(self, job_id: str) -> tuple[str, str, str]:
        """Return (status, video_url, error)."""
        result = await self.mcp.call_tool("job_status", {"jobId": job_id})
        generation = result.get("generation") if isinstance(result.get("generation"), dict) else result
        status = str(generation.get("status") or "").lower()
        results = generation.get("results") or {}
        url = ""
        if isinstance(results, dict):
            url = str(results.get("rawUrl") or results.get("url") or "")
        elif isinstance(results, list) and results and isinstance(results[0], dict):
            url = str(results[0].get("rawUrl") or results[0].get("url") or "")
        return status, url, str(generation.get("error") or "")

    async def balance(self) -> dict[str, Any]:
        return await self.mcp.call_tool("balance", {})

"""Meta Muse reasoning client (OpenAI-compatible chat completions).

Every call reserves its worst-case cost against REASONING_MONTHLY_BUDGET_USD
in one atomic database step *before* it is sent, so concurrent calls cannot
overshoot the cap. The reservation becomes the real token cost on success and
is refunded when the request was never sent or was rejected.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from .reels_config import ReelSettings
from .reels_store import ReelStore


class MuseError(RuntimeError):
    pass


class BudgetExceeded(MuseError):
    pass


class _NotSent(Exception):
    """The request never reached Muse or was rejected: nothing was billed."""


def _approx_tokens(text: str) -> int:
    # ~4 characters per token for English; deliberately pessimistic.
    return max(1, len(text) // 3)


def extract_json(text: str) -> Any:
    """Pull the first JSON object or array out of a model reply."""
    fenced = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    candidate = fenced.group(1) if fenced else text
    for opener, closer in (("{", "}"), ("[", "]")):
        start = candidate.find(opener)
        end = candidate.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(candidate[start : end + 1])
            except ValueError:
                continue
    raise MuseError("Muse did not return valid JSON")


class MuseClient:
    def __init__(self, settings: ReelSettings, store: ReelStore, *, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self.store = store
        self._transport = transport

    def cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        s = self.settings
        return (
            prompt_tokens * s.muse_input_price_per_m + completion_tokens * s.muse_output_price_per_m
        ) / 1_000_000

    def month_spent(self) -> float:
        return self.store.spent("muse", month=self.store.local_month())

    def remaining_budget(self) -> float:
        return max(0.0, self.settings.reasoning_monthly_budget_usd - self.month_spent())

    async def chat_json(self, system: str, user: str, *, purpose: str, temperature: float = 0.7) -> Any:
        s = self.settings
        if not s.muse_configured:
            raise MuseError("MUSE_API_KEY is not set")
        worst_case = self.cost(_approx_tokens(system + user), s.muse_max_output_tokens)
        # Reserve the worst case atomically *before* sending, so concurrent
        # calls cannot all pass the same remaining-budget check.
        entry = self.store.reserve_spend(
            "muse", worst_case, limit=s.reasoning_monthly_budget_usd,
            month=self.store.local_month(), detail=f"{purpose}: reserved",
        )
        if entry is None:
            raise BudgetExceeded(
                f"Monthly reasoning budget reached (${self.month_spent():.2f} of "
                f"${s.reasoning_monthly_budget_usd:.2f})"
            )
        try:
            text, prompt_tokens, completion_tokens = await self._complete(system, user, temperature)
        except _NotSent as exc:
            self.store.finalize_spend(entry, state="refunded", detail=f"{purpose}: not sent")
            raise MuseError(str(exc)) from exc
        except MuseError:
            # Rejected or answered without usable output: Muse bills nothing for
            # a 4xx, but an unreadable 2xx or a timeout may have been billed, so
            # the worst-case reservation stays as the charge.
            raise
        self.store.finalize_spend(
            entry, state="charged", amount=self.cost(prompt_tokens, completion_tokens),
            detail=f"{purpose}: {prompt_tokens} in / {completion_tokens} out tokens",
        )
        return extract_json(text)

    async def _complete(self, system: str, user: str, temperature: float) -> tuple[str, int, int]:
        s = self.settings
        body = {
            "model": s.muse_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": s.muse_max_output_tokens,
        }
        if s.muse_reasoning_effort:
            body["reasoning_effort"] = s.muse_reasoning_effort
        try:
            async with httpx.AsyncClient(timeout=90, transport=self._transport) as client:
                response = await client.post(
                    f"{s.muse_base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {s.muse_api_key}"},
                    json=body,
                )
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise _NotSent(f"Muse request failed: {type(exc).__name__}") from exc
        except httpx.HTTPError as exc:
            raise MuseError(f"Muse request failed: {type(exc).__name__}") from exc
        if response.status_code >= 400:
            detail = response.text[:300]
            try:
                detail = response.json().get("error", {}).get("message") or detail
            except ValueError:
                pass
            # A rejected request is not billed.
            raise _NotSent(f"Muse HTTP {response.status_code}: {detail}")
        try:
            payload = response.json()
            choice = payload["choices"][0]
            text = choice["message"].get("content") or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise MuseError("Muse returned an unexpected response") from exc
        if not text.strip() and choice.get("finish_reason") == "length":
            raise MuseError(
                "Muse used its whole token limit on reasoning and wrote no answer; "
                "raise MUSE_MAX_OUTPUT_TOKENS or lower MUSE_REASONING_EFFORT"
            )
        usage = payload.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or _approx_tokens(system + user))
        completion_tokens = int(usage.get("completion_tokens") or _approx_tokens(text))
        return text, prompt_tokens, completion_tokens

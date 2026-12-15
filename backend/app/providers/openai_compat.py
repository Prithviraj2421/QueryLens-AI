"""OpenAI-compatible chat-completions adapter (Gemini compat endpoint, Groq, OpenRouter, ...)."""
from __future__ import annotations

import json
import re
from typing import Any, Optional

import httpx
from pydantic import ValidationError

from app.models.schemas import ExecutionMode, SQLPlan
from app.providers.base import ProviderError

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def extract_json_object(text: str) -> dict[str, Any]:
    """Parse a JSON object from model text, tolerating ```json fences and surrounding prose."""
    candidate = text.strip()
    m = _FENCE_RE.search(candidate)
    if m:
        candidate = m.group(1).strip()
    try:
        obj = json.loads(candidate)
    except json.JSONDecodeError:
        start, end = candidate.find("{"), candidate.rfind("}")
        if start == -1 or end <= start:
            raise ProviderError("invalid_response", "model did not return a JSON object")
        try:
            obj = json.loads(candidate[start:end + 1])
        except json.JSONDecodeError as exc:
            raise ProviderError("invalid_response", f"model returned malformed JSON ({exc.msg})") from exc
    if not isinstance(obj, dict):
        raise ProviderError("invalid_response", "model JSON is not an object")
    return obj


class OpenAICompatProvider:
    mode: ExecutionMode = "live_llm"

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 30.0,
                 name: str = "openai-compatible", transport: Optional[httpx.BaseTransport] = None) -> None:
        if not api_key:
            raise ProviderError("missing_key", "no API key configured")
        self.base_url = base_url.rstrip("/")
        self.model: Optional[str] = model
        self.name = name
        self._api_key = api_key  # never logged / never in repr
        self._client = httpx.Client(timeout=timeout, transport=transport)

    def __repr__(self) -> str:  # keep the key out of any accidental log line
        return f"OpenAICompatProvider(name={self.name!r}, model={self.model!r})"

    # ------------------------------------------------------------------ http
    def _chat(self, system: str, user: str, json_mode: bool) -> str:
        body: dict[str, Any] = {
            "model": self.model, "temperature": 0,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        try:
            resp = self._client.post(f"{self.base_url}/chat/completions", json=body,
                                     headers={"Authorization": f"Bearer {self._api_key}"})
        except httpx.TimeoutException as exc:
            raise ProviderError("timeout", "the model provider timed out") from exc
        except httpx.HTTPError as exc:
            raise ProviderError("unavailable", f"could not reach the model provider ({type(exc).__name__})") from exc
        sc = resp.status_code
        if sc in (401, 403):
            raise ProviderError("missing_key", "the model provider rejected the API key")
        if sc == 429:
            raise ProviderError("quota", "the model provider rate limit or quota was exceeded")
        if sc >= 500:
            raise ProviderError("unavailable", f"the model provider returned HTTP {sc}")
        if sc >= 400:
            raise ProviderError("invalid_response", f"the model provider rejected the request (HTTP {sc})")
        try:
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("invalid_response", "unexpected response shape from the model provider") from exc
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("invalid_response", "the model returned empty content")
        return content

    # ------------------------------------------------------------------ contract
    def plan(self, system: str, user: str) -> SQLPlan:
        obj = extract_json_object(self._chat(system, user, json_mode=True))
        try:
            return SQLPlan.model_validate(obj)
        except ValidationError as exc:
            raise ProviderError("invalid_response", f"plan failed schema validation ({exc.error_count()} errors)") from exc

    def complete_text(self, system: str, user: str) -> str:
        return self._chat(system, user, json_mode=False).strip()

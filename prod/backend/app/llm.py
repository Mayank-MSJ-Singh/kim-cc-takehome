"""Minimal OpenAI-compatible HTTP client (`/v1/chat/completions`).

Works identically with:
  - Local Ollama (`http://localhost:11434/v1`)
  - Local vLLM microservice (`http://localhost:8000/v1`)
  - Docker Model Runner (`http://localhost:12434/engines/llama.cpp/v1`)
  - Any serverless open-weights or commercial API (OpenRouter, Groq, OpenAI, etc.)

Pure stdlib (`urllib.request`) so there are zero extra dependencies.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Iterator

DEFAULT_BASE_URL = os.environ.get("LLM_BASE_URL", "http://localhost:11434/v1")
DEFAULT_MODEL = os.environ.get("LLM_MODEL", "gemma3:1b")
DEFAULT_API_KEY = os.environ.get("LLM_API_KEY", "")
DEFAULT_REASONING_EFFORT = os.environ.get("LLM_REASONING_EFFORT", "")


@dataclass
class LLMResponse:
    text: str
    model: str
    base_url: str
    latency_ms: float
    input_tokens: int
    output_tokens: int
    cost_usd: float
    raw: dict[str, Any]


class OpenAICompatClient:
    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        model: str = DEFAULT_MODEL,
        api_key: str = DEFAULT_API_KEY,
        timeout: int = 120,
        input_cost_per_m: float | None = None,
        output_cost_per_m: float | None = None,
        reasoning_effort: str = DEFAULT_REASONING_EFFORT,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self.reasoning_effort = reasoning_effort.strip()
        self.input_cost_per_m = (
            float(os.environ.get("LLM_INPUT_COST_PER_M", "0"))
            if input_cost_per_m is None
            else input_cost_per_m
        )
        self.output_cost_per_m = (
            float(os.environ.get("LLM_OUTPUT_COST_PER_M", "0"))
            if output_cost_per_m is None
            else output_cost_per_m
        )

    def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.0,
        max_tokens: int = 512,
        json_mode: bool = True,
    ) -> LLMResponse:
        url = f"{self.base_url}/chat/completions"
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        t0 = time.perf_counter()
        raw = self._post_json(url, payload, headers, allow_no_json_mode=json_mode)
        latency_ms = (time.perf_counter() - t0) * 1000.0

        choices = raw.get("choices") or []
        content = ""
        if choices:
            content = (choices[0].get("message") or {}).get("content") or ""

        usage = raw.get("usage") or {}
        in_tok = int(usage.get("prompt_tokens") or 0)
        out_tok = int(usage.get("completion_tokens") or 0)
        cost = (in_tok / 1_000_000.0) * self.input_cost_per_m + (
            out_tok / 1_000_000.0
        ) * self.output_cost_per_m

        return LLMResponse(
            text=content,
            model=str(raw.get("model") or self.model),
            base_url=self.base_url,
            latency_ms=round(latency_ms, 2),
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=round(cost, 8),
            raw=raw,
        )

    def chat_stream(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.0,
        max_tokens: int = 512,
    ) -> Iterator[tuple[str, str]]:
        """Stream plain-text token deltas from an OpenAI-compatible SSE endpoint.

        Yields `(delta_text, model_name)` tuples as they arrive.
        """
        url = f"{self.base_url}/chat/completions"
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort

        headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        active_model = self.model
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    if chunk.get("model"):
                        active_model = str(chunk["model"])
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = (choices[0].get("delta") or {}).get("content")
                    if delta:
                        yield delta, active_model
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"LLM stream HTTP {e.code} from {url}: {body[:400]}") from e

    def _post_json(
        self,
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str],
        allow_no_json_mode: bool,
    ) -> dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            # Graceful fallback if an OpenAI-compatible server rejects response_format
            if allow_no_json_mode and e.code == 400 and "response_format" in body.lower():
                fallback_payload = dict(payload)
                fallback_payload.pop("response_format", None)
                return self._post_json(url, fallback_payload, headers, allow_no_json_mode=False)
            raise RuntimeError(f"LLM HTTP {e.code} from {url}: {body[:400]}") from e

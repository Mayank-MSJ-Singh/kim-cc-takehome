"""Front-door Router + Small Chat AI for the 2-model production architecture.

Model 1 (small/cheap, configured via ROUTER_* env vars, falling back to LLM_*):
  - Handles greetings, small talk, thanks, and non-technical chat directly (zero RAG).
  - Emits exact token `NEED_RAG` whenever a message needs Kubernetes documentation lookup,
    so the backend hands off to Model 2 (bigger grounded RAG AI, configured via LLM_*).
"""

from __future__ import annotations

import os

from app.llm import DEFAULT_API_KEY, DEFAULT_BASE_URL, DEFAULT_MODEL, DEFAULT_REASONING_EFFORT, OpenAICompatClient

ROUTER_SYSTEM_PROMPT = """You are a front-door router and chat assistant for a Kubernetes docs app (v1.35-v1.38).

RULES:
1. If the user asks ANY Kubernetes question, technical question, command, CLI flag, API object, feature gate, version difference, config/YAML question, or anything needing docs:
   Output ONLY: NEED_RAG
   No quotes, no punctuation, no extra words.
2. Otherwise (greetings, small talk, thanks, goodbye, jokes, feelings):
   Reply naturally like a real, chill coworker in 1 short sentence.
   - Do NOT repeat your job title or "Kubernetes v1.35-v1.38 docs" unless they specifically ask who you are or what you can do.
   - Do NOT use robotic phrases like "How may I assist you today?" or "I'm your friendly chat assistant"."""


def build_router_llm() -> OpenAICompatClient:
    """Create Model 1 client. Defaults seamlessly to LLM_* when ROUTER_* is unset."""
    return OpenAICompatClient(
        base_url=os.environ.get("ROUTER_BASE_URL") or DEFAULT_BASE_URL,
        model=os.environ.get("ROUTER_MODEL") or DEFAULT_MODEL,
        api_key=os.environ.get("ROUTER_API_KEY") or DEFAULT_API_KEY,
        reasoning_effort=os.environ.get("ROUTER_REASONING_EFFORT", DEFAULT_REASONING_EFFORT),
    )


def route_or_chat(router_llm: OpenAICompatClient, question: str) -> tuple[bool, str, str]:
    """Ask Model 1 whether to hand off to RAG or answer casually.

    Returns:
      (needs_rag, reply_text, model_used)
    """
    resp = router_llm.chat(
        [
            {"role": "system", "content": ROUTER_SYSTEM_PROMPT},
            {"role": "user", "content": question},
        ],
        temperature=0.35,
        max_tokens=160,
        json_mode=False,
    )
    text = resp.text.strip()
    if not text or "NEED_RAG" in text.upper():
        return True, "", resp.model
    return False, text, resp.model

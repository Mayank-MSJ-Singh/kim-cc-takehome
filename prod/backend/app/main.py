"""FastAPI production backend for the multi-version Kubernetes docs assistant.

Endpoints:
  GET  /health  -> Qdrant connectivity, indexed collections, active model, cache stats
  POST /ask     -> { answer, quotes, versions, route_mode, weak_match, abstained, cached, latency_ms, model }
"""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.assistant import DEFAULT_FUSION, DEFAULT_MODE, K8sAssistant
from app.cache import ExactResponseCache, make_cache_key
from app.llm import DEFAULT_BASE_URL, DEFAULT_MODEL, OpenAICompatClient
from app.router import route_query

ALLOWED_ORIGINS = [
    o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "*").split(",") if o.strip()
]
RATE_LIMIT_PER_MIN = int(os.environ.get("RATE_LIMIT_PER_MIN", "30"))
CACHE_ENABLED = os.environ.get("CACHE_ENABLED", "true").strip().lower() not in ("0", "false", "no")
CACHE_MAX_SIZE = int(os.environ.get("CACHE_MAX_SIZE", "2048"))
PROMPT_VERSION = os.environ.get("PROMPT_VERSION", "auto_json_v2")


class SimpleRateLimiter:
    """Thread-safe per-IP sliding-window rate limiter (60s window)."""

    def __init__(self, limit_per_min: int) -> None:
        self.limit = limit_per_min
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, client_ip: str) -> bool:
        if self.limit <= 0:
            return True
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            dq = self._hits[client_ip]
            while dq and dq[0] < cutoff:
                dq.popleft()
            if len(dq) >= self.limit:
                return False
            dq.append(now)
            return True


state: dict[str, Any] = {
    "assistant": None,
    "cache": ExactResponseCache(max_size=CACHE_MAX_SIZE, enabled=CACHE_ENABLED),
    "limiter": SimpleRateLimiter(RATE_LIMIT_PER_MIN),
}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    llm = OpenAICompatClient(base_url=DEFAULT_BASE_URL, model=DEFAULT_MODEL)
    state["assistant"] = K8sAssistant(
        llm=llm,
        fusion=DEFAULT_FUSION,
        mode=DEFAULT_MODE,
        embed_device=os.environ.get("EMBED_DEVICE", "cpu"),
    )
    yield


app = FastAPI(
    title="Multi-Version Kubernetes Docs Assistant",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


class AskRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=500, description="User question")


class QuoteOut(BaseModel):
    version: str
    file: str
    text: str


class AskResponse(BaseModel):
    answer: str
    quotes: list[QuoteOut]
    versions: list[str]
    route_mode: str
    weak_match: bool
    abstained: bool
    cached: bool
    latency_ms: float
    model: str


@app.get("/health")
def health() -> dict[str, Any]:
    assistant: K8sAssistant | None = state.get("assistant")
    cache: ExactResponseCache = state["cache"]
    qdrant_ok = False
    collections: list[str] = []
    if assistant is not None:
        try:
            col_resp = assistant.retriever.client.get_collections()
            collections = sorted(c.name for c in col_resp.collections)
            qdrant_ok = len(collections) > 0
        except Exception as exc:
            return {
                "status": "degraded",
                "qdrant_ok": False,
                "error": str(exc),
                "model": DEFAULT_MODEL,
                "cache": cache.stats(),
            }
    return {
        "status": "ok" if qdrant_ok else "degraded",
        "qdrant_ok": qdrant_ok,
        "collections": collections,
        "versions": list(assistant.retriever.branches.keys()) if assistant else [],
        "model": DEFAULT_MODEL,
        "fusion": DEFAULT_FUSION,
        "mode": DEFAULT_MODE,
        "cache": cache.stats(),
    }


@app.post("/ask", response_model=AskResponse)
def ask_endpoint(req: AskRequest, request: Request) -> AskResponse:
    assistant: K8sAssistant | None = state.get("assistant")
    if assistant is None:
        raise HTTPException(status_code=503, detail="Assistant is still initializing")

    client_ip = (
        request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        or (request.client.host if request.client else "unknown")
    )
    if not state["limiter"].allow(client_ip):
        raise HTTPException(status_code=429, detail="Rate limit exceeded; please slow down.")

    question = req.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Question cannot be empty.")

    t0 = time.perf_counter()
    route = route_query(question, assistant.retriever.branches)
    shas = [assistant.retriever.branches[v].commit_sha for v in route.versions if v in assistant.retriever.branches]
    cache_key = make_cache_key(
        query=question,
        versions=route.versions,
        commit_shas=shas,
        fusion=assistant.fusion,
        model=assistant.llm.model,
        prompt_version=PROMPT_VERSION,
    )

    cache: ExactResponseCache = state["cache"]
    hit = cache.get(cache_key)
    if hit is not None:
        hit["cached"] = True
        hit["latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
        return AskResponse(**hit)

    try:
        res = assistant.ask(question)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Upstream inference error: {exc}") from exc

    payload = {
        "answer": res.answer,
        "quotes": res.quotes,
        "versions": res.target_versions,
        "route_mode": res.route_mode,
        "weak_match": res.weak_match,
        "abstained": res.abstained,
        "cached": False,
        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        "model": res.model,
    }
    cache.set(cache_key, payload)
    return AskResponse(**payload)

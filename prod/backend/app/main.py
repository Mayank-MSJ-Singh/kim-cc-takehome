"""FastAPI production backend for the multi-version Kubernetes docs assistant.

Endpoints:
  GET  /health  -> Qdrant connectivity, indexed collections, active model, cache stats
  POST /ask     -> { answer, quotes, versions, route_mode, weak_match, abstained, cached, latency_ms, model }
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Any, Iterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.assistant import DEFAULT_FUSION, DEFAULT_MODE, K8sAssistant
from app.cache import ValkeyCache, make_cache_key, make_semantic_scope, normalize_query
from app.llm import DEFAULT_BASE_URL, DEFAULT_MODEL, OpenAICompatClient
from app.retriever import DEFAULT_EMBED_MODEL
from app.router import route_query
from app.router_agent import build_router_llm, route_or_chat

ALLOWED_ORIGINS = [
    o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "*").split(",") if o.strip()
]
RATE_LIMIT_PER_MIN = int(os.environ.get("RATE_LIMIT_PER_MIN", "30"))
CACHE_ENABLED = os.environ.get("CACHE_ENABLED", "true").strip().lower() not in ("0", "false", "no")
CACHE_TTL_SECONDS = int(os.environ.get("CACHE_TTL_SECONDS", "86400"))
SEMANTIC_CACHE_ENABLED = os.environ.get("SEMANTIC_CACHE_ENABLED", "true").strip().lower() not in ("0", "false", "no")
SEMANTIC_THRESHOLD = float(os.environ.get("SEMANTIC_THRESHOLD", "0.94"))
VALKEY_URL = os.environ.get("VALKEY_URL") or os.environ.get("REDIS_URL") or "redis://127.0.0.1:6379/0"
PROMPT_VERSION = os.environ.get("PROMPT_VERSION", "auto_json_v3")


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
    "router_llm": None,
    "assistant": None,
    "cache": ValkeyCache(
        url=VALKEY_URL,
        enabled=CACHE_ENABLED,
        ttl_seconds=CACHE_TTL_SECONDS,
        semantic_enabled=SEMANTIC_CACHE_ENABLED,
        semantic_threshold=SEMANTIC_THRESHOLD,
    ),
    "limiter": SimpleRateLimiter(RATE_LIMIT_PER_MIN),
}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    state["router_llm"] = build_router_llm()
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
    cache_layer: str = "miss"  # l1_exact | l2_semantic | miss
    cache_similarity: float | None = None
    latency_ms: float
    model: str
    router_model: str = ""


@app.get("/health")
def health() -> dict[str, Any]:
    assistant: K8sAssistant | None = state.get("assistant")
    router_llm: OpenAICompatClient | None = state.get("router_llm")
    cache: ValkeyCache = state["cache"]
    cache_stats = cache.stats()
    valkey_ok = bool(cache_stats.get("connected"))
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
                "valkey_ok": valkey_ok,
                "error": str(exc),
                "model": DEFAULT_MODEL,
                "router_model": router_llm.model if router_llm else DEFAULT_MODEL,
                "cache": cache_stats,
            }
    return {
        "status": "ok" if (qdrant_ok and valkey_ok) else "degraded",
        "qdrant_ok": qdrant_ok,
        "valkey_ok": valkey_ok,
        "collections": collections,
        "versions": list(assistant.retriever.branches.keys()) if assistant else [],
        "model": DEFAULT_MODEL,
        "router_model": router_llm.model if router_llm else DEFAULT_MODEL,
        "fusion": DEFAULT_FUSION,
        "mode": DEFAULT_MODE,
        "cache": cache_stats,
    }


@app.post("/ask", response_model=AskResponse)
def ask_endpoint(req: AskRequest, request: Request) -> AskResponse:
    assistant: K8sAssistant | None = state.get("assistant")
    router_llm: OpenAICompatClient | None = state.get("router_llm")
    if assistant is None or router_llm is None:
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
    cache: ValkeyCache = state["cache"]
    norm_q = normalize_query(question)

    # Compute L1 exact keys (version + commit_sha safe)
    route = route_query(question, assistant.retriever.branches)
    shas = [assistant.retriever.branches[v].commit_sha for v in route.versions if v in assistant.retriever.branches]
    rag_exact_key = make_cache_key(
        query=question,
        versions=route.versions,
        commit_shas=shas,
        fusion=assistant.fusion,
        model=assistant.llm.model,
        prompt_version=PROMPT_VERSION,
    )
    chat_exact_key = make_cache_key(
        query=question,
        versions=["chat"],
        commit_shas=["chat"],
        fusion="none",
        model=router_llm.model,
        prompt_version=PROMPT_VERSION,
    )

    try:
        hit = cache.get_exact_any([chat_exact_key, rag_exact_key])
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Valkey cache unavailable: {exc}") from exc

    if hit is not None:
        hit["cached"] = True
        hit["cache_layer"] = "l1_exact"
        hit["cache_similarity"] = 1.0
        hit["latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
        return AskResponse(**hit)

    # Compute local ONNX query embedding once (reused for L2 guarded semantic lookup!)
    qvec: list[float] | None = None
    rag_scope_key: str | None = None
    chat_scope_key: str | None = None
    if cache.semantic_enabled:
        qvec = assistant.retriever.embed_query(question)
        rag_scope_key = make_semantic_scope(
            query=question,
            versions=route.versions,
            commit_shas=shas,
            identifiers=route.identifiers,
            fusion=assistant.fusion,
            model=assistant.llm.model,
            embed_model=DEFAULT_EMBED_MODEL,
            prompt_version=PROMPT_VERSION,
        )
        chat_scope_key = make_semantic_scope(
            query=question,
            versions=["chat"],
            commit_shas=["chat"],
            identifiers=[],
            fusion="none",
            model=router_llm.model,
            embed_model=DEFAULT_EMBED_MODEL,
            prompt_version=PROMPT_VERSION,
        )
        try:
            sem_hit, sem_sim, _reason = cache.get_semantic_any([chat_scope_key, rag_scope_key], qvec)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Valkey cache unavailable: {exc}") from exc

        if sem_hit is not None:
            sem_hit["cached"] = True
            sem_hit["cache_layer"] = "l2_semantic"
            sem_hit["cache_similarity"] = sem_sim
            sem_hit["latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
            return AskResponse(**sem_hit)

    # Model 1: front-door Router / Small Chat AI (no regex gate!)
    try:
        needs_rag, chat_reply, used_router_model = route_or_chat(router_llm, question)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Router inference error: {exc}") from exc

    if not needs_rag:
        payload = {
            "answer": chat_reply,
            "quotes": [],
            "versions": [],
            "route_mode": "router_chat",
            "weak_match": False,
            "abstained": False,
            "cached": False,
            "cache_layer": "miss",
            "cache_similarity": None,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "model": used_router_model,
            "router_model": used_router_model,
        }
        try:
            cache.set(chat_exact_key, payload, scope_key=chat_scope_key, query_vec=qvec, normalized_query=norm_q)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Valkey cache write failed: {exc}") from exc
        return AskResponse(**payload)

    # Model 2: full grounded RAG AI (Qdrant + auto_json + verified exact quotes)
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
        "cache_layer": "miss",
        "cache_similarity": None,
        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        "model": res.model,
        "router_model": used_router_model,
    }
    try:
        cache.set(rag_exact_key, payload, scope_key=rag_scope_key, query_vec=qvec, normalized_query=norm_q)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Valkey cache write failed: {exc}") from exc
    return AskResponse(**payload)


def _sse_event(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/ask/stream")
def ask_stream_endpoint(req: AskRequest, request: Request) -> StreamingResponse:
    """SSE streaming endpoint with identical Valkey-first + 2-AI router architecture.

    Events:
      - `token`: `{"text": "..."}`
      - `done`:  full `AskResponse` JSON payload (including verified quotes & metadata)
      - `error`: `{"detail": "..."}`
    """
    assistant: K8sAssistant | None = state.get("assistant")
    router_llm: OpenAICompatClient | None = state.get("router_llm")
    if assistant is None or router_llm is None:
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

    cache: ValkeyCache = state["cache"]

    def event_gen() -> Iterator[str]:
        t0 = time.perf_counter()
        norm_q = normalize_query(question)

        # 1) Valkey L1 exact cache (single MGET round-trip, before Model 1 & Model 2)
        route = route_query(question, assistant.retriever.branches)
        shas = [
            assistant.retriever.branches[v].commit_sha
            for v in route.versions
            if v in assistant.retriever.branches
        ]
        rag_exact_key = make_cache_key(
            query=question,
            versions=route.versions,
            commit_shas=shas,
            fusion=assistant.fusion,
            model=assistant.llm.model,
            prompt_version=PROMPT_VERSION,
        )
        chat_exact_key = make_cache_key(
            query=question,
            versions=["chat"],
            commit_shas=["chat"],
            fusion="none",
            model=router_llm.model,
            prompt_version=PROMPT_VERSION,
        )
        try:
            hit = cache.get_exact_any([chat_exact_key, rag_exact_key])
        except Exception as exc:
            yield _sse_event("error", {"detail": f"Valkey cache unavailable: {exc}"})
            return

        if hit is not None:
            hit["cached"] = True
            hit["cache_layer"] = "l1_exact"
            hit["cache_similarity"] = 1.0
            hit["latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
            yield _sse_event("token", {"text": hit.get("answer", "")})
            yield _sse_event("done", hit)
            return

        # 2) Valkey L2 guarded semantic cache (single pipelined lookup, before Model 1 & Model 2)
        qvec: list[float] | None = None
        rag_scope_key: str | None = None
        chat_scope_key: str | None = None
        if cache.semantic_enabled:
            qvec = assistant.retriever.embed_query(question)
            rag_scope_key = make_semantic_scope(
                query=question,
                versions=route.versions,
                commit_shas=shas,
                identifiers=route.identifiers,
                fusion=assistant.fusion,
                model=assistant.llm.model,
                embed_model=DEFAULT_EMBED_MODEL,
                prompt_version=PROMPT_VERSION,
            )
            chat_scope_key = make_semantic_scope(
                query=question,
                versions=["chat"],
                commit_shas=["chat"],
                identifiers=[],
                fusion="none",
                model=router_llm.model,
                embed_model=DEFAULT_EMBED_MODEL,
                prompt_version=PROMPT_VERSION,
            )
            try:
                sem_hit, sem_sim, _reason = cache.get_semantic_any([chat_scope_key, rag_scope_key], qvec)
            except Exception as exc:
                yield _sse_event("error", {"detail": f"Valkey cache unavailable: {exc}"})
                return

            if sem_hit is not None:
                sem_hit["cached"] = True
                sem_hit["cache_layer"] = "l2_semantic"
                sem_hit["cache_similarity"] = sem_sim
                sem_hit["latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
                yield _sse_event("token", {"text": sem_hit.get("answer", "")})
                yield _sse_event("done", sem_hit)
                return

        # 3) Model 1: front-door Router / Small Chat AI
        try:
            needs_rag, chat_reply, used_router_model = route_or_chat(router_llm, question)
        except Exception as exc:
            yield _sse_event("error", {"detail": f"Router inference error: {exc}"})
            return

        if not needs_rag:
            payload = {
                "answer": chat_reply,
                "quotes": [],
                "versions": [],
                "route_mode": "router_chat",
                "weak_match": False,
                "abstained": False,
                "cached": False,
                "cache_layer": "miss",
                "cache_similarity": None,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "model": used_router_model,
                "router_model": used_router_model,
            }
            try:
                cache.set(chat_exact_key, payload, scope_key=chat_scope_key, query_vec=qvec, normalized_query=norm_q)
            except Exception as exc:
                yield _sse_event("error", {"detail": f"Valkey cache write failed: {exc}"})
                return
            yield _sse_event("token", {"text": chat_reply})
            yield _sse_event("done", payload)
            return

        # 4) Model 2: stream grounded RAG tokens live, then send verified quotes in `done`
        final_res = None
        try:
            for kind, value in assistant.ask_stream(question):
                if kind == "token":
                    yield _sse_event("token", {"text": value})
                elif kind == "done":
                    final_res = value
        except Exception as exc:
            yield _sse_event("error", {"detail": f"Upstream inference error: {exc}"})
            return

        if final_res is None:
            yield _sse_event("error", {"detail": "Streaming ended without final result."})
            return

        payload = {
            "answer": final_res.answer,
            "quotes": final_res.quotes,
            "versions": final_res.target_versions,
            "route_mode": final_res.route_mode,
            "weak_match": final_res.weak_match,
            "abstained": final_res.abstained,
            "cached": False,
            "cache_layer": "miss",
            "cache_similarity": None,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "model": final_res.model,
            "router_model": used_router_model,
        }
        try:
            cache.set(rag_exact_key, payload, scope_key=rag_scope_key, query_vec=qvec, normalized_query=norm_q)
        except Exception as exc:
            yield _sse_event("error", {"detail": f"Valkey cache write failed: {exc}"})
            return
        yield _sse_event("done", payload)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

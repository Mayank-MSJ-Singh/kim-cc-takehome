"""Valkey-only cache (NO in-memory fallback): L1 exact-key + L2 guarded semantic cache.

Design grounded in extra/deep-research/Semantic Caching Technical Overview.pdf:
  1. L1 Exact-Match Hash Cache (`k8s:l1:<sha256>`):
     0% mismatch risk, sub-ms lookup. Keyed on normalized query + versions +
     commit_shas + fusion + model + prompt_version.
  2. L2 Guarded Semantic Cache (`k8s:sem:<scope_hash>`):
     ONLY checked on an L1 miss and ONLY inside a hard-filtered Valkey hash scope
     requiring EXACT matches on:
       - target versions (`v1.36` never hits `v1.38`)
       - commit_shas (auto-invalidates when docs update)
       - extracted technical identifiers (--flags, CamelCase gates, API versions)
       - all numeric tokens / dates (eliminates the 47.3% number-mismatch error class)
       - polarity & lifecycle words (not, never, enabled, disabled, removed, true/false, etc.)
       - fusion, model, embedding_model_id, prompt_version
     Then applies a strict cosine threshold (default 0.94) + runner-up gap check (0.02).
  3. Zero in-memory storage: ALL cache entries and stats live in Valkey.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from typing import Any

import numpy as np
import redis

WS_RE = re.compile(r"\s+")
TRAILING_PUNCT_RE = re.compile(r"[?!.\s]+$")
NUM_RE = re.compile(r"\b\d+(?:\.\d+)*\b")
POLARITY_RE = re.compile(
    r"\b(?:not|never|no|none|cannot|can't|won't|don't|without"
    r"|enable[sd]?|disable[sd]?|removed?|deprecated?|added?|introduced?|graduated?"
    r"|true|false|alpha|beta|stable|ga)\b",
    re.I,
)


def normalize_query(q: str) -> str:
    return TRAILING_PUNCT_RE.sub("", WS_RE.sub(" ", q.strip().lower()))


def extract_guard_tokens(query: str, identifiers: list[str] | None = None) -> tuple[list[str], list[str], list[str]]:
    """Return sorted exact (identifiers, numbers, polarity_words) used as hard pre-filters."""
    idents = sorted({i.lower() for i in (identifiers or []) if i})
    nums = sorted(set(NUM_RE.findall(query)))
    pol = sorted({m.lower() for m in POLARITY_RE.findall(query)})
    return idents, nums, pol


def make_cache_key(
    query: str,
    versions: list[str],
    commit_shas: list[str],
    fusion: str,
    model: str,
    prompt_version: str = "auto_json_v3",
) -> str:
    raw = "|".join(
        [
            normalize_query(query),
            ",".join(sorted(versions)),
            ",".join(sorted(commit_shas)),
            fusion,
            model,
            prompt_version,
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def make_semantic_scope(
    query: str,
    versions: list[str],
    commit_shas: list[str],
    identifiers: list[str],
    fusion: str,
    model: str,
    embed_model: str,
    prompt_version: str = "auto_json_v3",
) -> str:
    """Hard scope hash guaranteeing L2 semantic candidates match ALL safety invariants."""
    idents, nums, pol = extract_guard_tokens(query, identifiers)
    raw = "|".join(
        [
            ",".join(sorted(versions)),
            ",".join(sorted(commit_shas)),
            ",".join(idents),
            ",".join(nums),
            ",".join(pol),
            fusion,
            model,
            embed_model,
            prompt_version,
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _vec_to_b64(vec: list[float]) -> str:
    arr = np.asarray(vec, dtype=np.float32)
    norm = np.linalg.norm(arr)
    if norm > 0:
        arr = arr / norm
    return base64.b64encode(arr.tobytes()).decode("ascii")


def _b64_to_vec(data: str) -> np.ndarray:
    return np.frombuffer(base64.b64decode(data.encode("ascii")), dtype=np.float32)


class ValkeyCache:
    """Valkey-backed L1 exact-key + L2 guarded semantic cache (zero in-memory fallback)."""

    def __init__(
        self,
        url: str | None = None,
        enabled: bool = True,
        ttl_seconds: int = 86400,
        semantic_enabled: bool = True,
        semantic_threshold: float = 0.94,
        gap_threshold: float = 0.02,
        max_scope_entries: int = 200,
    ) -> None:
        self.url = url or os.environ.get("VALKEY_URL") or os.environ.get("REDIS_URL") or "redis://127.0.0.1:6379/0"
        self.enabled = enabled
        self.ttl_seconds = max(60, ttl_seconds)
        self.semantic_enabled = semantic_enabled
        self.semantic_threshold = semantic_threshold
        self.gap_threshold = gap_threshold
        self.max_scope_entries = max_scope_entries
        self.client = redis.Redis.from_url(
            self.url,
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=3,
        )

    def ping(self) -> bool:
        try:
            return bool(self.client.ping())
        except Exception:
            return False

    def _incr(self, stat: str) -> None:
        try:
            self.client.hincrby("k8s:cache:stats", stat, 1)
        except Exception:
            pass

    def get_exact(self, exact_key: str) -> dict[str, Any] | None:
        return self.get_exact_any([exact_key])

    def get_exact_any(self, exact_keys: list[str]) -> dict[str, Any] | None:
        """Fetch the first hitting L1 exact key in a single Valkey MGET round-trip."""
        if not self.enabled or not exact_keys:
            return None
        redis_keys = [f"k8s:l1:{k}" for k in exact_keys]
        values = self.client.mget(redis_keys)
        for raw in values:
            if raw is not None:
                self._incr("l1_hits")
                return json.loads(raw)
        self._incr("l1_misses")
        return None

    def get_semantic(self, scope_key: str, query_vec: list[float]) -> tuple[dict[str, Any] | None, float | None, str]:
        """Search a single hard-scoped Valkey hash for a safe semantic hit."""
        return self.get_semantic_any([scope_key], query_vec)

    def _score_scope_entries(
        self,
        entries: dict[str, str],
        q: np.ndarray,
    ) -> tuple[dict[str, Any] | None, float | None, str]:
        scored: list[tuple[float, dict[str, Any]]] = []
        for _eid, raw in entries.items():
            try:
                rec = json.loads(raw)
                v = _b64_to_vec(rec["vec"])
                if v.shape != q.shape:
                    continue
                sim = float(np.dot(q, v))
                scored.append((sim, rec["payload"]))
            except Exception:
                continue

        if not scored:
            return None, None, "no_valid_candidates"

        scored.sort(key=lambda pair: pair[0], reverse=True)
        best_sim, best_payload = scored[0]
        if best_sim < self.semantic_threshold:
            return None, round(best_sim, 4), "below_threshold"

        # Runner-up gap check: reject ambiguous near-ties with conflicting answers
        if len(scored) >= 2:
            second_sim, second_payload = scored[1]
            if (
                second_sim >= self.semantic_threshold - 0.05
                and (best_sim - second_sim) < self.gap_threshold
                and second_payload.get("answer") != best_payload.get("answer")
            ):
                return None, round(best_sim, 4), "ambiguous_gap"

        return dict(best_payload), round(best_sim, 4), "l2_semantic_hit"

    def get_semantic_any(
        self,
        scope_keys: list[str],
        query_vec: list[float],
    ) -> tuple[dict[str, Any] | None, float | None, str]:
        """Search one or more hard-scoped Valkey hashes in a single pipelined round-trip.

        Increments `l2_hits` / `l2_misses` / `l2_gap_rejected` exactly once per lookup.
        Returns: (payload_or_None, best_similarity_or_None, reason)
        """
        if not (self.enabled and self.semantic_enabled) or not scope_keys:
            return None, None, "semantic_disabled"

        q = np.asarray(query_vec, dtype=np.float32)
        q_norm = np.linalg.norm(q)
        if q_norm == 0:
            self._incr("l2_misses")
            return None, None, "zero_norm"
        q = q / q_norm

        pipe = self.client.pipeline(transaction=False)
        for sk in scope_keys:
            pipe.hgetall(f"k8s:sem:{sk}")
        all_entries = pipe.execute()

        best_miss_sim: float | None = None
        last_reason = "scope_empty"
        gap_rejected = False
        for entries in all_entries:
            if not entries:
                continue
            payload, sim, reason = self._score_scope_entries(entries, q)
            if payload is not None:
                self._incr("l2_hits")
                return payload, sim, reason
            if reason == "ambiguous_gap":
                gap_rejected = True
            last_reason = reason
            if sim is not None and (best_miss_sim is None or sim > best_miss_sim):
                best_miss_sim = sim

        if gap_rejected:
            self._incr("l2_gap_rejected")
            return None, best_miss_sim, "ambiguous_gap"

        self._incr("l2_misses")
        return None, best_miss_sim, last_reason

    def set(
        self,
        exact_key: str,
        payload: dict[str, Any],
        scope_key: str | None = None,
        query_vec: list[float] | None = None,
        normalized_query: str = "",
    ) -> None:
        if not self.enabled:
            return
        clean = dict(payload)
        pipe = self.client.pipeline()
        pipe.set(f"k8s:l1:{exact_key}", json.dumps(clean, ensure_ascii=False), ex=self.ttl_seconds)
        if self.semantic_enabled and scope_key and query_vec is not None:
            hash_key = f"k8s:sem:{scope_key}"
            entry = {
                "q": normalized_query,
                "vec": _vec_to_b64(query_vec),
                "payload": clean,
            }
            pipe.hset(hash_key, exact_key, json.dumps(entry, ensure_ascii=False))
            pipe.expire(hash_key, self.ttl_seconds)
        pipe.execute()

        # Keep per-scope hash bounded
        if self.semantic_enabled and scope_key:
            hash_key = f"k8s:sem:{scope_key}"
            if self.client.hlen(hash_key) > self.max_scope_entries:
                extra_keys = list(self.client.hkeys(hash_key))[: -self.max_scope_entries]
                if extra_keys:
                    self.client.hdel(hash_key, *extra_keys)

    def stats(self) -> dict[str, Any]:
        ok = self.ping()
        raw_stats = {}
        db_size = 0
        if ok:
            try:
                raw_stats = self.client.hgetall("k8s:cache:stats") or {}
                db_size = int(self.client.dbsize())
            except Exception:
                pass
        return {
            "backend": "valkey",
            "connected": ok,
            "enabled": self.enabled,
            "semantic_enabled": self.semantic_enabled,
            "semantic_threshold": self.semantic_threshold,
            "ttl_seconds": self.ttl_seconds,
            "keys": db_size,
            "l1_hits": int(raw_stats.get("l1_hits", 0)),
            "l1_misses": int(raw_stats.get("l1_misses", 0)),
            "l2_hits": int(raw_stats.get("l2_hits", 0)),
            "l2_misses": int(raw_stats.get("l2_misses", 0)),
            "l2_gap_rejected": int(raw_stats.get("l2_gap_rejected", 0)),
        }

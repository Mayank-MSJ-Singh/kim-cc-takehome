"""Exact-key thread-safe LRU response cache for production Kubernetes QA.

Why exact-key (NOT semantic/fuzzy caching):
  "PodCertificateRequest in v1.36" and "PodCertificateRequest in v1.38" are >99%
  similar as embeddings — fuzzy caching serves the WRONG version!
  Keying on (normalized_query, target_versions, commit_shas, fusion, model, prompt_version)
  guarantees 0% wrong-version hits and automatic invalidation on doc updates.
"""

from __future__ import annotations

import hashlib
import re
import threading
from collections import OrderedDict
from typing import Any

WS_RE = re.compile(r"\s+")
TRAILING_PUNCT_RE = re.compile(r"[?!.\s]+$")


def normalize_query(q: str) -> str:
    return TRAILING_PUNCT_RE.sub("", WS_RE.sub(" ", q.strip().lower()))


def make_cache_key(
    query: str,
    versions: list[str],
    commit_shas: list[str],
    fusion: str,
    model: str,
    prompt_version: str = "auto_json_v2",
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


class ExactResponseCache:
    def __init__(self, max_size: int = 2048, enabled: bool = True) -> None:
        self.max_size = max(1, max_size)
        self.enabled = enabled
        self._store: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        with self._lock:
            val = self._store.get(key)
            if val is None:
                self.misses += 1
                return None
            self._store.move_to_end(key)
            self.hits += 1
            return dict(val)

    def set(self, key: str, value: dict[str, Any]) -> None:
        if not self.enabled:
            return
        with self._lock:
            self._store[key] = dict(value)
            self._store.move_to_end(key)
            while len(self._store) > self.max_size:
                self._store.popitem(last=False)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "enabled": self.enabled,
                "size": len(self._store),
                "max_size": self.max_size,
                "hits": self.hits,
                "misses": self.misses,
            }

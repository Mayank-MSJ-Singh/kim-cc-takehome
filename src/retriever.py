"""Hybrid Qdrant v1.21.0 retriever for multi-version Kubernetes docs.

Key design choices (grounded in extra/plan.md):
- Uses 4 isolated single-shard collections (k8s_v1_38 .. k8s_v1_35).
- Dense vector (`dense`, 768d BGE, turbo8) + native BM25 (`bm25_text`, code tokenizer, body-only).
- Configurable fusion mode (`rrf_k2` | `rrf_k10` | `rrf_k61` | `dbsf` | `dense_only` | `bm25_only`).
- Conditional `extracted_identifiers` lookup (NOT a permanent 3rd prefetch leg!).
- `with_prefetch_scores=True` drives weak-retrieval detection & fallback on unversioned queries.
- Auto-fetches `linked_gates` (`feature-gates/<Gate>.md`) via deterministic UUIDv5 `retrieve(ids=...)`
  so strict_mode_config never throws HTTP 400 and raw YAML frontmatter is always in context.
- Configurable `EMBED_DEVICE=cpu|cuda|auto` (defaults to `cpu` at query time so vLLM owns the GPU).
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastembed import TextEmbedding
from qdrant_client import QdrantClient, models

from src.router import BranchInfo, RouteDecision, load_branches, route_query

QDRANT_URL = os.environ.get("QDRANT_URL", "http://localhost:6333")
DEFAULT_EMBED_MODEL = os.environ.get("EMBED_MODEL", "BAAI/bge-base-en-v1.5")
POINT_NAMESPACE = uuid.UUID("7f3d4f8a-6e2b-4d4a-9b3e-8d1e2f4a5b6c")
FEATURE_GATE_PREFIX = "content/en/docs/reference/command-line-tools-reference/feature-gates/"

PAYLOAD_FIELDS = [
    "version",
    "branch",
    "commit_sha",
    "file",
    "start_line",
    "end_line",
    "heading_path",
    "doc_kind",
    "is_generated",
    "raw_text",
    "extracted_identifiers",
    "linked_gates",
    "prev_chunk_id",
    "next_chunk_id",
]


@dataclass
class RetrievedChunk:
    point_id: str
    version: str
    branch: str
    commit_sha: str
    file: str
    start_line: int
    end_line: int
    heading_path: list[str]
    doc_kind: str
    is_generated: bool
    raw_text: str
    score: float
    dense_score: float | None = None
    bm25_score: float | None = None
    source: str = "hybrid"  # hybrid | exact_ident | linked_gate | fallback
    extracted_identifiers: list[str] = field(default_factory=list)
    linked_gates: list[str] = field(default_factory=list)
    prev_chunk_id: str | None = None
    next_chunk_id: str | None = None


@dataclass
class RetrievalResult:
    route: RouteDecision
    fusion: str
    chunks: list[RetrievedChunk]
    weak_match: bool = False
    fallback_used: bool = False
    exact_ident_triggered: bool = False
    linked_gates_fetched: list[str] = field(default_factory=list)


def resolve_embed_providers(device: str | None = None) -> list[str]:
    """Resolve ONNX Runtime providers from EMBED_DEVICE=cpu|cuda|auto (default cpu for query time)."""
    dev = (device or os.environ.get("EMBED_DEVICE", "cpu")).strip().lower()
    if dev == "cpu":
        return ["CPUExecutionProvider"]

    import onnxruntime as ort

    if hasattr(ort, "preload_dlls"):
        ort.preload_dlls()
    avail = ort.get_available_providers()
    if dev == "cuda":
        if "CUDAExecutionProvider" not in avail:
            raise RuntimeError(f"EMBED_DEVICE=cuda requested, but available providers are {avail}")
        return ["CUDAExecutionProvider", "CPUExecutionProvider"]
    if dev == "auto":
        return (
            ["CUDAExecutionProvider", "CPUExecutionProvider"]
            if "CUDAExecutionProvider" in avail
            else ["CPUExecutionProvider"]
        )
    raise ValueError(f"Invalid EMBED_DEVICE={dev!r}; expected cpu, cuda, or auto")


def make_feature_gate_point_id(branch: str, gate_name: str) -> str:
    rel_path = f"{FEATURE_GATE_PREFIX}{gate_name}.md"
    return str(uuid.uuid5(POINT_NAMESPACE, f"{branch}|{rel_path}|0"))


def _point_to_chunk(pt: Any, source: str = "hybrid") -> RetrievedChunk:
    p = pt.payload or {}
    dense_s: float | None = None
    bm25_s: float | None = None
    pf = getattr(pt, "prefetch", None)
    if isinstance(pf, list):
        if len(pf) >= 1 and pf[0] is not None:
            dense_s = getattr(pf[0], "score", None)
        if len(pf) >= 2 and pf[1] is not None:
            bm25_s = getattr(pf[1], "score", None)
    return RetrievedChunk(
        point_id=str(pt.id),
        version=p.get("version", ""),
        branch=p.get("branch", ""),
        commit_sha=p.get("commit_sha", ""),
        file=p.get("file", ""),
        start_line=int(p.get("start_line", 1)),
        end_line=int(p.get("end_line", 1)),
        heading_path=list(p.get("heading_path") or []),
        doc_kind=p.get("doc_kind", ""),
        is_generated=bool(p.get("is_generated", False)),
        raw_text=p.get("raw_text", ""),
        score=float(getattr(pt, "score", 0.0) or 0.0),
        dense_score=dense_s,
        bm25_score=bm25_s,
        source=source,
        extracted_identifiers=list(p.get("extracted_identifiers") or []),
        linked_gates=list(p.get("linked_gates") or []),
        prev_chunk_id=p.get("prev_chunk_id"),
        next_chunk_id=p.get("next_chunk_id"),
    )


class K8sRetriever:
    def __init__(
        self,
        qdrant_url: str = QDRANT_URL,
        embed_model: str = DEFAULT_EMBED_MODEL,
        embed_device: str | None = None,
        prefer_grpc: bool = True,
    ) -> None:
        self.client = QdrantClient(url=qdrant_url, prefer_grpc=prefer_grpc, timeout=30)
        self.branches: dict[str, BranchInfo] = load_branches()
        providers = resolve_embed_providers(embed_device)
        self.embed_providers = providers
        self.embedder = TextEmbedding(model_name=embed_model, providers=providers)

    def embed_query(self, query: str) -> list[float]:
        return list(self.embedder.embed([query]))[0].tolist()

    def _build_fusion_query(
        self,
        fusion: str,
        dbsf_weights: list[float] | None = None,
        rrf_weights: list[float] | None = None,
    ) -> Any:
        if fusion == "rrf_k2":
            return models.RrfQuery(rrf=models.Rrf(k=2, weights=rrf_weights))
        if fusion == "rrf_k10":
            return models.RrfQuery(rrf=models.Rrf(k=10, weights=rrf_weights))
        if fusion == "rrf_k61":
            return models.RrfQuery(rrf=models.Rrf(k=61, weights=rrf_weights))
        if fusion == "dbsf":
            return models.DbsfQuery(dbsf=models.Dbsf(weights=dbsf_weights))
        raise ValueError(f"Unsupported fusion mode: {fusion}")

    def _search_collection(
        self,
        col: str,
        query: str,
        qvec: list[float],
        limit: int,
        prefetch_limit: int,
        fusion: str,
        exclude_generated: bool = False,
        dbsf_weights: list[float] | None = None,
        rrf_weights: list[float] | None = None,
    ) -> list[RetrievedChunk]:
        qfilter = (
            models.Filter(
                must=[models.FieldCondition(key="is_generated", match=models.MatchValue(value=False))]
            )
            if exclude_generated
            else None
        )

        if fusion == "dense_only":
            res = self.client.query_points(
                collection_name=col,
                query=qvec,
                using="dense",
                query_filter=qfilter,
                limit=limit,
                with_payload=PAYLOAD_FIELDS,
            )
            chunks = [_point_to_chunk(pt, source="dense_only") for pt in res.points]
            for c in chunks:
                c.dense_score = c.score
            return chunks

        if fusion == "bm25_only":
            res = self.client.query_points(
                collection_name=col,
                query=models.TextQuery(text=query),
                using="bm25_text",
                query_filter=qfilter,
                limit=limit,
                with_payload=PAYLOAD_FIELDS,
            )
            chunks = [_point_to_chunk(pt, source="bm25_only") for pt in res.points]
            for c in chunks:
                c.bm25_score = c.score
            return chunks

        res = self.client.query_points(
            collection_name=col,
            prefetch=[
                models.Prefetch(query=qvec, using="dense", limit=max(prefetch_limit, limit)),
                models.Prefetch(
                    query=models.TextQuery(text=query),
                    using="bm25_text",
                    limit=max(prefetch_limit, limit),
                ),
            ],
            query=self._build_fusion_query(fusion, dbsf_weights=dbsf_weights, rrf_weights=rrf_weights),
            query_filter=qfilter,
            limit=limit,
            with_payload=PAYLOAD_FIELDS,
            with_prefetch_scores=True,
        )
        return [_point_to_chunk(pt, source="hybrid") for pt in res.points]

    def _exact_identifier_lookup(
        self, col: str, identifiers: list[str], limit: int = 5
    ) -> list[RetrievedChunk]:
        """Conditional exact lookup on already-indexed `extracted_identifiers` keyword array."""
        if not identifiers:
            return []
        res = self.client.scroll(
            collection_name=col,
            scroll_filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="extracted_identifiers",
                        match=models.MatchAny(any=identifiers),
                    )
                ]
            ),
            limit=limit * 4,
            with_payload=PAYLOAD_FIELDS,
            with_vectors=False,
        )
        pts = res[0]
        # Prefer feature_gate and exact-match count density (most matching identifiers first)
        id_set = set(identifiers)
        def rank_key(pt: Any) -> tuple[int, int, int]:
            p = pt.payload or {}
            hits = len(id_set.intersection(p.get("extracted_identifiers") or []))
            is_fg = 1 if p.get("doc_kind") == "feature_gate" else 0
            is_non_gen = 0 if p.get("is_generated") else 1
            return (hits, is_fg, is_non_gen)

        pts.sort(key=rank_key, reverse=True)
        return [_point_to_chunk(pt, source="exact_ident") for pt in pts[:limit]]

    def _fetch_linked_gates(
        self, branch_info: BranchInfo, chunks: list[RetrievedChunk], existing_ids: set[str]
    ) -> tuple[list[RetrievedChunk], list[str]]:
        """Auto-fetch atomic feature-gates/<Gate>.md chunks referenced by {{< feature-state >}}."""
        gates: list[str] = []
        seen: set[str] = set()
        for c in chunks:
            for g in c.linked_gates:
                if g not in seen:
                    seen.add(g)
                    gates.append(g)
        if not gates:
            return [], []

        ids_to_fetch = []
        id_to_gate: dict[str, str] = {}
        for g in gates:
            pid = make_feature_gate_point_id(branch_info.branch, g)
            if pid not in existing_ids:
                ids_to_fetch.append(pid)
                id_to_gate[pid] = g

        if not ids_to_fetch:
            return [], []

        pts = self.client.retrieve(
            collection_name=branch_info.collection,
            ids=ids_to_fetch,
            with_payload=PAYLOAD_FIELDS,
            with_vectors=False,
        )
        fetched_chunks: list[RetrievedChunk] = []
        fetched_names: list[str] = []
        for pt in pts:
            ch = _point_to_chunk(pt, source="linked_gate")
            fetched_chunks.append(ch)
            existing_ids.add(ch.point_id)
            fetched_names.append(id_to_gate.get(ch.point_id, ch.file))
        return fetched_chunks, fetched_names

    def _is_weak_match(
        self, chunks: list[RetrievedChunk], identifiers: list[str], fusion: str
    ) -> bool:
        if not chunks:
            return True
        if fusion in ("dense_only", "bm25_only"):
            return False
        top = chunks[0]
        # High dense score / missing BM25 on exact-identifier query -> strong weak-match signal
        if identifiers:
            id_set = set(identifiers)
            any_ident_in_top = any(id_set.intersection(c.extracted_identifiers) for c in chunks[:5])
            top_has_bm25 = any(c.bm25_score is not None for c in chunks[:3])
            if not any_ident_in_top or not top_has_bm25:
                return True
        if top.dense_score is not None and top.dense_score < 0.55 and top.bm25_score is None:
            return True
        return False

    def search(
        self,
        query: str,
        top_k: int = 8,
        per_branch_k: int = 4,
        prefetch_limit: int = 100,
        fusion: str = "rrf_k61",
        exclude_generated: bool = False,
        fetch_linked_gates: bool = True,
        enable_fallback: bool = True,
        dbsf_weights: list[float] | None = None,
        rrf_weights: list[float] | None = None,
    ) -> RetrievalResult:
        route = route_query(query, self.branches)
        qvec = self.embed_query(query)

        all_chunks: list[RetrievedChunk] = []
        existing_ids: set[str] = set()
        exact_triggered = False
        linked_fetched: list[str] = []
        weak_match = False
        fallback_used = False

        k_each = per_branch_k if route.is_diff else top_k

        for ver in route.versions:
            bi = self.branches[ver]
            hits = self._search_collection(
                col=bi.collection,
                query=query,
                qvec=qvec,
                limit=k_each,
                prefetch_limit=prefetch_limit,
                fusion=fusion,
                exclude_generated=exclude_generated,
                dbsf_weights=dbsf_weights,
                rrf_weights=rrf_weights,
            )

            # Conditional exact-identifier lookup (only when query actually contains identifiers)
            if route.identifiers:
                id_set = set(route.identifiers)
                already_hit = any(id_set.intersection(c.extracted_identifiers) for c in hits[:3])
                missing_bm25 = all(c.bm25_score is None for c in hits[:3])
                if not already_hit or missing_bm25:
                    exact_hits = self._exact_identifier_lookup(bi.collection, route.identifiers, limit=3)
                    if exact_hits:
                        exact_triggered = True
                        seen_here = {c.point_id for c in hits}
                        # Prepend exact hits that aren't already near the top
                        prepend = [e for e in exact_hits if e.point_id not in seen_here]
                        hits = (prepend + hits)[:k_each]

            for h in hits:
                if h.point_id not in existing_ids:
                    all_chunks.append(h)
                    existing_ids.add(h.point_id)

            if fetch_linked_gates:
                gate_chunks, gate_names = self._fetch_linked_gates(bi, hits, existing_ids)
                all_chunks.extend(gate_chunks)
                linked_fetched.extend(f"{ver}:{n}" for n in gate_names)

        # Weak-retrieval check + fallback ONLY for unversioned default_latest queries
        if route.mode == "default_latest":
            weak_match = self._is_weak_match(all_chunks, route.identifiers, fusion)
            if weak_match and enable_fallback and route.fallback_versions:
                fb_hits: list[RetrievedChunk] = []
                for ver in route.fallback_versions:
                    bi = self.branches[ver]
                    hits = self._search_collection(
                        col=bi.collection,
                        query=query,
                        qvec=qvec,
                        limit=3,
                        prefetch_limit=prefetch_limit,
                        fusion=fusion,
                        exclude_generated=exclude_generated,
                        dbsf_weights=dbsf_weights,
                        rrf_weights=rrf_weights,
                    )
                    if route.identifiers:
                        exact_hits = self._exact_identifier_lookup(bi.collection, route.identifiers, limit=2)
                        if exact_hits:
                            exact_triggered = True
                            seen_here = {c.point_id for c in hits}
                            hits = [e for e in exact_hits if e.point_id not in seen_here] + hits
                    # Keep fallback chunks that actually contain query identifiers or strong BM25
                    for h in hits:
                        h.source = "fallback"
                        if route.identifiers:
                            if set(route.identifiers).intersection(h.extracted_identifiers):
                                fb_hits.append(h)
                        elif h.bm25_score is not None:
                            fb_hits.append(h)
                if fb_hits:
                    fallback_used = True
                    for h in fb_hits[:4]:
                        if h.point_id not in existing_ids:
                            all_chunks.append(h)
                            existing_ids.add(h.point_id)

        return RetrievalResult(
            route=route,
            fusion=fusion,
            chunks=all_chunks,
            weak_match=weak_match,
            fallback_used=fallback_used,
            exact_ident_triggered=exact_triggered,
            linked_gates_fetched=linked_fetched,
        )

    def stitch_adjacent(self, chunk: RetrievedChunk, direction: str = "next") -> RetrievedChunk | None:
        """Fetch prev/next chunk for cross-boundary quote stitching."""
        target_id = chunk.next_chunk_id if direction == "next" else chunk.prev_chunk_id
        if not target_id or chunk.version not in self.branches:
            return None
        col = self.branches[chunk.version].collection
        pts = self.client.retrieve(
            collection_name=col,
            ids=[target_id],
            with_payload=PAYLOAD_FIELDS,
            with_vectors=False,
        )
        return _point_to_chunk(pts[0], source="adjacent") if pts else None

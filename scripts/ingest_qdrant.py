#!/usr/bin/env python3
"""Ingest multi-version kubernetes/website docs into Qdrant v1.21.0 with a Parquet embedding cache.

Architecture:
- Source of truth: data/raw/k8s-website/<branch> (sparse git clone keeping .git/ + hugo.toml)
- Embedding cache: data/cache/embeddings.parquet (full-precision float32 keyed by sha256(model_id|indexed_text))
- Serving store:   4 isolated single-shard Qdrant v1.21.0 collections (k8s_v1_38 .. k8s_v1_35)

Modes:
  Full load (default): python scripts/ingest_qdrant.py
  Recreate collections: python scripts/ingest_qdrant.py --recreate
  Incremental git diff: python scripts/ingest_qdrant.py --sync
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import yaml
from fastembed import TextEmbedding
from qdrant_client import QdrantClient, models

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "data" / "manifest.json"
RAW_BASE = ROOT / "data" / "raw" / "k8s-website"
CACHE_PATH = ROOT / "data" / "cache" / "embeddings.parquet"
QDRANT_URL = os.environ.get("QDRANT_URL", "http://localhost:6333")

DEFAULT_MODEL = "BAAI/bge-base-en-v1.5"
DEFAULT_DIM = 768
POINT_NAMESPACE = uuid.UUID("7f3d4f8a-6e2b-4d4a-9b3e-8d1e2f4a5b6c")

IGNORE_NAMES = {"OWNERS", "OWNERS_ALIASES", ".DS_Store"}
IGNORE_PREFIXES = (
    "content/en/docs/doc-contributor-tools/",
    "content/en/docs/contribute/",
)
GENERATED_MARKERS = (
    "content/en/docs/reference/kubernetes-api/",
    "content/en/docs/reference/config-api/",
    "content/en/docs/reference/kubectl/generated/",
    "content/en/docs/reference/setup-tools/kubeadm/generated/",
    "content/en/docs/reference/command-line-tools-reference/kube-apiserver.md",
    "content/en/docs/reference/command-line-tools-reference/kube-controller-manager.md",
    "content/en/docs/reference/command-line-tools-reference/kube-proxy.md",
    "content/en/docs/reference/command-line-tools-reference/kube-scheduler.md",
    "content/en/docs/reference/command-line-tools-reference/kubelet.md",
    "content/en/docs/reference/command-line-tools-reference/cloud-controller-manager.md",
)

FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)
HEADING_RE = re.compile(r"^(#{2,3})\s+(.+?)\s*$")
HTML_BOUNDARY_RE = re.compile(r"^\s*<!--\s*(overview|body|steps|discussion|objectives|lessoncontent)\s*-->\s*$", re.I)
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
CODE_SAMPLE_RE = re.compile(r'\{\{[%<]\s*(?:code_sample|codenew)\s+file="([^"]+)"\s*[%<]?\}\}')
FEATURE_STATE_RE = re.compile(r'feature_gate_name\s*=\s*"([^"]+)"')
FLAG_RE = re.compile(r"(?<![\w-])--[a-zA-Z][a-zA-Z0-9_-]*")
API_GV_RE = re.compile(r"\b[a-z0-9.-]+\.k8s\.io/v[0-9]+(?:alpha[0-9]+|beta[0-9]+)?\b")
VERSION_TOKEN_RE = re.compile(r"\bv[0-9]+(?:alpha[0-9]+|beta[0-9]+)\b")
CAMEL_IDENT_RE = re.compile(r"\b[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+){1,}\b")


@dataclass
class ChunkRecord:
    point_id: str
    version: str
    branch: str
    commit_sha: str
    file: str  # repo-relative: content/en/docs/...
    start_line: int  # 1-indexed inclusive
    end_line: int  # 1-indexed inclusive
    heading_path: list[str]
    doc_kind: str
    is_generated: bool
    raw_text: str  # untouched UTF-8 slice from Git file
    indexed_text: str  # breadcrumb + expanded body for dense embedding (matches Parquet cache key)
    bm25_text: str  # body-only (no breadcrumb) for native BM25 to avoid xberg#1393 sibling dilution
    extracted_identifiers: list[str]
    linked_gates: list[str]  # unindexed: read-only refs from {{< feature-state feature_gate_name="..." >}}
    raw_sha256: str
    prev_chunk_id: str | None = None
    next_chunk_id: str | None = None


def parse_frontmatter(text: str) -> tuple[dict[str, Any], int]:
    """Return (frontmatter_dict, body_start_line_0indexed)."""
    m = FRONTMATTER_RE.match(text)
    if not m:
        return {}, 0
    try:
        data = yaml.safe_load(m.group(1))
        if not isinstance(data, dict):
            data = {}
    except yaml.YAMLError:
        data = {}
    end_line = text[: m.end()].count("\n")
    return data, end_line


def classify_doc(rel_path: str) -> tuple[str, bool]:
    if "/feature-gates/" in rel_path:
        return "feature_gate", False
    if "/reference/glossary/" in rel_path:
        return "glossary", False
    is_gen = any(rel_path.startswith(m) for m in GENERATED_MARKERS)
    if is_gen:
        if "kubernetes-api/" in rel_path or "config-api/" in rel_path:
            return "api_ref", True
        return "cli_ref", True
    if "/concepts/" in rel_path:
        return "concept", False
    if "/tasks/" in rel_path:
        return "task", False
    if "/tutorials/" in rel_path:
        return "tutorial", False
    if "/setup/" in rel_path:
        return "setup", False
    if "/reference/" in rel_path:
        return "reference", False
    return "doc", False


def should_ignore(rel_path: str) -> bool:
    name = Path(rel_path).name
    if name in IGNORE_NAMES or name.startswith("README-"):
        return True
    if any(rel_path.startswith(p) for p in IGNORE_PREFIXES):
        return True
    return False


def extract_identifiers(text: str) -> list[str]:
    found: set[str] = set()
    for pat in (FLAG_RE, API_GV_RE, VERSION_TOKEN_RE, CAMEL_IDENT_RE):
        for m in pat.findall(text):
            if 2 <= len(m) <= 120:
                found.add(m)
    return sorted(found)[:128]


def expand_code_samples(text: str, branch_dir: Path) -> str:
    """Resolve {{% code_sample file="..." %}} ONLY for indexed_text."""
    ex_root = branch_dir / "content" / "en" / "examples"

    def repl(match: re.Match[str]) -> str:
        ref = match.group(1).lstrip("/")
        candidate = (ex_root / ref).resolve()
        try:
            candidate.relative_to(ex_root.resolve())
        except ValueError:
            return match.group(0)
        if candidate.is_file() and candidate.stat().st_size <= 64_000:
            try:
                content = candidate.read_text(encoding="utf-8", errors="replace").strip()
                return f"\n[example: {ref}]\n{content[:4000]}\n"
            except OSError:
                return match.group(0)
        return match.group(0)

    return CODE_SAMPLE_RE.sub(repl, text)


def make_point_id(branch: str, rel_path: str, ordinal: int) -> str:
    return str(uuid.uuid5(POINT_NAMESPACE, f"{branch}|{rel_path}|{ordinal}"))


def build_feature_gate_summary(fm: dict[str, Any]) -> str:
    parts = []
    title = fm.get("title")
    if title:
        parts.append(f"Feature gate: {title}")
    stages = fm.get("stages")
    if isinstance(stages, list):
        for st in stages:
            if not isinstance(st, dict):
                continue
            seg = []
            for k in ("stage", "defaultValue", "fromVersion", "toVersion", "locksToDefault"):
                if k in st and st[k] is not None:
                    seg.append(f"{k}={st[k]}")
            if seg:
                parts.append(" | ".join(seg))
    return "\n".join(parts)


def split_markdown_sections(lines: list[str], body_start: int) -> list[tuple[int, int, list[str]]]:
    """Return list of (start_0idx, end_0idx_excl, heading_path) keeping fenced code blocks intact."""
    sections: list[tuple[int, int, list[str]]] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    h2 = ""
    h3 = ""
    cur_start = body_start

    def current_path() -> list[str]:
        return [p for p in (h2, h3) if p]

    cur_path = current_path()
    for i in range(body_start, len(lines)):
        line = lines[i]
        fm = FENCE_RE.match(line)
        if fm:
            marker = fm.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
            continue
        if in_fence:
            continue

        hm = HEADING_RE.match(line)
        if hm or HTML_BOUNDARY_RE.match(line):
            if i > cur_start:
                sections.append((cur_start, i, cur_path))
            if hm:
                level = len(hm.group(1))
                title = hm.group(2).strip()
                if level == 2:
                    h2 = title
                    h3 = ""
                else:
                    h3 = title
            cur_start = i
            cur_path = current_path()

    if len(lines) > cur_start:
        sections.append((cur_start, len(lines), cur_path))
    return sections


def split_oversized(
    lines: list[str], start: int, end: int, max_chars: int = 2400
) -> list[tuple[int, int]]:
    """Split a long section on blank lines without breaking code fences."""
    total_chars = sum(len(l) + 1 for l in lines[start:end])
    if total_chars <= max_chars or end - start <= 12:
        return [(start, end)]

    parts: list[tuple[int, int]] = []
    cur = start
    cur_chars = 0
    in_fence = False
    fence_char = ""
    fence_len = 0
    last_blank = -1

    for i in range(start, end):
        line = lines[i]
        fm = FENCE_RE.match(line)
        if fm:
            marker = fm.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
        if not in_fence and not line.strip():
            last_blank = i
        cur_chars += len(line) + 1
        if cur_chars >= max_chars and not in_fence:
            split_at = last_blank + 1 if last_blank > cur else i + 1
            if split_at > cur:
                parts.append((cur, split_at))
                cur = split_at
                cur_chars = sum(len(l) + 1 for l in lines[cur : i + 1])
                last_blank = -1
    if end > cur:
        parts.append((cur, end))
    return parts


def chunk_file(
    branch: str,
    version: str,
    commit_sha: str,
    branch_dir: Path,
    file_path: Path,
) -> list[ChunkRecord]:
    rel_path = file_path.relative_to(branch_dir).as_posix()
    if should_ignore(rel_path):
        return []
    raw_bytes = file_path.read_bytes()
    raw_sha = hashlib.sha256(raw_bytes).hexdigest()
    full_text = raw_bytes.decode("utf-8", errors="replace")
    if not full_text.strip():
        return []

    lines = full_text.splitlines(keepends=True)
    fm, body_start = parse_frontmatter(full_text)
    doc_kind, is_generated = classify_doc(rel_path)
    title = str(fm.get("title") or "").strip()

    chunks: list[ChunkRecord] = []

    # Atomic 1-file = 1-chunk for feature-gates and glossary micro-files
    if doc_kind in ("feature_gate", "glossary"):
        raw_slice = full_text
        if doc_kind == "feature_gate":
            prefix = build_feature_gate_summary(fm)
        else:
            short_desc = str(fm.get("short_description") or "").strip()
            aka = fm.get("aka") or []
            aka_str = f" | aka: {', '.join(map(str, aka))}" if isinstance(aka, list) and aka else ""
            prefix = f"Glossary: {title}{aka_str}\n{short_desc}".strip()
        indexed = f"{prefix}\n\n{expand_code_samples(full_text[sum(len(l) for l in lines[:body_start]):], branch_dir)}".strip()
        chunks.append(
            ChunkRecord(
                point_id=make_point_id(branch, rel_path, 0),
                version=version,
                branch=branch,
                commit_sha=commit_sha,
                file=rel_path,
                start_line=1,
                end_line=max(1, len(lines)),
                heading_path=[title] if title else [],
                doc_kind=doc_kind,
                is_generated=is_generated,
                raw_text=raw_slice,
                indexed_text=indexed[:6000],
                bm25_text=indexed[:6000],
                extracted_identifiers=extract_identifiers(indexed + "\n" + raw_slice),
                linked_gates=[],
                raw_sha256=raw_sha,
            )
        )
        return chunks

    sections = split_markdown_sections(lines, body_start)
    ordinal = 0
    for s0, e0, hpath in sections:
        for ps, pe in split_oversized(lines, s0, e0, max_chars=2400):
            raw_slice = "".join(lines[ps:pe])
            if len(raw_slice.strip()) < 25:
                continue
            breadcrumb = " > ".join(p for p in [title, *hpath] if p)
            expanded_body = expand_code_samples(raw_slice, branch_dir)
            indexed = f"{breadcrumb}\n{expanded_body}".strip() if breadcrumb else expanded_body.strip()
            linked_gates = sorted(set(FEATURE_STATE_RE.findall(raw_slice)))
            chunks.append(
                ChunkRecord(
                    point_id=make_point_id(branch, rel_path, ordinal),
                    version=version,
                    branch=branch,
                    commit_sha=commit_sha,
                    file=rel_path,
                    start_line=ps + 1,
                    end_line=pe,
                    heading_path=[p for p in [title, *hpath] if p],
                    doc_kind=doc_kind,
                    is_generated=is_generated,
                    raw_text=raw_slice,
                    indexed_text=indexed[:6000],
                    bm25_text=expanded_body.strip()[:6000],
                    extracted_identifiers=extract_identifiers(indexed + "\n" + raw_slice),
                    linked_gates=linked_gates,
                    raw_sha256=raw_sha,
                )
            )
            ordinal += 1

    # Link adjacent chunks for cross-boundary quote stitching
    for i, c in enumerate(chunks):
        if i > 0:
            c.prev_chunk_id = chunks[i - 1].point_id
        if i + 1 < len(chunks):
            c.next_chunk_id = chunks[i + 1].point_id
    return chunks


# --- Parquet Embedding Cache ---

def load_embed_cache(cache_path: Path, model_id: str) -> dict[str, np.ndarray]:
    if not cache_path.exists():
        return {}
    table = pq.read_table(cache_path)
    hashes = table["hash"].to_pylist()
    models_col = table["model_id"].to_pylist()
    vectors = table["vector"].to_pylist()
    cache: dict[str, np.ndarray] = {}
    for h, m, v in zip(hashes, models_col, vectors):
        if m == model_id and v is not None:
            cache[h] = np.asarray(v, dtype=np.float32)
    return cache


def save_embed_cache(cache_path: Path, model_id: str, cache: dict[str, np.ndarray]) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    hashes = list(cache.keys())
    vectors = [cache[h].astype(np.float32).tolist() for h in hashes]
    schema = pa.schema([
        ("hash", pa.string()),
        ("model_id", pa.string()),
        ("vector", pa.list_(pa.float32())),
    ])
    table = pa.table(
        {"hash": hashes, "model_id": [model_id] * len(hashes), "vector": vectors},
        schema=schema,
    )
    tmp = cache_path.with_suffix(".parquet.tmp")
    pq.write_table(table, tmp, compression="zstd")
    os.replace(tmp, cache_path)


def text_cache_key(model_id: str, indexed_text: str) -> str:
    return hashlib.sha256(f"{model_id}|{indexed_text}".encode("utf-8")).hexdigest()


# --- Qdrant v1.21.0 Collection Setup ---

def ensure_collection(client: QdrantClient, col: str, dim: int, recreate: bool) -> None:
    exists = client.collection_exists(col)
    if exists and recreate:
        print(f"  Deleting existing collection {col}...")
        client.delete_collection(col)
        exists = False

    if not exists:
        print(f"  Creating collection {col} (dim={dim}, turbo8, cached, HNSW paused for bulk load)...")
        client.create_collection(
            collection_name=col,
            vectors_config={
                "dense": models.VectorParams(
                    size=dim,
                    distance=models.Distance.COSINE,
                    datatype=models.Datatype.TURBO8,
                    memory="cached",
                    hnsw_config=models.HnswConfigDiff(
                        indexing_effort=models.IndexingEffort.HIGH,
                    ),
                )
            },
            shard_number=1,
            replication_factor=1,
            optimizers_config=models.OptimizersConfigDiff(
                indexing_threshold=0,
            ),
            strict_mode_config=models.StrictModeConfig(
                enabled=True,
                unindexed_filtering_retrieve=False,
            ),
        )
        # Create ALL payload indexes BEFORE uploading points.
        # In Qdrant v1.21.0, enable_hnsw=False is mandatory on text & auxiliary indexes.
        # Native BM25 indexes bm25_text (body-only, avoiding xberg#1393 sibling dilution).
        client.create_payload_index(
            col,
            field_name="bm25_text",
            field_schema=models.TextIndexParams(
                type=models.TextIndexType.TEXT,
                tokenizer=models.TokenizerType.CODE,
                lowercase=True,
                phrase_matching=True,
                enable_hnsw=False,
                scoring=models.TextScoringParams(type=models.TextScoringType.BM25),
            ),
        )
        client.create_payload_index(
            col,
            field_name="extracted_identifiers",
            field_schema=models.KeywordIndexParams(
                type=models.KeywordIndexType.KEYWORD,
                enable_hnsw=False,
            ),
        )
        client.create_payload_index(
            col,
            field_name="file",
            field_schema=models.KeywordIndexParams(
                type=models.KeywordIndexType.KEYWORD,
                prefix=True,
                enable_hnsw=False,
            ),
        )
        client.create_payload_index(
            col,
            field_name="doc_kind",
            field_schema=models.KeywordIndexParams(type=models.KeywordIndexType.KEYWORD),
        )
        client.create_payload_index(
            col,
            field_name="is_generated",
            field_schema=models.BoolIndexParams(type=models.BoolIndexType.BOOL),
        )
        client.create_payload_index(
            col,
            field_name="version",
            field_schema=models.KeywordIndexParams(type=models.KeywordIndexType.KEYWORD),
        )
        client.create_payload_index(
            col,
            field_name="commit_sha",
            field_schema=models.KeywordIndexParams(
                type=models.KeywordIndexType.KEYWORD,
                enable_hnsw=False,
            ),
        )


def git_run(branch_dir: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-c", f"safe.directory={branch_dir.resolve()}", "-C", str(branch_dir), *args],
        text=True,
    ).strip()


def get_files_for_branch(
    branch_dir: Path, sync: bool, last_sha: str | None, cur_sha: str
) -> tuple[list[Path], list[str], bool]:
    """Return (files_to_index, rel_paths_to_delete, is_incremental)."""
    docs_root = branch_dir / "content" / "en" / "docs"
    all_md = sorted(docs_root.rglob("*.md"))

    if not sync or not last_sha or last_sha == cur_sha:
        if sync and last_sha == cur_sha:
            return [], [], True
        return all_md, [], False

    diff_out = git_run(branch_dir, "diff", "--name-status", f"{last_sha}..{cur_sha}")
    changed_docs: set[str] = set()
    deleted_docs: set[str] = set()
    shared_changed = False

    for line in diff_out.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status = parts[0]
        if status.startswith("R") and len(parts) >= 3:
            old_rel, new_rel = parts[1], parts[2]
            if old_rel.startswith("content/en/docs/"):
                deleted_docs.add(old_rel)
            if new_rel.startswith("content/en/docs/") and new_rel.endswith(".md"):
                changed_docs.add(new_rel)
            continue
        rel = parts[1]
        if rel == "hugo.toml" or rel.startswith("content/en/examples/") or "/feature-gates/" in rel:
            shared_changed = True
        if rel.startswith("content/en/docs/") and rel.endswith(".md"):
            if status.startswith("D"):
                deleted_docs.add(rel)
            else:
                changed_docs.add(rel)

    if shared_changed:
        print("  Shared file changed (hugo.toml / examples / feature-gates) -> full branch re-index")
        return all_md, sorted(deleted_docs), False

    files = [branch_dir / r for r in sorted(changed_docs) if (branch_dir / r).is_file()]
    return files, sorted(deleted_docs | changed_docs), True


def upsert_chunks(
    client: QdrantClient,
    col: str,
    chunks: list[ChunkRecord],
    cache: dict[str, np.ndarray],
    model_id: str,
    batch_size: int = 128,
) -> None:
    points: list[models.PointStruct] = []
    for c in chunks:
        key = text_cache_key(model_id, c.indexed_text)
        vec = cache[key]
        if not np.all(np.isfinite(vec)):
            raise ValueError(f"Non-finite vector detected for {c.file}:{c.start_line}")
        points.append(
            models.PointStruct(
                id=c.point_id,
                vector={"dense": vec.tolist()},
                payload={
                    "version": c.version,
                    "branch": c.branch,
                    "commit_sha": c.commit_sha,
                    "file": c.file,
                    "start_line": c.start_line,
                    "end_line": c.end_line,
                    "heading_path": c.heading_path,
                    "doc_kind": c.doc_kind,
                    "is_generated": c.is_generated,
                    "raw_text": c.raw_text,
                    "indexed_text": c.indexed_text,
                    "bm25_text": c.bm25_text,
                    "extracted_identifiers": c.extracted_identifiers,
                    "linked_gates": c.linked_gates,
                    "raw_sha256": c.raw_sha256,
                    "prev_chunk_id": c.prev_chunk_id,
                    "next_chunk_id": c.next_chunk_id,
                },
            )
        )
        if len(points) >= batch_size:
            client.upsert(collection_name=col, points=points, wait=False)
            points = []
    if points:
        client.upsert(collection_name=col, points=points, wait=False)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--recreate", action="store_true", help="Drop and recreate collections")
    parser.add_argument("--sync", action="store_true", help="Incremental sync via git diff")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="fastembed model name")
    parser.add_argument("--embed-batch", type=int, default=64)
    parser.add_argument("--upsert-batch", type=int, default=128)
    args = parser.parse_args()

    t0 = time.time()
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    branches: dict[str, dict[str, Any]] = manifest["branches"]

    print(f"Connecting to Qdrant at {QDRANT_URL} (prefer_grpc=True)...")
    client = QdrantClient(url=QDRANT_URL, prefer_grpc=True, timeout=60)

    # Phase 1: Chunk all target branches
    branch_chunks: dict[str, list[ChunkRecord]] = {}
    branch_deletes: dict[str, list[str]] = {}
    branch_incremental: dict[str, bool] = {}
    unique_texts: dict[str, str] = {}

    for branch, meta in branches.items():
        branch_dir = RAW_BASE / branch
        cur_sha = git_run(branch_dir, "rev-parse", "HEAD")
        meta["commit_sha"] = cur_sha
        last_sha = meta.get("last_indexed_sha") if not args.recreate else None

        files, deletes, is_inc = get_files_for_branch(branch_dir, args.sync, last_sha, cur_sha)
        branch_deletes[branch] = deletes
        branch_incremental[branch] = is_inc

        if args.sync and is_inc and not files and not deletes:
            print(f"[{branch} / {meta['version']}] already up to date at {cur_sha[:12]}")
            branch_chunks[branch] = []
            continue

        chunks: list[ChunkRecord] = []
        for fp in files:
            chunks.extend(chunk_file(branch, meta["version"], cur_sha, branch_dir, fp))
        branch_chunks[branch] = chunks
        for c in chunks:
            k = text_cache_key(args.model, c.indexed_text)
            if k not in unique_texts:
                unique_texts[k] = c.indexed_text
        print(f"[{branch} / {meta['version']}] {len(files)} files -> {len(chunks)} chunks (incremental={is_inc})")

    total_chunks = sum(len(v) for v in branch_chunks.values())
    if total_chunks == 0 and all(not v for v in branch_deletes.values()):
        print("Nothing to index.")
        return 0

    # Phase 2: Load Parquet embedding cache & embed ONLY cache misses
    cache = load_embed_cache(CACHE_PATH, args.model)
    missing_keys = [k for k in unique_texts if k not in cache]
    hits = len(unique_texts) - len(missing_keys)
    print(
        f"\nEmbedding cache ({CACHE_PATH.name}): "
        f"{total_chunks} total chunks -> {len(unique_texts)} unique texts | "
        f"{hits} cache hits | {len(missing_keys)} to embed"
    )

    dim = DEFAULT_DIM
    if cache:
        dim = int(next(iter(cache.values())).shape[0])

    if missing_keys:
        import onnxruntime as ort

        device = os.environ.get("EMBED_DEVICE", "auto").strip().lower()
        if device in ("auto", "cuda") and hasattr(ort, "preload_dlls"):
            ort.preload_dlls()
        avail = ort.get_available_providers()
        if device == "cpu":
            providers = ["CPUExecutionProvider"]
        elif device == "cuda":
            if "CUDAExecutionProvider" not in avail:
                raise RuntimeError(f"EMBED_DEVICE=cuda requested, but available providers are {avail}")
            providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
        else:
            providers = (
                ["CUDAExecutionProvider", "CPUExecutionProvider"]
                if "CUDAExecutionProvider" in avail
                else ["CPUExecutionProvider"]
            )
        print(f"Loading fastembed model: {args.model} (EMBED_DEVICE={device}, providers={providers})...")
        embedder = TextEmbedding(model_name=args.model, providers=providers)
        missing_texts = [unique_texts[k] for k in missing_keys]
        t_emb = time.time()
        new_count = 0
        for i, vec in enumerate(embedder.embed(missing_texts, batch_size=args.embed_batch)):
            arr = np.asarray(vec, dtype=np.float32)
            if not np.all(np.isfinite(arr)):
                raise ValueError(f"Model produced non-finite embedding at index {i}")
            cache[missing_keys[i]] = arr
            dim = int(arr.shape[0])
            new_count += 1
            if new_count % 1000 == 0 or new_count == len(missing_keys):
                elapsed = time.time() - t_emb
                rate = new_count / max(elapsed, 0.001)
                print(f"  Embedded {new_count}/{len(missing_keys)} ({rate:.1f} chunks/s)")
        save_embed_cache(CACHE_PATH, args.model, cache)
        print(f"Saved Parquet cache to {CACHE_PATH} ({len(cache)} unique vectors, {CACHE_PATH.stat().st_size / 1e6:.1f} MB)")

    # Phase 3: Create collections & upsert into Qdrant v1.21.0
    print("\nUpserting into Qdrant collections...")
    for branch, meta in branches.items():
        col = meta["collection"]
        chunks = branch_chunks[branch]
        deletes = branch_deletes[branch]
        is_inc = branch_incremental[branch]

        ensure_collection(client, col, dim=dim, recreate=args.recreate)

        if deletes:
            for rel_path in deletes:
                client.delete(
                    collection_name=col,
                    points_selector=models.FilterSelector(
                        filter=models.Filter(
                            must=[models.FieldCondition(key="file", match=models.MatchValue(value=rel_path))]
                        )
                    ),
                    wait=True,
                )

        if chunks:
            upsert_chunks(client, col, chunks, cache, args.model, batch_size=args.upsert_batch)

        if not is_inc:
            # Restore indexing_threshold (KB) so Qdrant builds HNSW graph cleanly
            client.update_collection(
                collection_name=col,
                optimizers_config=models.OptimizersConfigDiff(indexing_threshold=10000),
            )

        # Wait briefly for async upserts to flush and green status
        expected = len(chunks) if not is_inc else None
        for _ in range(120):
            info = client.get_collection(col)
            ready = str(info.status).lower().endswith("green")
            if ready and (expected is None or (info.points_count or 0) >= expected):
                break
            time.sleep(0.5)
        info = client.get_collection(col)
        meta["last_indexed_sha"] = meta["commit_sha"]
        print(f"  {col}: status={info.status} | points={info.points_count} | indexed_vectors={info.indexed_vectors_count}")

    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"\nDone in {time.time() - t0:.1f}s. Updated {MANIFEST_PATH}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

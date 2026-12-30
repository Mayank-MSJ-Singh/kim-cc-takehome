# Plan — Grounded Multi-Version Kubernetes Documentation Assistant

> **Status:** Updated after peer review & architectural alignment (Wed, Dec 30, 2026).
> **Deadline horizon:** Wed Dec 30 → Mon Jan 4 (~4.5 days remaining).
> **Budget cap:** Strictly **< $30** total across all model API calls and hosting (**open-weights-first**, minimal API spend).
> **Quality goal:** **≥ 95% `StrictFaith_ans` / `SlotEM` as a stretch goal** (not a hard pass/fail gate that starves Part 2 — an honest 91–93% with clean abstention and error waterfall beats chasing 95% at the cost of Part 2), plus **100%** deterministic exact-quote validity on non-abstained quotes.
> **Stack split:**
> - **This repo (Python):** retrieval, Qdrant indexing, evaluation, chat backend, `./ask` CLI.
> - **Local inference (separate microservice):** **`vLLM`** running in its own container/process exposing OpenAI-compatible `/v1/chat/completions` — zero `llama.cpp` compiling, decoupled from this repo, identical HTTP contract to serverless MoEs and commercial APIs.

---

## 1. Contract & Targets (from Candidate Brief)

- **CLI contract:** `./ask "question"` outputs JSON:
  ```json
  {
    "answer": "...",
    "quotes": [
      { "version": "1.37", "file": "content/en/docs/...", "text": "..." }
    ]
  }
  ```
- **Corpus:** 4 upstream-supported K8s minor versions (`v1.38` on `main`, `v1.37` on `release-1.37`, `v1.36` on `release-1.36`, `v1.35` on `release-1.35`). Explicitly note the `main` vs literal `release-1.34..1.37` ambiguity in the write-up.
- **Verification surface:** **`raw_git_blob`** — exact unmodified UTF-8 substrings of files in `kubernetes/website` release branches (not Hugo-rendered HTML).
- **Part 2 targets (at 1M questions/month ≈ 0.39 QPS avg):**
  - Cost/question **≤ 1/5 (20%)** of Part 1 baseline (full unit cost: embed + rerank + gen + retries + cache writes + hosting amortization).
  - p95 latency **≤ 1/2 (50%)** of Part 1 baseline (`cold_nocache` reported separately from `warm_replay`, with **burst concurrency** accounted for rather than zero-concurrency `-np 1`).
  - Quality **must not get worse** vs Part 1 baseline (paired non-inferiority, not `McNemar p > 0.05`).
  - At least **one version tried** must run on an open-weights model.
  - **Honesty rule:** if any target is missed, show exact evidence why rather than claiming a thin hit.
- **Deliverables:** un-squashed Git history, `./ask "question"`, append-only experiment log (incl. failures with NULLs on aborts), **20 hand-graded answers** (grade + one-line why), **≤ 2-page write-up** (what built first, what changed, what threw away & why, one surprising result, exact spend).

---

## 2. Current State (Verified Live — Dec 30, 2026)

- **Hardware:** RTX 5060 Laptop (**8,151 MiB** GDDR7, Blackwell `sm_120`), 16-core Ryzen 7 250 w/ Radeon 780M iGPU, 30 GiB RAM, 160 GB free disk.
- **Source of truth:** `data/raw/k8s-website/<branch>` (sparse blobless clones keeping **`.git/` + `hugo.toml`** for incremental `git fetch` / `git diff` sync).
- **Embedding cache:** `data/cache/embeddings.parquet` (**55.5 MB**, zstd `float32`, keyed by `sha256(model_id | indexed_text)`).
- **Embedding model:** `BAAI/bge-base-en-v1.5` (768-dim, local `fastembed` ONNX, **$0 cost**, configurable via **`EMBED_DEVICE=cpu|cuda|auto`**):
  - **Ingestion:** defaults to `cuda` (ran at **282.1 chunks/s**, 28.5× faster than CPU's 9.9 chunks/s) → full build in **96.4s**.
  - **Query time:** defaults to **`cpu`** locally (~20–40 ms for 1 question) so **vLLM gets 100% of the 8 GB RTX 5060 VRAM**; flip `EMBED_DEVICE=cuda` in production where dedicated GPU headroom is available.
- **Surprise finding already measured:** removing `[v1.3x]` prefix from `indexed_text` jumped cross-version dedup from **5.5% → 63.1%** (`51,501 total → 19,013 unique texts`).
- **Qdrant `1.21.0` (4 isolated single-shard collections, green, `strict_mode_config` enabled):**

| Branch | Version | Commit SHA | Collection | Points |
|---|---|---|---|---|
| `main` | `v1.38` | `81debb72f289` | `k8s_v1_38` | **14,164** |
| `release-1.37` | `v1.37` | `d443828423ed` | `k8s_v1_37` | **13,787** |
| `release-1.36` | `v1.36` | `48085192be50` | `k8s_v1_36` | **13,167** |
| `release-1.35` | `v1.35` | `6c86b2a747d4` | `k8s_v1_35` | **10,383** |
| **Total** | | | **4 collections** | **51,501** |

- **Exact SIMD scan kept intentionally:** `indexed_vectors=0` because 8 segments × ~1,700 `turbo8` 768d vectors ≈ 1.3 MB < `full_scan_threshold_kb=10000` KB → **1.00 dense recall** in single-digit ms (only revisit if QPS bursts >20–50 or corpus grows 10×).
- **Deferred housekeeping (Sunday):** exclude `content/en/docs/test.md` (22 chunks in `k8s_v1_38`), untrack old `data/raw/` deletions from commit `1fcaec33` (`git rm -r --cached data/raw`), fix Docker boot-mount race (`--restart no` or named volume), add `docker-compose.yml` + `./scripts/setup_corpus.sh` + pre-recorded eval artifacts for grader portability.

---

## 3. Target Runtime Architecture

```text
User Question
   │
   ▼
1. src/router.py      Deterministic version routing (pre-generative)
   │                    • 1 explicit version  → that collection only
   │                    • Diff / multi-ver    → per-branch quota across target collections
   │                    • Unversioned         → default k8s_v1_38 (+ fallback on weak match)
   ▼
2. src/retriever.py   Hybrid Qdrant v1.21.0 search (query_points, with_prefetch_scores=True)
   │                    • Embed 1 query on CPU (~20–40 ms; keeps all 8 GB VRAM free for vLLM)
   │                    • dense (768d BGE, turbo8, limit=100) + native BM25 (bm25_text, code tokenizer)
   │                    • Conditional exact lookup on extracted_identifiers (ONLY if query has flags/APIs/Gates)
   │                    • Auto-fetch linked feature-gates/<Gate>.md when prose uses {{< feature-state >}}
   │                    • Configurable fusion: rrf_k2 | rrf_k10 | rrf_k61 | dbsf
   ▼
3. src/llm.py         Single OpenAI-compatible HTTP client (/v1/chat/completions)
   │                    • Local vLLM microservice (RTX 5060, 4-bit AWQ/GPTQ, continuous batching)
   │                    • Serverless open-weights MoEs (DeepInfra / Inference.net — verify live pricing)
   │                    • Optional commercial API (Part 1 baseline / Tier-3 cross-family judge)
   ▼
4. src/verifier.py    Deterministic raw_git_blob quote verifier (NO fuzzy pass!)
   │                    • Exact raw UTF-8 substring check against data/raw/k8s-website/<branch>/<file>
   │                    • Lossless-only fallback (NFC, \r\n→\n, wrapped prose ws outside code/YAML)
   │                    • Failure codes: FILE_NOT_FOUND | CROSS_BRANCH_LEAK | PARAPHRASED_DRIFT | FABRICATED
   │                    • Hard semantic-invariant guards (numbers, versions, booleans, not/never/no, must/should/may)
   ▼
./ask "question"      JSON { "answer": ..., "quotes": [{ "version", "file", "text" }] }
```

---

## 4. Key Upgrades Folded In From Peer Review

1. **Split `bm25_text` (body-only) vs `dense_text` (breadcrumb + body)** — fixes `xberg#1393` sibling flag dilution inside `kube-apiserver.md`! **Zero re-embedding:** reuses `data/cache/embeddings.parquet` and re-upserts 51.5k points in seconds.
2. **Auto-fetch `linked_gates` for `{{< feature-state >}}`** — extract `feature_gate_name` into unindexed `linked_gates` payload field (read-only); when a retrieved prose chunk cites a gate shortcode, auto-fetch the atomic `feature-gates/<Gate>.md` point from the same branch collection via the already-indexed **`file`** field (respects `strict_mode_config` — zero HTTP 400!) or deterministic `retrieve(ids=[...])` so the LLM quotes raw YAML frontmatter lines (`stage`, `defaultValue`, `fromVersion`, `toVersion`) directly.
3. **Conditional `extracted_identifiers` lookup (NOT a permanent 3rd prefetch leg)** — extract identifiers from the user query with regex (`--flags`, `*.k8s.io/v*`, `CamelCase`). Only when ≥1 identifier is present (or when `with_prefetch_scores` shows high dense + `None` BM25), trigger exact-identifier lookup/boost so conceptual queries stay clean.
4. **3-tier grading funnel** (stays well under 8 GB VRAM and `< $30`):
   - **Tier 1 (100% of runs, `$0`):** deterministic (`SchemaValid_ans`, `QuoteExact_raw`, `QuoteExact_norm`, `CrossBranchLeakRate`, `SlotEM`, `AbstentionRecall`, `FalseRefusalRate`, retrieval `Recall@k` / `nDCG@10` / `VersionPurity@k`).
   - **Tier 2 (finalists, `$0`):** local Dual NLI (`HHEM-2.1-open` + `MiniCheck-Flan-T5-Large`) run **sequentially** (fits 8 GB VRAM); used as a **disagreement flagger** and relative tracker (avoid aggressive custom thresholds vulnerable to base-rate shift).
   - **Tier 3 (baseline + final 2–3 contenders only, ~$2–$4):** one strong **cross-family LLM judge** on the full eval set, calibrated against the 20 hand-graded items.
5. **120–150 query eval set (anti-bias):**
   - **Blind diff-sampling** from `git diff release-1.35..main` (plus random `feature-gates/*.md` & `cli_ref` files) — write questions & gold `file`/slot **before** running the retriever.
   - **External anchor:** pull 30–50 queries from `evgenypal/k8s-docs-rag-bench` (filtered to files existing in `v1.38`) as an unbiased holdout/Slice E check.
   - Cap **≤ 3 queries per `doc_cluster_id`**, SHA-256 lock `eval/eval_dataset.jsonl`.
6. **Honest Part 1 baseline option:** Standard mid-to-frontier API model (~$2.36 per 150q run at ~$3/$15 per 1M) *or* explicitly document if using an open-weights baseline (noting the tighter ≤1/5 cost math).
7. **vLLM microservice 8 GB VRAM plan:**
   - Run **4-bit quantized (AWQ/GPTQ) 4B–8B** models (`--max-model-len 8192`, `--gpu-memory-utilization 0.90`, `--enforce-eager` if CUDA graphs push over 8 GB).
   - Smoke-test **20 JSON schema calls** first on every candidate to catch whitespace runaways (e.g., `Qwen3.5-9B` XGrammar #38696) and `reasoning_content` leakage.
   - Measure **concurrent burst latency** (e.g., C=4–8 requests) on vLLM continuous batching and/or serverless MoEs so Part 2 p95 claims reflect widget traffic rather than single-user serial execution.
8. **Grader portability:** `docker-compose.yml` + `./scripts/setup_corpus.sh` + pre-recorded eval artifacts committed in repo (no Qdrant Cloud free-tier idle suspension).

---

## 5. Tightened Schedule (Wed Dec 30 → Mon Jan 4)

| Day | Focus & Hard Cut-Line |
|---|---|
| **Wed (Today)** | Split `bm25_text` vs `dense_text` + extract `linked_gates` (re-upsert from Parquet cache); build `src/router.py`, `src/retriever.py`, `src/verifier.py`; unit-test on tricky flags/gates/cross-branch quotes. |
| **Thu (Cut-line)** | Build & SHA-lock **120–150 query eval set** (blind diff-sampled + `k8s-docs-rag-bench` anchor + E2 cache traps); run `$0` retrieval fusion sweep (`rrf_k2` vs `k10` vs `k61` vs `dbsf`); build `src/llm.py` + `./ask`; **log official Part 1 baseline** in `eval/experiments.csv`. |
| **Fri** | **Part 2 serverless open-weights MoE runs** (`GLM-4.7-Flash`, `Gemma-4-26B-A4B-it`, `Qwen3.6-35B-A3B` — verify live slugs & cache billing first); prompt/prefix-cache & `top-k` trimming; `cold_nocache` vs burst latency measurements. |
| **Sat** | **Local vLLM microservice (RTX 5060, 8 GB)** open-weights ablation (4-bit AWQ/GPTQ, 20-call JSON smoke test first); optional guarded response cache (`warm_replay` vs Slice E2); Tier-2 sequential Dual NLI + Tier-3 cross-family judge on finalists. |
| **Sun** | Housekeeping (`test.md`, `git rm -r --cached data/raw`, Qdrant restart policy, `docker-compose.yml` + `setup_corpus.sh`); **20-item stratified hand-graded audit** (explicitly noting 13.9% 95% upper defect bound at 0 defects); **≤ 2-page write-up** + defense prep. |

---

## 6. Intentionally Rejected / Skipped (With Evidence)

| Idea | Why Skipped |
|---|---|
| **Compiling `llama.cpp` locally** | Replaced by decoupled **vLLM microservice** (matches real prod, continuous batching, identical OpenAI-compatible HTTP API). |
| **TurboQuant / PolarQuant / QJL** for KV cache | Dec 2026 audit + primary papers: slower than FP8 on H100/A100 (`0.51×–0.80×`), QJL dropped in prod, 3-bit keys collapse 128K multi-key retrieval up to −62 pts while NIAH stays ≥97%, unsupported on MLA/hybrids. |
| **Single shared Qdrant collection + `is_tenant: true`** | +9.8% to +17.5% BM25 IDF skew on version-specific APIs/flags; v1.21.0 `require_tenant_filter` leaves `match.any`, ID lookups, writes, and deletes unchecked. |
| **SQLite / Postgres / Redis for doc-chunk cache** | Unnecessary for batch docs sync; Parquet + Qdrant is clean and maps 1:1 to S3 Parquet in production. (Redis only makes sense later for hot query caching.) |
| **HyDE (hypothetical doc expansion)** | Fabricates plausible but wrong numeric defaults/flags (T2-RAGBench). |
| **Fuzzy matching as quote pass** | Raw Levenshtein/RapidFuzz passes `false→true` and `v1.36→v1.37` at >95% similarity. |
| **Claim-level precision averaging** | Masks single-claim hallucinations (40/400 bad answers = 98% claim prec vs 90% `StrictFaith_ans`). |
| **`McNemar p > 0.05` for "not worse"** | Conflates low statistical power with equivalence; use paired non-inferiority instead. |
| **Qdrant Cloud free tier for grading** | Suspends when idle; local `docker-compose.yml` + `setup_corpus.sh` + committed artifacts are safer. |

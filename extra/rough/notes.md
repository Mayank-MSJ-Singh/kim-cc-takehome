# Consolidated Study Notes — `extra/` Corpus

> **Scope note:** The candidate brief estimates "about 6 to 8 hours of work, returned within one week." Our study and subsequent execution span the full week, so these notes capture full depth, subtle tradeoffs, ambiguities, and defense points without rushing — and without drafting an implementation plan yet.

**Reading progress:** 11 / 11 PDFs studied (ALL 351 pages complete — including Qdrant Docs RAG Empirical Findings).

---

## 1. Candidate Brief — `Applied AI take-home_ Grounded documentation assistant (candidate brief).pdf` (2 pp)

### Core Task
Build a grounded Kubernetes documentation assistant answering from the **four most recent minor versions** of official Kubernetes docs, verified against release branches of `kubernetes/website`.

### Hard Requirements & Targets
| Area | Requirement | Subtlety / Implication |
|---|---|---|
| Corpus | 4 most recent minor versions of Kubernetes from `kubernetes/website` release branches | Must confirm exact versions & pin branch/commit refs; graders verify quotes against those release branches. |
| Grounding (Part 1) | Every answer carries an exact quote from the docs that supports it | Quote must be exact text (`version`, `file`, `text`), not paraphrased; must actually support the claim, not just exist in the file. Watch unanswerable/version-specific questions and Hugo markup. |
| Test set (Part 1) | No test questions provided; write our own | Must design a defensible eval set covering edge cases before optimizing. |
| Production scale (Part 2) | Live chat widget at **1M questions / month** | ≈0.386 avg QPS; fixed hosting costs (GPU/vector DB) amortize across 1M queries, while API tokens scale linearly. |
| Cost target (Part 2) | **≤ 1/5 (≤20%)** of Part 1 cost/question | Must measure full apples-to-apples unit cost (retrieval/embed + rerank + generation + hosting amortization + retries/fallbacks). |
| Latency target (Part 2) | **p95 ≤ 1/2 (≤50%)** of Part 1 | Need sufficient sample size for meaningful p95 measurement (not 5 calls). |
| Quality target (Part 2) | Answers **must not get worse** | Needs a clear metric + statistical rigor; note the brief values honest explanation of missed targets over thin evidence. |
| Open-weights (Part 2) | At least one version **tried** must run on an open-weights model (hosted anywhere) | Can be self-hosted, serverless inference, or local; must track cost under $30 budget. |
| Spend cap | **< $30** total on models and hosting; report actual spend | Hard cap across all Part 1 + Part 2 + eval + experiments. |
| Ambiguities | Graders will not answer clarifying questions | Every interpretation (e.g., exact quote normalization, abstention schema, 1M/month cost model, version selection) must be explicit and defensible. |

### Deliverables
1. **Repository with full commit history** — do **not** squash commits.
2. **CLI entrypoint `./ask "question"`** — outputs JSON with:
   - `answer` (string)
   - `quotes` (list of objects, each with `version`, `file`, `text`)
   - Graders will run unseen questions live and via this command.
3. **Experiment log** — one row per run (including failed runs): what changed, cost/question, p95 latency, quality. Raw is fine.
4. **20 hand-graded answers** — grade + one-line rationale each.
5. **Write-up (≤ 2 pages)** — what built first, what changed, what threw away and why, and one surprising result.

### Follow-Up Conversation (45 min)
1. Live execution on graders' questions.
2. Deep dive into specific rows of the experiment log and hand-graded answers.
3. Live constraint-change exercise (working through architectural/economic consequences).

### Rules of Thumb for Defense
- AI coding tools are explicitly allowed; ownership of **decisions, measurements, and ability to defend them** is what is scored.
- Never fabricate or over-claim a target hit; if a target is missed, show exact evidence why.

---

## 2. Docs Indexing Strategy — `deep-research/Kubernetes Website Docs Indexing Strategy.pdf` (22 pp)

### Version / Branch Mapping (as of Dec 29, 2026 — verify live before use)
| Minor | `kubernetes/website` branch | K8s tag | Lifecycle status |
|---|---|---|---|
| `v1.38` | `main` | `v1.38.0` | Latest active (doc cites 3rd-party tracker for Dec 16, 2026 release) |
| `v1.37` | `release-1.37` | `v1.37.4` | Active supported |
| `v1.36` | `release-1.36` | `v1.36.8` | Active supported |
| `v1.35` | `release-1.35` | `v1.35.12` | Maintenance mode (Dec 28, 2026); EOL 2027-02-28 |
| `v1.34` | `release-1.34` | `v1.34.13` | EOL (2026-10-27) |

- Always verify via `git ls-remote` **and** root `hugo.toml` (`[[params.versions]]` is authoritative — `main` maps to the latest active version, while Prow config may reference `release-1.38`).
- `snapshot-initial-v1.x` tags exist for immutable release-day snapshots vs moving branch tips.
- Exact `git diff --stat` churn across branches was **not** measured by the report; must measure after cloning.

### Minimal Fetching Strategy
- Combine `--filter=blob:none --no-checkout --depth=1 --single-branch` with `git sparse-checkout init --cone` and `set content/en/docs content/en/examples`.
- Cone mode automatically checks out root `hugo.toml` (needed for `[params].latest` and `[[params.versions]]`).
- Add `static/docs/reference/generated/kubernetes-api` only if indexing standalone HTML API reference.
- Avoid pitfalls: `--depth=1` alone fetches all blobs; `sparse-checkout` without `--filter=blob:none` downloads excluded blobs; non-cone mode is deprecated; `--filter=tree:0` refetches trees per commit on inspection.

### Three Structural Traps in `kubernetes/website`
1. **Hugo & Docsy Shortcodes** (`hugo.toml`: `typographer = false` keeps literal `--` intact [issue #20915], `unsafe = true`, Goldmark `definitionList/table/parser attribute`, `autoHeadingIDType = "blackfriday"`, TOC H2–H3 only):
   - **Alerts/Callouts** (`{{< alert ... >}}`, legacy `{{< note >}}`/`caution`/`warning`): title renders dynamically; indent 4 spaces in lists.
   - **Tabs** (`{{< tabs >}}`, `{{% tab %}}` vs `{{< tab >}}`, self-closing `include="..."`): zero inner text in parent `.md` when using `include`.
   - **Glossary** (`glossary_tooltip`, `glossary_definition`): pulls from `content/en/docs/reference/glossary/`.
   - **Feature-state** (`feature_gate_name="..."`): dynamically synthesizes stage/default/version from YAML `stages:` in `content/en/docs/reference/command-line-tools-reference/feature-gates/`.
   - **Code samples / includes** (`code_sample`, `include`): pulls YAML from `content/en/examples/` or sibling `.md`.
   - **Localized headings & version token** (`{{< heading "whatsnext" >}}`, `{{< latest-version >}}`): no `#` token in source; unchanged `.md` renders *different* version strings across branches!
   - **Table captions** (`{{< table caption="..." >}}`): breaks naive pipe-table parsers without blank lines.
2. **Markdown Conventions**:
   - No `#` H1 in body (title is in YAML frontmatter).
   - HTML comments mark structural sections (`overview`, `body`, `steps`, etc.).
   - Ordered lists use uniform `1.` for all items.
   - CLI `<placeholder>` syntax gets destroyed by naive HTML-stripping regexes.
3. **Generated vs Hand-Authored Docs**:
   - Separate `doc_kind` / `is_generated`: auto-generated trees (`kubernetes-api/`, `config-api/`, `kubectl/generated/`, `kubeadm/generated/`, and standalone HTML in `static/docs/reference/generated/kubernetes-api/v1.XX/`) have heavy flag/enum repetition that crowds out conceptual prose in lexical search.
   - `update-imported-docs/` is deprecated; `kubernetes-sigs/reference-docs` generates reference docs.

### Core Grounding Principle: `raw_text` vs `expanded_text`
- **Never** overwrite `raw_text` (exact Git file bytes) with shortcode-expanded text.
- Use `expanded_text` only for retrieval/search; emit **`raw_exact` quotes** against the actual release branch files (and cite referenced feature-gate / glossary / example files when the fact lives there).
- Never run smart-quote / em-dash normalization on CLI flags (`--`).

### Storage Schema & Engine Choice
- **SQLite + FTS5** (canonical operational store): WAL mode, ACID point lookups for quote verification, single-file portability, incremental updates.
  - Content-addressed 7-table design: `blobs` (SHA-256 of raw file bytes, deduplicated across all 4 versions!), `branch_snapshots`, `branch_files`, `shortcode_deps`, `chunks` (1-indexed inclusive `start_line`, `end_line`, `raw_text`, `expanded_text`), `chunks_fts` (external-content FTS5), `quotes` ledger.
  - **Gotchas**: FTS5 `bm25()` is *more negative = better* (`ORDER BY bm25(...) ASC`); `porter unicode61` splits hyphenated tokens (`kube-apiserver`, `--dry-run`, `v1beta4`) so add a normalized exact-identifier field; separate large text blobs from mutable metadata; remember FTS5 sync triggers / rebuilds when using `content='chunks'`.
  - `sqlite-vec` is pre-v1 (brute-force KNN stable; ANN alpha).
- **DuckDB** (analytical sidecar): `ATTACH 'k8s_docs.sqlite' AS k8s (TYPE SQLITE, READ_ONLY)` for cross-version blob-diff queries without duplicating storage. `match_bm25()` is *higher = better* (`DESC`); `vss` HNSW persistence is experimental.
- **Two-step verification invariant**: (1) `branch_files.blob_sha256 == quotes.blob_sha256` (matching raw file bytes at `commit_sha`), (2) slice matches `quote_sha256` (plus exact substring check for intra-line quotes).

---

## 3. Multi-Version Retrieval Architecture — `deep-research/Kubernetes Multi-Version Retrieval Architecture.pdf` (47 pp)

### Critical Branch-Selection Hazard
- Literal `release-1.x` branches = `release-1.34` to `release-1.37` (includes EOL 1.34, **omits active v1.38 on `main`**).
- 4 upstream-supported releases = `main` (`v1.38`) + `release-1.37`, `release-1.36`, `release-1.35`.
- Because graders won't clarify, pick explicitly and justify clearly in README/write-up (after verifying live `git ls-remote` & `hugo.toml`).

### Corpus Sizing & Key Insight
- Modeled from v1.32 anchor (`tasks/` 211 md / 1.66 MB, `reference/` 973 md / 6.00 MB): ~1,500–2,000 files (~11–18 MB raw), ~8,500 chunks/branch → **~34,000 raw chunks across 4 branches** (50k conservative upper bound), ~15,000 unique if 60–80% cross-branch identity.
- Total RAM for 4 raw branches + HNSW (`M=16`) at 1,024 dims: **139.0 MB FP32 / 39.4 MB INT8** (1,536 dims: 205.4 MB FP32; 50k upper bound: 302.1 MB FP32).
- **RAM is NOT the bottleneck**; retrieval correctness (spans, BM25 IDF, tokenization, fusion, version routing) is!

### Chunking Rules by Content Archetype
- Enforce `hugo.toml` `ignoreFiles` (`OWNERS`, `README-*.md`, `node_modules`, `content/en/docs/doc-contributor-tools`).
- **Narrative prose** (`concepts/`, `tasks/`, `tutorials/`, `setup/`): AST split on H2/H3, template HTML comments, `<!--more-->`, `{{< heading >}}`; 250–500 tokens; byte-offset AST mapped to 1-based raw lines; store breadcrumbs in a **separate weighted field** (don't pollute 30–50 token flag chunks!).
- **Feature-gate micro-files** (`feature-gates/*.md`): `_build: list: never, render: false`; lifecycle fields live solely in YAML frontmatter (lines 1–20 of 22). **Atomic 1-file = 1-chunk**, span `(version, file, 1, EOF)`. Serialize `stages[]` into `indexed_text`. Do not expand monolithic tables onto `feature-gates.md`.
- **Glossary micro-files** (`glossary/*.md`): atomic **1-file = 1-chunk**, span `(version, file, 1, EOF)`.
- **Generated component CLI refs**: split per `--flag` or 3–5 adjacent flags ≤400 tokens; inject binary name + section into indexed text.
- **Generated K8s/Config API refs**: split per struct heading + field groups; prepend GVK (`apiVersion`, `kind`) + struct path.
- **Generated `kubectl`/`kubeadm` subcommands**: keep Synopsis + Examples separate from inherited global flag boilerplate.
- **Code samples & tabs**: handle legacy `{{% codenew %}}` → `{{% code_sample %}}`; treat `tab codelang="..."` (no backtick fences!) as atomic fenced code block before AST parsing.
- **Oversized tables**: row-batching with repeated caption/header forces a discontinuous citation-span trade-off.

### Winning Multi-Version Topology
**Hybrid: Offline Content-Addressed Embedding Cache + 4 Isolated Per-Branch Serving Indexes**
- Beats **serving-time dedup** (which only saves ~77.7 MB FP32 at 1024d/34k while causing line-span drift, implicit-version shortcode collision, deprecation-banner loss, and **BM25 IDF inversion**: −11.7% on high-churn terms, +5.2% on static boilerplate).
- Beats **shared 4x index** (which causes +17.0% to +18.9% IDF inflation on single-branch terms, filtered HNSW clique trapping/starvation, duplicate flooding on unversioned queries, and 25%-row deletion tombstones every 4 months).
- Achieves: **~55–65% embedding compute savings**, exact per-branch BM25 IDF/avgdl, 1:1 raw spans, zero version-filter overhead, atomic O(1) rolling release swap.

### Retrieval, Tokenization, Fusion & Reranking
- **SQLite FTS5 traps**:
  1. Unquoted `-` (NOT) and `:` (column filter) crash queries (1,911/1,911 failed in cited test on SQLite 3.54.0). Always tokenize, strip NUL, double-quote terms (`"` → `""`).
  2. Space-separated terms default to implicit `AND` → join quoted terms with `OR` so filler words don't silently kill BM25.
- **Dual lexical indexing**: punctuation-preserving `code_exact` (`- _ . / :`) + English-stemmed `prose_en` (and CamelCase/dot/slash subtoken splitting alongside original token).
- **Fusion**: RRF (`k=60`) discards score magnitudes and can demote an exact BM25 #1 flag match below generic overviews (+35.2% or +92.1% inversion in worked example; Bruch et al. ACM TOIS 2023 favors Convex Combination). Use **TM2C2 Convex Combination** with query-class lexical boosting **and** wide prefetch (`N ≥ 100–200`) or exact dense rescoring over the BM25 union (otherwise 0.0 imputation still demotes BM25-only exact hits!).
- **Cross-encoder reranking** (`BAAI/bge-reranker-v2-m3`, ~568M, 8,192 ctx): ~20–150 ms (T4 GPU) vs ~120–250 ms (20 chunks, CPU INT8 ONNX); watch 512-token truncation & OOD regressions; prepend `[Kubernetes v1.3x]` for version awareness.

### Version Routing Modes
1. **Explicit version** → hard route to that branch index; **never** silently fall back unfiltered (cross-version leak hazard, e.g., cgroup v1 removal in 1.35, containerd 1.7 deferred 1.36→1.37).
2. **Implicit version in query** → extract hard filter & strip version token from BM25, **except** lifecycle/diff queries (`"what changed since 1.35"`) which need `fromVersion` tokens preserved!
3. **Unversioned (default-to-latest)** → cleanest + 1/4 scan; add low-confidence fallback across older branches tagged historical/removed to prevent removed-feature blackout.
4. **Unversioned (fan-out + collapse)** → tie-break by recency (`1.38 > 1.37 > 1.36 > 1.35`); guard against stale-version outranking & file renames.
5. **Cross-version diff / lifecycle** → keep version tokens, **per-branch quota retrieval** (top-K/2 per branch) + boost `feature_gate`.

### Storage Engine Verdict (for ~34k–50k Chunks)
- **Best fit / simplest**: **Immutable read-only SQLite (FTS5 + exact AVX2 SIMD / `sqlite-vec`)** — 100% exact recall in ~1–5 ms per 8.5k branch, zero daemon, atomic `.db` swap per release, seconds to build.
- Avoid DuckDB `vss` persistent HNSW in production (no WAL recovery, ignores `memory_limit`).
- External servers (Qdrant v1.19–1.20+, PG `pgvector` 0.8 + `pg_textsearch`, Weaviate, ES/OpenSearch, Vespa) add operational weight that pays off only past ~500k–10M vectors, with live multi-pod writes, or needing built-in analyzers/joins. (No neutral head-to-head benchmark exists at 34k MD chunks — benchmark directly.)
- 9 concrete empirical checks defined for the cloned branches (topology, scale, shortcodes, external includes, generated-doc enum parity, feature-gate/glossary schema, real overlap/span drift, boilerplate %, raw HTML).

---

## 4. LLM Architecture Shortlist — `deep-research/Grounded QA LLM Architecture Shortlist.pdf` (37 pp)

> **Evidence caveat:** Dec 2026 snapshot; no independent head-to-head benchmark evaluates these models on identical verbatim-quote JSON extraction. Verify live API slugs, pricing, and cache-billing rules before spending.

### Core Theoretical Principle: Verbatim Quote Copying = Suffix-Key Associative Recall
- Passages appear first; query + JSON schema appear at the prompt's end.
- **Jelassi et al. (ICML 2024)**: pure fixed-state SSMs provably fail unbounded suffix-key copying; a 2-layer Transformer copies exponentially long strings via attention-based n-gram matching.
- **TransMLA (NeurIPS 2025)**: MLA exceeds GQA expressive capacity at equal KV-cache budget.
- **Multi-needle recall** (not single-needle) sets the ceiling for multi-chunk RAG.

### Tier 1 — Local 8 GB VRAM Shortlist (RTX 5060 Laptop, `GB207`/`sm_120`)
Usable VRAM ~7.0–7.5 GiB; budget ~0.55 GiB scratchpad (empirical RTX 3070 overhead: 0.62–1.02 GiB) → keep weights + fixed state + KV ≤ **6.45–6.95 GiB**. **Always pull text-only GGUFs (no `mmproj`)** and pin **`-np 1`** in `llama-server` (defaults to `-np 4`; spilling 4 layers cuts decode ~70%).

| Model (Apache 2.0) | Attention / KV | Text-Only Q4 Size | Realistic Ctx (FP16 / Q8_0 KV) | Key Grounding & JSON Risks |
|---|---|---|---|---|
| **Qwen3.5-9B** | 3:1 (24 Gated DeltaNet + 8 Full GQA), 50 MiB state | 5.29 GiB (`Q4_K_M`) / 5.59 GiB (`UD-Q4_K_XL`) | 35–51K / 66–97K (`Q4_K_M`) | Thinking burns huge tokens; `temp=0` loops; `enable_thinking=false` hurts quality; vLLM #38696 XGrammar whitespace runaway; Q4 syntax sensitivity → prefer `UD-Q4_K_XL` ≤26K. |
| **Ministral-3-8B-Instruct-2512** | 100% Full GQA (34 layers), 0 state | 4.84 GiB (`Q4_K_M`) | 12–15K / 22–29K | Gold standard for exact copying (no hybrid blind spots); cliff past ~15K FP16 → use `Q8_0` KV (avoid `Q4_0` KV); non-thinking control. |
| **Gemma-4-E4B-it** | 5:1 SWA (w=512) + 4 active global + 18 shared KV | 4.80 GiB (QAT Q4_0) / 4.27 GiB | 104–128K / 128K | **25.4% MRCR v2 8-needle 128K**; NuMind 0.538 vs 0.651; thinking leaks JSON into `reasoning_content`; `clean_up_tokenization_spaces` unset can strip spaces before punctuation! |

### Tier 2 — Production 1M/mo Shortlist (Single-GPU Sparse MoEs, 3.0–3.8B Active)
All 3 fit on 1× H100 80GB (or L40S 48GB) in FP8, cut per-token KV **4.8×–12.8×** vs dense 32B GQA (`Qwen3-32B` holds only 36@8K / 9@32K on H100).

| Model | License & Active | Attention / KV (FP8) | H100 80G Concurrency (@8K/@32K) | Dec 2026 API Price (In/Cached/Out per 1M) | Key Serving Traps |
|---|---|---|---|---|---|
| **Gemma-4-26B-A4B-it** | Apache 2.0, 25.2B / 3.8B | 5:1 SWA (w=1024) + 5 global `k_eq_v`, 10.0 KiB/tok + 100 MiB | 244 / 104 | DeepInfra `$0.07/$0.07/$0.34` (no cache discount!) | TP ≤ 2; `--max-num-batched-tokens` default wastes SWA RAM; `--kv-cache-dtype-skip-layers sliding_window`; 44.1% MRCR v2 8-needle 128K; Vertex MaaS prefers `json_object`. |
| **Qwen3.6-35B-A3B** | Apache 2.0, 35B / 3.0B | 3:1 GDN + 10 Full GQA, 10.0 KiB/tok + 62.5 MiB (125 align) | 244 / 91 (169 / 78 align-APC) | Inference.net `$0.10/$0.045/$0.88`; DeepInfra `$0.10/$0.10/$0.95` | **Experimental prefix caching** (`--mamba-cache-mode align` doubles state, −31% 8K conc.); XGrammar whitespace runaway; Hopper FA3 head_dim=256 prefill overhead. |
| **GLM-4.7-Flash** | MIT, 31.2B / 3.0–3.6B | 47 layers **100% Pure MLA**, 26.4 KiB/tok, 0 state | 185 / 46 | DeepInfra **`$0.06/$0.01/$0.40` (83% cache discount!)** | No first-party FP8 (verify `scoring_func: "sigmoid"`); MHA fallback inflates KV **18×**; mismatched flags `--reasoning-parser glm45 --tool-call-parser glm47`; validate calibrated FP8 KV; decode slows past 32–64K. |

### 1M Queries/Month Economics (Serverless vs Dedicated GPU)
- 4K in / 400 out at 1M q/mo = 4.0B in + 0.4B out = **0.39 QPS avg** (1,543 in tok/s, 154.3 out tok/s; 15× burst = 2,315 out tok/s → **3–6% avg H100 utilization**).
- **Serverless API (50% cache hit)**: **$300/mo** (GLM-4.7-Flash), **$416/mo** (Gemma-4-26B-A4B), **$642/mo** (Qwen3.6-35B-A3B); heavy 12K/600 = **$660–$1,398/mo**.
- **Dedicated 24/7 GPU (before 2× HA)**: RunPod L40S **$796/mo** (median $1,197/mo), RTX PRO 6000 **$1,314/mo**, H100 **$2,161–$2,913/mo** (AWS $5,022/mo).
- **Break-even**: **1.9M–4.0M q/mo** (1× L40S) or **5.2M–9.7M q/mo** (1× H100). Serverless wins decisively at 1M/mo unless residency/tail-latency forces self-hosting!

### Excluded Contenders (Key Reasons)
- `gpt-oss-120b`: always-on reasoning + Harmony format breaks `json_schema` (vLLM #23120).
- `Qwen4-35B-A3B` (Dec 2026): nightly vLLM 0.36 + open bug #208 rewriting `/YYYY/MM/DD/` → `/YYYY-MM-DD/`.
- `DeepSeek-V4.1-Flash-1214`: 510 GB (~4× H200), API-only escalation ($546/mo off-peak, $1,092/mo peak).
- `GLM-5.3-Flash`: ~306 GiB FP8, slow API (48.7 tok/s, 1.52s TTFT).
- `Nemotron-3-Nano-30B-A3B`: only 6/52 (11.5%) full-attention layers + NVIDIA Open Model License.

### Quantization & Pre-Flight Rules
- Weights: keep router, shared expert, embeddings, norms, `lm_head` in BF16/FP16; FP8-dynamic retains ~99–100% IFEval.
- KV cache: `FP8` / `Q8_0` safe on GQA/GDN (with Hopper FA3 two-level accum fix); **avoid `Q4_0` KV** for exact spans (keep K=`Q8_0` min); A/B validate MLA FP8 KV.
- Pin exact Hugging Face commit SHAs (Gemma 4 was refreshed in-place July 16, 2026).
- Smoke-test 50–100 canary `json_schema` calls for whitespace runaways, `reasoning_content` leakage, and pre-punctuation space stripping.

---

## 5. Evaluation Methodology — `deep-research/Grounded Kubernetes QA Evaluation Methodology.pdf` (87 pp)

> **Pragmatic note:** The spec is enterprise-grade (`N=600`, `m=200` dual-rated calibration per model, 78-column CSV). Even over a full week, remember solo-grader + `<$30` budget constraints — adopt every invariant and statistical trap cleanly, and right-size sample counts explicitly when planning. Also note the `verification_surface` tension: candidate brief checks quotes against `kubernetes/website` release branches, so `raw_git_blob` is the safer surface (whereas Doc 5's fixture row shows `hugo_expanded_markdown`).

### Five-Layer Orthogonal Metrics (No Composite Gate Scores)
| Layer | Key Metrics | What It Catches |
|---|---|---|
| **L1 Deterministic Schema & Quotes** | `SchemaValid_ans` (incl. `finish_reason` != length/refusal + JSON Schema 2020-12), `EffectiveStructQual`, `QuoteExact_raw`, `QuoteExact_norm` (**lossless only**: NFC, `\r\n→\n`, collapse prose wrap outside fences; preserve case, punctuation, `--`, YAML indent, numerals), `CrossBranchLeakRate` | Truncation, thinking exhaustion, backend-dropped schema rules, paraphrasing, ellipsis splicing, cross-branch bleed |
| **L2 Retrieval & Context Hygiene** | `DocRecall@k`, `MRR`, `CtxRecall_claim`, `VersionPurity@k` (version mixing drove 25% of naive RAG errors in VersionRAG), `CtxPrec`, `OracleSynthGap` | Missing transcluded YAML/feature-gates, version contamination, generator synthesis drop |
| **L3 Claim Entailment & Citation** | Claimify 4-stage → `ClaimCov`, `ClaimVerb`, `CiteRecall_strict/lenient`, `CitePrec` (ALCE), **`StrictFaith_ans`** (binary primary gate), `ContradictionRate_ans`, `ParamLeak` | Uncited claims, citation stuffing, right-doc-wrong-quote, pretraining leakage, single-claim hallucinations |
| **L4 Completeness & Slots** | `AnsRecall_gold` (abstentions = 0 on answerables), **`SlotEM`** (exact regex/YAML AST), `DiffCompleteness` (`ADDED|DEFAULT_FLIP|DEPRECATED|REMOVED|RENAMED` + both-branch quotes) | Extractive shortcuts, INT4 flag/YAML corruption, half-answered diffs |
| **L5 Selective Abstention** | `AbstentionRecall` (Slice D), `FRR`, `F1_abs` (1:1 prevalence-normalized), `RefusalCategoryAcc` (`NOT_IN_BRANCH|VERSION_AMBIGUOUS|FALSE_PREMISE|INSUFFICIENT_GRANULARITY|CONTRADICTORY_EVIDENCE`) | Confident hallucinations on unanswerables, over-refusal gaming (`Coverage` always paired with `StrictFaith_ans | abstain=0`) |

### Why Naive Eval Metrics Lie
- **Claim-level dilution**: 400 answers × 5 claims with 40 bad answers (1 bad claim each) → 98.0% claim precision vs **90.0% `StrictFaith_ans`** (doubling verbosity to 10 claims inflates claim precision to 99.0% with zero fix!).
- **ALCE extractive shortcut**: copying first 2 sentences hits **98.7% citation recall & precision** while EM crashes 40.4% → **18.9%**.
- **Quote validity ≠ entailment**: verbatim quote matches alone overstate semantic support drastically.
- **20-item audit math**: 0 observed defects in 20 items still allows a **13.9% one-sided 95% upper defect bound** (proving `<5%` requires **59 clean items**). Use the 20-item audit as a **defect screen**, not a low-error certificate!
- **`McNemar p > 0.05` ≠ "not worse"**: use one-sided **paired non-inferiority** (`Nam 1997 RMLE` or paired cluster bootstrap, `B=10,000`). At 8% discordance (α=0.05, 80% power, DEFF=1.5): 5.0 pp margin needs ~297 clustered queries; 3.0 pp needs ~825; 2.0 pp needs ~1,855.

### 7-Stage Deterministic-First Failure Waterfall
1. `SYS_*` (truncation checked **before** JSON parse; errors never coerced to 0) → 2. `CAC_*` (semantic false hits, stale SHA) → 3. `SCH_*` (parse, schema, abstain contract) → 4. `QTE_*` (missing file, OOB span, cross-branch leak, shortcode mismatch, ellipsis splice, paraphrase drift, fabricated) → 5. `RET_*` (version conflation, missed transclusion, zero/partial recall) → 6. `ABS_*` (missed/false/wrong-category refusal) → 7. `GEN_*` (contradiction, version mixing, unsupported, parametric leak, right-doc-wrong-quote, partial overclaim, incomplete omission).

### Frozen Test Set Design (3 Splits, 5 Slices)
- Pin exact Git commit SHAs; diff using **exact AST/token diffs** (0.99 fuzzy overlap hides single-token `false→true` / `Alpha→Beta` flips!).
- Cluster control: cap **≤3 items per `doc_cluster_id`** (ignoring clustering shrinks naive SEs by >3×, Miller 2024).
- Splits: `core_frozen` (N=600), `unseen_holdout` (N=160, disjoint `doc_cluster_id`), `cache_trap_replay` (N=80 paired).
- Slices: **A** (25%) single-branch changed facts; **B** (20%) cross-version deprecations/removals/diffs (50% explicit, 50% implicit dual-branch); **C** (20%) exact CLI flags (40%), YAML fields (40%), Hugo shortcodes (20%); **D** (20%) RefusalBench unanswerables/false premises + answerable twins; **E** E1 unseen (160) + E2 minimal-edit cache traps (40 pairs, cosine 0.85–0.97: version/entity/polarity swap) + E3 valid paraphrases (90). (Verify all K8s examples live against cloned repo.)

### Dual-Regime Execution (Anti-Cache-Inflation)
- **`cold_nocache`**: flush L1/L2 + retrieval cache; disable prefix cache (or 16-char nonce); measures true cold p95 & cost.
- **`warm_replay`**: fixed timestamped stream with E2 traps + E3 paraphrases; **rescore every cache hit** against incoming query's gold; meter uncached/cache-write/cache-read/output tokens separately.

### Judge Calibration, `ΔJ` Trap, & Stratified 20-Item Audit
- **Judge isolation**: strictly different model family (Panickssery 2024: GPT-4 self-recognizes 73.5%; RefusalBench self-eval bias up to +25.8 pp), paired with cross-encoder NLI (`DeBERTa-v3 NLI` / `TRUE` / `HHEM-2.1-Open`), evidence-only prompt, plus 3 probes (repeatability ≤3%, verbosity ≤5 pp, position-swap ≤20%).
- **Rogan-Gladen + Lang-Reiczigel CI**: corrects imperfect `q1, q0` with uncertainty propagation (`+2` pseudo-counts prevents collapse).
- **`ΔJ` trap (Fiedler 2026)**: reusing Part 1's calibration on Part 2 causes `1/J`-amplified bias when `ΔJ = J_B - J_A ≠ 0` (can manufacture −6.46 pp phantom drop OR hide real −5.00 pp drop as +1.05 pp win!).
- **Agreement quadruple**: always report `q1`, `q0`, Cohen's `κ` (or Krippendorff's `α`), and Gwet's `AC1` (escapes both Kappa Paradox and AC1 blindness).
- **20-item stratified audit** (priority 1→5): S2 disagreement (`n=4`), S5 quote/shortcode/cache edge (`n=3`), S4 abstention (`n=3`), S3 diff (`n=4`), S1 apparent-pass control (`n=6`). Horvitz-Thompson estimator nearly doubles defect yield (`1.97×`: 2.77 vs 1.41 in illustrative N=400). Escalate on ≥1 critical S1 defect (→60-item S1 audit), ≥2 judge FPs, or ≥2 defects in one stratum.
- **Append-only logs**: `eval_dataset.jsonl`, `run_records.jsonl` (OTel `gen_ai.*`), `human_audit.jsonl`, `experiments.csv` (78 cols; keep NULL on aborted/errored runs — never coerce to 0; row SHA-256).

---

## 6. TurboQuant Systems Engineering Audit — `deep-research/TurboQuant Systems Engineering Audit.pdf` (32 pp)

### Executive Verdict (Dec 2026)
- Google's Mar 2026 blog claim ("6× smaller, 8× faster, zero accuracy loss") does **not** hold in production serving.
- **FP8 KV cache (`--kv-cache-dtype fp8`) remains the default**: 2.0× capacity, 100–103% BF16 offline throughput, 2× faster burst TPOT, **~1.3 s burst p99 TTFT vs ~17 s BF16** (on H100).
- **TurboQuant 4bit-nc** yields **2.2×–3.5×** effective capacity (36L dense, skip 4 boundary layers; 2.4×–3.7× on 48–80L), at **0.66×–0.80× BF16 throughput on H100** (**0.51×–0.65× on A100**) because non-Tensor-Core bit-unpacking + LUT gathers + FP32 norm scaling execute outside FlashAttention. Only wins end-to-end when FP8 exhausts VRAM and triggers prefix-cache thrashing ("Amnesia Tax") **with** custom kernels (e.g., AMD MI355X FlyDSL: cache hit 5.3%→67.7%, P50 TTFT 13.9s→0.89s).
- **Evidence gap**: no independent public benchmark reports **p95 latency** for TurboQuant vs FP8.

### Six Paper-vs-Production Divergences
1. Dense random orthogonal `Π` (`O(d²)`) → **FWHT** (`O(d log d)` butterfly + random signs).
2. **1-bit QJL Stage-2 DROPPED** across vLLM, TRT-LLM, Qdrant, AMD ROCm, and llama.cpp forks (amplifies softmax variance: +6.5% vs +1.1% PPL on GPT-2; compounds across round-trips). Replaced by norm renormalization (`_nc`) or RaBitQ/EDEN renorm.
3. Symmetric K/V → **asymmetric** (keys carry 50×–1,000×+ larger norms: Qwen2.5-7B 106×, Qwen2.5-0.5B 1,274×).
4. Outlier-channel splitting → dropped online (breaks coalesced 128-bit loads); cold offload only.
5. Uniform all-layer quant → **first 2 + last 2 layers pinned BF16** (skipping collapses Qwen2.5-7B GSM8K 80.2% → 0.0%).
6. Scalar indices → SoA Pair-LUTs / block size 32.

### Academic Critiques & Engine Reality
- **DRIVE/EDEN priority (`arXiv:2604.18555`)**: `TurboQuant_mse` is a degenerate case of EDEN (`S=1`); single-pass unbiased EDEN has 2.75× lower variance than QJL (0.57 vs 1.57), beating `TurboQuant_prod` by >1 bit.
- **RaBitQ rebuttal (`arXiv:2604.19528`)**: TQ paper compared single-core Python RaBitQ vs A100 GPU TQ; under symmetric hardware RaBitQ beat TQ in ANN recall; FAISS (#5170) & Milvus prefer `IVF_RABITQ`.
- **Engine matrix**:
  - `vLLM`: upstream (`k8v4`, `4bit_nc`, `k3v4_nc`, `3bit_nc`), isolated Triton backend; **0 boundary skips on hybrids**, **MLA unsupported**, `k8v4` broken on A100 sm80 (91%→3.5% GSM8K), MTP/ngram spec-decode silently corrupts hybrids (#40831/#53180), FA-2 crashes on `head_dim=512` (Gemma 4 global).
  - `TRT-LLM`: **cold-offload only** (0 live GPU VRAM savings; supports MLA 256+256+64).
  - `llama.cpp`: **REJECTED** PR #21089; merged **Hadamard rotation only** (#21038; silently skipped if `head_dim % 64 != 0`). Mainline `q4_0 + Hadamard` matched `turbo4` tail precision (89.84% vs 89.13%) at **21% faster prefill**!
  - `Ollama`/`LM Studio`: **not supported** (PR #15505 closed). `SGLang`: unmerged. PyPI `turboquant 0.2.0`: **1.56× memory-doubling bug**.
  - `Qdrant v1.18+`: production hybrid **TQ + RaBitQ renorm + P-Square (no QJL)** → 0.952–0.973 Recall@10 at 4-bit (8× vs FP32, +22.7 pts vs QJL on anisotropic data).

### Relevance to Our Grounded K8s QA Workload: **SKIP**
- **Short/medium-context API (≤16K)**: FP8 beats TQ decisively.
- **Local 8 GB (`llama.cpp`)**: mainline `-ctk q5_0/q4_0 + -fa on` already has Hadamard rotation.
- **Hybrid/SWA/MLA shortlist (`Qwen3.5/3.6`, `Gemma 4`, `GLM-4.7-Flash`)**: diluted savings (25% layers on Qwen3.5-35B), zero hybrid boundary skips, MLA unsupported, Gemma 4 `head_dim=512` crash, silent spec-decode bugs.
- **Multi-key verbatim recall**: 3-bit keys drop 128K multi-key retrieval **68%→33%** (Llama-3.1-8B) and **84%→22%** (GLM-4.6V-Flash) while single-needle NIAH stays ≥97%! 2-bit collapses JSON/tool calling (41.47% tail precision).
- **Pre-RoPE `k_proj.bias` landmine (`arXiv:2612.19709`, PRO-KV)**: check `layers.0.self_attn.k_proj.bias` before quantizing KV on any model!

---

## 7. PolarQuant (Primary Paper) — `arxiv-research/PolarQuant...pdf` (arXiv:2502.02617v1, 22 pp)
- **Mechanism**: Random rotation preconditioning → recursive 2D polar coordinate transform (`L=4` levels in practice) → quantize angles via analytically derived density (`sin^(2^(ℓ-1)-1)(2ψ)` concentrating at `π/4`, no per-block min/max/scale/zero-point).
- **Bit accounting**: 16-coord block = 1 FP16 radius + 8×4b (L1 `[0,2π)`) + (4+2+1)×2b (L2–L4 `[0,π/2]`) = `62 bits / 16 = 3.875 bits/coord` (~4.13× vs FP16).
- **Primary caveats**:
  - Theory assumes i.i.d. Gaussian projection, implementation uses orthogonal rotation `P` (breaks exact coordinate independence).
  - Evaluation kept **decode-stage KV tokens in FP16** and tested only single-needle NIAH + LongBench-V1 on `Llama-3.1-8B-Instruct` (no multi-key/reasoning/JSON extraction tests).
  - **Runtime (16K prefill / 1K decode, RTX A6000)**: slower than FP16 Exact (2.934s / 38.374s) — online codebook **11.633s / 44.448s** (3.96× prefill slowdown!), offline codebook **3.364s / 44.097s** (+15% slower decode).
- **Relation to TurboQuant**: TurboQuant does **not** actually use PolarQuant's recursive polar transform or trig arithmetic (Google's blog casually misattributed it).

---

## 8. QJL (Primary Paper) — `arxiv-research/QJL...pdf` (arXiv:2406.03482v2, 13 pp)
- **Mechanism**: Random Gaussian sketch `S` (QR-orthogonalized in practice) → 1-bit sign sketch `sign(Sk)` + scalar norm `||k||_2`, **asymmetric** against unquantized `Sq`: `Prod_QJL(q,k) = (√(π/2)/m) ||k||_2 ⟨Sq, sign(Sk)⟩`. Unbiased inner product (quantizing both gives biased `cos(θ)`).
- **Overall KV bit-width**: Title says 1-bit, actual KV evaluation uses **3 bits/FPN** (~5× reduction) because outlier channels get a separate higher-bit QJL sketch and V uses per-token integer quant.
- **Primary caveats**:
  - Softmax bound (Thm 3.6) scales as `m ≥ 2r² ε⁻² log n` → explodes when key norms `r` are huge (e.g., Qwen2.5-7B `k_proj.bias` outliers!). Contrast: QJL Fig. 2 saw few Layer-0 outliers on Llama-2, whereas PRO-KV (2026) found severe Layer-0 offsets on Qwen2/2.5.
  - Timing benchmark (Fig. 3) measures a **single attention layer** only, not end-to-end LLM latency.
  - Tested only on `longchat-7b-v1.5-32k` LongBench QA + short LM-eval tasks; production engines **dropped** QJL in favor of norm renormalization (variance amplification through softmax).

---

## 9. TurboQuant (Primary Paper) — `arxiv-research/TurboQuant...pdf` (arXiv:2504.19874v1, 25 pp)
- **Mechanism (completely drops PolarQuant's polar transform)**:
  - **`TurboQuant_mse` (Alg 1)**: random orthogonal rotation `Π` → coords follow scaled Beta → `N(0, 1/d)` → 1D Lloyd-Max scalar codebook (`D_mse ≤ (√(3π)/2) 4^-b ≈ 2.72·4^-b`, within ~2.7× of Shannon lower bound `4^-b`).
  - **`TurboQuant_prod` (Alg 2)**: `(b−1)`-bit `TurboQuant_mse` + 1-bit QJL on residual `r` with stored norm `||r||_2` → unbiased inner product (`D_prod ≤ (√(3π²)/2)(||y||²/d) 4^-b`). Fixes MSE's `2/π` shrinkage bias at 1 bit.
  - Quantizes streaming decode tokens (unlike KIVI/PolarQuant); achieves 2.5/3.5-bit via outlier/regular channel split.
- **Primary-source quirks verified directly in PDF**:
  - Sec 4.3 (p. 18) arithmetic slip: `(32×3 + 96×2)/128 = 2.5` (actually `2.25` without the two 16-bit norms).
  - p. 12 omits factor `d` in `E[||r||] = √C(f_X, b−1)`.
  - p. 20 explicitly runs RaBitQ on CPU vs TurboQuant on A100 GPU (597–3957s vs 0.0007–0.0021s).
  - No end-to-end KV-cache serving latency/throughput benchmark exists in the paper; only single-needle NIAH (0.997) + LongBench-E (3.5-bit: 50.06 vs 50.06) + NNS.

---

## 10. Qdrant v1.21.0 Storage & Retrieval — `deep-research/Qdrant v1.21.0 Storage and Retrieval.pdf` (31 pp)

> Matches the exact **Qdrant `1.21.0`** version running locally in Docker (released Dec 21, 2026).

### Recommended Architecture
- **4 isolated single-shard collections**: `k8s_v1_35` .. `k8s_v1_38` (or **1 collection + 4 custom shard keys** via `shard_key_selector` if single-RPC cross-branch diffs are needed).
  - Avoid 1 shared collection + `is_tenant: true` filter for 4 branches: causes **+9.81% to +17.49% BM25 IDF skew** on version-specific APIs/flags unless every query passes `params.idf`, triggers collection-wide vacuum on EOL deletes, and v1.21.0's **`require_tenant_filter: true`** only blocks unscoped filter reads — it leaves `match.any`, `retrieve` by ID, `delete`, `set_payload`, and `upsert` **unchecked**!
- **Named vectors** (never unnamed; `create_vector_name` allows in-place migrations):
  - `dense`: `Cosine`, **`datatype: "turbo8"`** (or `"turbo16"`), **`memory: "cached"`** — no secondary quantization needed! (At 72k chunks / 1,024d / m=16 / 3.5 KB payload w/ 1.2× headroom: `turbo8` = **381.5 MB RAM / 669.9 MB disk**, `turbo16` = 465.8 MB / 754.2 MB, `float32` = 634.6 MB / 923.0 MB. Secondary quant + cold originals saves only ~42 MB RAM while adding ~295 MB disk and risking **130× rescoring spikes**: 0.3 ms → 39.1 ms on disk eviction.)
  - Optional later upgrades: `colbert` (`turbo4`, `m: 0`, cold, `MAX_SIM`) or `splade` (`max_sparse_dims: 128`, omit `Modifier.IDF`).
- **Dual payload schema & indexes (create ALL indexes BEFORE ingesting)**:
  - `raw_text`: **unindexed**, `memory: cold` (untouched quote surface — never mutate or index!). *Tension to remember:* Doc 10 suggests Hugo-expanded body here, while Candidate Brief checks quotes against `kubernetes/website` release branches → keep raw Git bytes for exact `.md` substring checks!
  - `indexed_text`: `text`, **`tokenizer: "code"`**, **`scoring: {type: "bm25"}`**, **`phrase_matching: true`**, **`enable_hnsw: false`**, no stemmer/stopwords, pinned.
  - `extracted_identifiers`: `keyword` array (`enable_hnsw: false` if filter-only) — catches `--flags` and `certificates.k8s.io/v1beta1` because both `code` and `word` split on `-`!
  - `doc_path`, `canonical_url`: `keyword` with `prefix: true`.
  - `aliases`: `keyword` array (`enable_hnsw: false`) for moved URLs.
  - `feature_stages`: array of objects + v1.20 **per-element nested payload index** (`nested: "feature_stages"`, 7×–38× faster).
  - `commit_sha`, `content_sha256`, `prev_chunk_id`, `next_chunk_id`, `source_line_start`, `source_line_end`: cold metadata (`prev`/`next` lets verifier stitch cross-chunk quotes).
  - `strict_mode_config: { enabled: true, unindexed_filtering_retrieve: false }`.
- **Deterministic point IDs**: `uuid5(NS, f"{branch}|{rel_path}|{section_anchor}|{chunk_ordinal}")`. When re-ingesting an edited doc that shrank, delete stale points matching `doc_path` (or `commit_sha != target_sha`) so tail chunks don't orphan.

### Key Qdrant v1.21.0 Gotchas & Features
1. **`enable_hnsw: false` is mandatory in v1.21.0** on `indexed_text` and auxiliary keyword indexes — even with `m: 0`, Qdrant may still build a main HNSW graph if a full-text or multi-valued payload index exists!
2. **PiPNN (`indexing_algorithm: "auto"`)** only triggers at **≥30,000 points/segment** from scratch → sub-30k per-branch collections fall back to classic HNSW controlled by `indexing_effort` (use `"high"` = `ef_construct: 200`).
3. **Memory tiers (`pinned`, `cached`, `cold`)** replace deprecated `on_disk`/`always_ram`/`on_disk_payload`. Dense vectors & payloads reject `pinned`. Avoid `hnsw_config.inline_storage: true` when HNSW is in RAM. Enable `storage.performance.io_uring: auto` on Linux.
4. **Filter trap (issue #11259)**: `match.any`/`match.except` on a `text` index do **not** tokenize (exact whole-string equality). Use `match.text`/`match.text_any`/`match.phrase` on text fields and `match.value`/`match.any` on keyword fields.
5. **Never mutate `indexed_text` via `set_payload`** without re-upserting its dense vector (silent BM25/dense divergence!).
6. **BM25 tuning per query**: `k` (default 1.2), `b` (default 0.75 — lower to `0.4–0.5` on long CLI/API flag tables). Always pass `tokenizer` explicitly over gRPC.
7. **Universal Query API** (legacy `/search`, `/recommend`, `/discover` removed in v1.19.0):
   - Use **`with_prefetch_scores: true`** (PR #11876) as a direct **abstention/fallback trigger** (e.g., high dense score + `None` on BM25 & `extracted_identifiers` for a query naming a CLI flag!).
   - Benchmark tuned **RRF (`k=2–5`)** vs **weighted DBSF** (PR #11760, unclipped `μ ± 3σ` preserves rare-identifier BM25 spikes).
   - Never put dense `score_threshold` on root RRF/DBSF; prefetch `limit >= root.limit + root.offset`; prefetch `limit=100–200` per leg captures most recall ceiling.
   - `full_scan_threshold_kb` (10,000 KB) gives exact SIMD scan automatically under 2,500 FP32 / 5,000 `turbo16` / 10,000 `turbo8` vectors!
8. **Write/upgrade guards**: rejects `NaN`/`±Inf`; nesting caps 100 (payload) / 64 (prefetch); v1.21.0 collections only roll back to **≥ v1.20.2**; `qdrant-client v1.21` drops Python 3.10 & `orjson` extra (`CVE-2026-111182`). Use `prefer_grpc=True` for fast ingestion; disable HNSW (`indexing_threshold: 0`) during bulk load into staging, then restore `10000` (KB) before alias swap.

---

## 11. Qdrant Docs RAG Empirical Findings — `deep-research/Qdrant Docs RAG Empirical Findings.pdf` (33 pp)

### Direct Connections to Our Live Setup
- **`indexed_vectors=0` explained:** `turbo8` raises Qdrant's default `10,000 KB` `indexing_threshold` 4× (e.g., 1,667 → 6,667 pts/seg at 1536d), leaving 8-segment K8s collections on **exact SIMD full scan (100% recall)**.
- **Public evidence gap we already filled:** PDF notes no public audit quantifies exact dedup across K8s `v1.35..v1.38` — we measured **`51,501 total → 19,013 unique (63.1% dedup savings)`** after stripping `[v1.3x]` from `indexed_text`.

### Key Empirical Findings & Numbers
- **Chunking & Verbatim Fidelity:**
  - Raw HTML is **37× bigger** than Markdown (Spider Cloud Nov 2026, 60 K8s concept pages: 7.43M vs 202K tokens).
  - *Fidelity Before Structure* (`arXiv:2601.00821`): verbatim chunks beat LLM summaries by **+15.9pp LoCoMo**, **+22.0pp LongMemEval-S**, **77pp exact-match gap (91% vs 14%)**, at lower cost/correct answer.
  - **Breadcrumb pitfall (`xberg#1393`):** prepending identical headings hurts sibling BM25 precision inside long flag tables (`kube-apiserver.md`) and breaks offsets if mutating `raw_text`. Keep `raw_text` untouched; A/B test breadcrumbs on BM25.
- **Fusion & Reranking:**
  - **Qdrant default `RRF k=2` flips #1 on 42.1% of queries** vs `k=61` and produces **12.5% score ties** (vs 2.8% at `k=61`, **0% under `DBSF`**). Always benchmark `RRF k=2 / 10 / 61` vs **weighted `DBSF`**.
  - Hybrid RRF isn't unconditionally better (DocInsights 208 configs, *The Fusion Tax* `arXiv:2610.30612`), and **HyDE hurts** numeric/flag QA (fabricates plausible wrong values).
  - Reranking was the **only component with zero domain sign reversals** in DocInsights (`+5.74` to `+8.76pp`); `jina-reranker-v2` (1,024-tok code-trained) beat tuned fusion **+0.135 nDCG@10** on CodeSearchNet. Watch 512-tok truncation (`bge-reranker-base`, `MiniLM-L-6`) and concurrency (`ColBERT 23 ms p50 @ 40 QPS` vs cross-encoder `p99.9 > 21s`).
- **Multi-Version Isolation:**
  - *Fiscal-FR-Bench* (2026): static current-version RAG scored **2.7%** strict accuracy vs **98.3%** versioned; *TrustRAG* (EMNLP 2026) kept **6.25%** stale-citation rate even with permission-aware prompts → **version gating must be deterministic & pre-generative**.
  - `veristamp.in` (457K docs): per-tenant IDF changed **#1 on ~20%** of filtered queries.
  - ScaleOps `v1.38.0-rc.0` audit flagged **30 feature gates removed in v1.38** (verify live against our cloned branches!).
- **Verification, Local NLI & Eval Power:**
  - Unverified citations fail **17%–>60%** across commercial/frontier tools; **OWASP AISVS** monotonicity missed `optional/beta → required/stable` inflation 32.8–36.4% (token/entity) and 47.2% (LLM judges).
  - **Hard semantic-invariant guards** (numbers, versions, booleans, negations, modals `must/should/may`, identifiers) catch >95%-similar flips that RapidFuzz misses.
  - **Anthropic Citations API** returns **HTTP 400** with JSON structured outputs (`output_config.format`).
  - **Local Dual NLI Ensemble** (`rag-rack`: `HHEM-2.1-open` + `MiniCheck-Flan-T5-Large`, sentence min-agg) = **0.844 AUROC / 0.706 F1** on RAGTruth, **matching Claude Sonnet 4.6 Judge (0.846 / 0.707)** at **$0 API cost**!
  - **Base-rate collapse:** Haiku 4.5 F1 dropped **0.66 → 0.14** out-of-sample when train/test base rates shifted.
  - **Eval query-set power (95% CI on nDCG@10):** `±0.047` (25 q), `±0.035` (50 q), **`±0.025` (100 q)**, **`±0.018` (200 q)**, `±0.015` (300 q) → need **≥100–200 queries** to detect real 0.012–0.038 fusion gains!
  - **External K8s benchmark noted:** `evgenypal/k8s-docs-rag-bench` (`arXiv:2605.28222`, 5,144 pairs).

---

## 12. Cross-Document Synthesis & Key Tensions (Study Summary — No Plan Yet)

### How All 9 Documents Fit Together
1. **Contract & Rubric (Doc 1 — Candidate Brief):** Exact quotes verified against `kubernetes/website` release branches; `./ask "question"` JSON; at 1M q/mo hit **≤20% cost**, **≤50% p95 latency**, **not worse quality**, try **≥1 open-weights model**, spend **<$30 total**, deliver un-squashed Git history, experiment log (with failures), 20 hand-graded answers, ≤2-page write-up.
2. **Corpus & Grounding Integrity (Docs 2 & 3):** Fetch `content/en/docs` + `content/en/examples` via blobless sparse clone; keep `raw_text` immutable; treat `feature-gates/*.md` and `glossary/*.md` as 1-file = 1-chunk; separate generated API/CLI boilerplate; use **offline content-addressed embedding cache + 4 isolated per-branch SQLite indexes** (exact per-branch BM25 IDF, 1:1 spans, ~1–5 ms exact SIMD vector scan at ~8.5k chunks/branch, 100% recall, zero daemon); fix FTS5 quoting/OR-joining + dual `code_exact`/`prose_en` indexing + TM2C2 Convex Combination (with union dense rescoring, avoiding RRF attenuation) + strict version routing.
3. **Model & Serving Economics (Doc 4):** Verbatim quote copying = exact suffix-key associative recall (Jelassi 2024). Local 8 GB tier: `Qwen3.5-9B`, `Ministral-3-8B-Instruct-2512`, `Gemma-4-E4B-it` (text-only GGUF, `-np 1`, avoid `Q4_0` KV). Prod 1M/mo = only **0.39 QPS avg**: serverless MoEs (`GLM-4.7-Flash`, `Gemma-4-26B-A4B`, `Qwen3.6-35B-A3B`) cost **$300–$642/mo**, beating 24/7 L40S/H100 rentals by **1.2×–9.7×** (GPU break-even at 1.9M–9.7M q/mo!).
4. **Evaluation & Statistical Rigor (Doc 5):** 5 orthogonal metric layers (L1 deterministic schema/quotes → L5 abstention), `StrictFaith_ans` instead of claim averaging, `SlotEM` for INT4 corruption, 7-stage deterministic-first failure waterfall, 5 slices incl. E2 cache traps, `cold_nocache` vs `warm_replay`, isolated cross-family judge + `ΔJ` model-specific calibration + Rogan-Gladen/Lang-Reiczigel CIs, 20-item stratified audit (recognizing its **13.9% UCB** limit), paired non-inferiority (`Nam RMLE` / cluster bootstrap) instead of `McNemar p>0.05`.
5. **KV-Cache Quantization Deep Dive (Docs 6–9):** PolarQuant, QJL, and TurboQuant form the theoretical lineage behind Google's Mar 2026 hype — yet primary papers + Dec 2026 audit agree **skip them** for this workload (FP8 KV / mainline `llama.cpp` Hadamard `q4_0`/`q5_0` win decisively on throughput, latency, maturity, and multi-key verbatim recall; 3-bit keys collapse multi-key retrieval up to −62 pts while NIAH stays ≥97%).

### Unresolved Tensions & Items Requiring Live Verification
1. **Branch set ambiguity:** `main` (`v1.38`) + `release-1.37/1.36/1.35` (4 supported) vs literal `release-1.34..1.37` (includes EOL 1.34, omits 1.38). Verify `git ls-remote` + `hugo.toml` live.
2. **Verification surface:** Brief implies checking against `kubernetes/website` release branches (`raw_git_blob`), whereas Doc 5's fixture CSV used `hugo_expanded_markdown`. Must lock one surface explicitly and consistently.
3. **All Dec 2026 snapshot numbers:** K8s versions, exact cross-branch churn, API slugs/pricing/cache billing rules, and local machine specs (`nvidia-smi`, RAM, disk) remain unverified until measured directly.
4. **Enterprise spec vs solo/<$30 reality:** Full week gives ample engineering depth, while `<$30` spend and single-grader realities mean right-sizing sample counts & judge cost explicitly without sacrificing statistical honesty.
5. **SQLite implementation traps:** External-content FTS5 sync triggers, raw UTF-8 SHA-256 vs Git blob SHA-1, intra-line quote verification (not just line slices), and strict FTS5 term quoting (preventing 1,911/1,911 crash).









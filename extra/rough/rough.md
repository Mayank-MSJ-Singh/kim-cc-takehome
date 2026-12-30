# Rough Study Log (Incremental Reading Scratchpad)

Reading order:
1. [x] `Applied AI take-home_ Grounded documentation assistant (candidate brief).pdf` (2 pp)
2. [x] `deep-research/Kubernetes Website Docs Indexing Strategy.pdf` (22 pp)
3. [x] `deep-research/Kubernetes Multi-Version Retrieval Architecture.pdf` (47 pp)
4. [x] `deep-research/Grounded QA LLM Architecture Shortlist.pdf` (37 pp)
5. [x] `deep-research/Grounded Kubernetes QA Evaluation Methodology.pdf` (87 pp)
6. [x] `deep-research/TurboQuant Systems Engineering Audit.pdf` (32 pp)
7. [x] `arxiv-research/PolarQuant: Quantizing KV Caches with Polar Transformation.pdf` (22 pp)
8. [x] `arxiv-research/QJL: 1-Bit Quantized JL Transform for KV Cache Quantization\nwith Zero Overhead.pdf` (13 pp)
9. [x] `arxiv-research/TurboQuant: Online Vector Quantization with Near-optimal\nDistortion Rate.pdf` (25 pp)
10. [x] `deep-research/Qdrant v1.21.0 Storage and Retrieval.pdf` (31 pp)
11. [x] `deep-research/Qdrant Docs RAG Empirical Findings.pdf` (33 pp)

Note on filenames: two PDFs in `extra/arxiv-research/` have literal `\n` characters inside their filenames (`QJL:...` and `TurboQuant:...`), which makes plain `find` split them visually onto two lines. Total corpus: 287 pages across 9 PDFs.

---

## Doc 1 — Candidate Brief (2 pp) — raw read

- Stated time: "about 6 to 8 hours of work, returned within one week." (User context: spending the whole week studying/building carefully — no plan yet, study only.)
- Domain: Kubernetes official docs, **four most recent minor versions**.
  - Quote verification source: **release branches of `kubernetes/website`** repository.
  - Crucial implication: "exact quote" will likely be substring/normalized-checked against actual files in `kubernetes/website` release branches (so watch shortcodes, markdown stripping, branch names, file paths, commit SHAs!).
- Part 1: Build it.
  - Answer questions from the four versions of the docs.
  - **Every answer** must carry an **exact quote** from the docs that supports it.
  - Any models, tools, libraries allowed.
  - No test questions given → write our own.
- Part 2: Make it run in production.
  - Target workload assumption: **live chat widget at 1 million questions/month**.
    - Quick mental math: 1,000,000 / (30 * 86,400) ≈ 0.386 QPS average (diurnal peaks higher; check how deep-research docs model QPS and fixed vs variable hosting cost!).
  - Cost per question: **≤ 1/5 (20%) of Part 1**.
  - p95 latency: **≤ 1/2 (50%) of Part 1**.
  - Quality: **must not get worse**. (Watch how "not worse" gets rigorously defined with stats / CI / non-inferiority in the eval doc!)
  - Open-weights requirement: **at least one version you try** must run on an open-weights model, hosted wherever you like. (Notice phrasing: "try", doesn't strictly force the final `./ask` to be open-weights — check implications for cost/latency/budget.)
  - Honesty clause: "If you miss a target, show us exactly why. We value that more than a claimed hit with thin evidence."
- Deliverables:
  1. Repo with **full commit history** (do NOT squash).
  2. Single command `./ask "question"` → prints JSON `{ "answer": ..., "quotes": [{ "version": ..., "file": ..., "text": ... }] }`. Graders will run their own questions through it!
  3. Experiment log: one row per run (including failed runs): what changed, cost/question, p95 latency, quality. Raw is fine.
  4. **20 answers graded by hand**: grade + one line why for each.
  5. **Write-up (≤ 2 pages)**: (a) what built first, (b) what changed, (c) what threw away and why, (d) one result that surprised you.
- Ground rules:
  - AI coding tools allowed; decisions, measurements, and ability to defend them are ours.
  - **Total spend on models + hosting under $30**, and report what we spent.
  - "We will not answer questions about what the brief means." (Ambiguities must be consciously decided and documented.)
- 45-min follow-up conversation:
  1. Live run on graders' questions.
  2. Interrogation on picked rows from experiment log & hand-graded answers.
  3. Constraint-change exercise ("We change one constraint, and we work through the consequences together").
     - Think: latency cut again? 10x traffic? Air-gapped / no external API? 5th version added? Stricter exact-quote or abstention requirement? Budget cut?

Questions to watch for in the next PDFs:
- Which 4 Kubernetes minor versions are assumed? Are there staleness/date mismatches (e.g., today's clock vs doc snapshot)?
- What about Hugo shortcodes, localization (`content/en/docs/...`), generated API reference docs, multi-version file renames/deletions, release branch exact commit pinning?
- How do Part 1 baseline design choices affect the difficulty/fairness of hitting 5x cost + 2x p95 latency reduction (without gaming Part 1)?
- Wait: why are there 3 KV-cache quantization papers (PolarQuant, QJL, TurboQuant) + a TurboQuant Systems Engineering Audit? Are they evaluated as a real lever for self-hosted open-weights serving (e.g., vLLM / KV cache memory / long context) or as a dead end / systems audit? Read carefully!

---

## Doc 2 — Kubernetes Website Docs Indexing Strategy (22 pp) — raw read

- Date anchor in doc: Dec 29, 2026 (matches local clock!).
- Claimed version mapping (MUST verify live with `git ls-remote` + `hugo.toml` later, doc cites third-party `rke2-cheatsheet.de` for v1.38 release date Dec 16, 2026):
  - `v1.38` → `main` (`v1.38.0`, latest active)
  - `v1.37` → `release-1.37` (`v1.37.4`, active supported)
  - `v1.36` → `release-1.36` (`v1.36.8`, active supported)
  - `v1.35` → `release-1.35` (`v1.35.12`, maintenance mode Dec 28, 2026; EOL 2027-02-28)
  - `v1.34` → `release-1.34` (`v1.34.13`, EOL 2026-10-27)
  - Note: `snapshot-initial-v1.x` tags exist if immutable release-day snapshots preferred over moving branch tips.
  - Note ambiguity for graders: brief says "release branches of the kubernetes/website repository" — `main` holds the current release (v1.38), NOT necessarily `release-1.38`! Check `git ls-remote` AND `hugo.toml`'s `[[params.versions]]` when fetching. Also watch Prow config referencing `release-1.38`.
- Minimal fetch recipe:
  - `git clone --filter=blob:none --no-checkout --depth=1 --single-branch --branch "${BRANCH}" https://github.com/kubernetes/website.git "k8s-website-${BRANCH}"`
  - `git sparse-checkout init --cone`
  - `git sparse-checkout set content/en/docs content/en/examples` (cone mode automatically includes root `hugo.toml`!)
  - `git checkout "${BRANCH}" && git rev-parse HEAD`
  - Pitfall: `--depth=1` without `--filter=blob:none` downloads all blobs; `sparse-checkout` without `--filter=blob:none` still downloads excluded blobs. `--filter=tree:0` saves initial transfer further but refetches trees per commit on inspection. Non-cone mode disables sparse index & is deprecated. Self-hosted mirrors need `uploadpack.allowFilter = true`.
  - Caveat from doc: no live `git diff --stat` was run, so actual cross-version file churn must be measured after cloning!
- `hugo.toml` `[markup]` gotchas:
  - `typographer = false` (issue #20915): `--` stays literal double hyphen! Don't run smart-quote/em-dash normalization in verifier!
  - `unsafe = true`: raw HTML allowed inside MD.
  - Goldmark: `definitionList = true`, `table = true`, `parser attribute = true`, `autoHeadingID = true`, `autoHeadingIDType = "blackfriday"`.
  - TOC: `startLevel = 2`, `endLevel = 3` (H2 and H3 only).
- Hugo shortcodes that break naive chunkers & quote checks:
  1. Alerts/Callouts: modern `{{< alert color="info" title="Note" >}}`, legacy `{{< note >}}` / `caution` / `warning`. Must indent 4 spaces inside lists. Title renders as heading.
  2. Tabs: `{{< tabs >}}` + `{{% tab %}}` (MD inner) vs `{{< tab >}}` (raw HTML/codelang) vs self-closing `{{< tab include="example1" />}}` (zero inner text in parent `.md`! Resolves via `$.Page.Resources.GetMatch` or `site.GetPage`).
  3. Glossary: `{{< glossary_tooltip >}}`, `{{< glossary_definition >}}` → reads `content/en/docs/reference/glossary/`.
  4. Feature-state: `{{< feature-state feature_gate_name="NodeSwap" >}}` → reads YAML `stages:` (`stage`, `defaultValue`, `fromVersion`, `toVersion`) from `content/en/docs/reference/command-line-tools-reference/feature-gates/`. Renders dynamically per version!
     - HUGE insight: if a user asks "is NodeSwap enabled by default in v1.36?", the answer lives in the feature-gate YAML file, NOT inline prose of the concept page! Citing the feature-gate `.md` raw file keeps exact quote verification intact!
  5. Code samples & includes: `{{% code_sample file="/..." %}}` and `{{< include "..." >}}` → pulls from `content/en/examples/` or sibling `.md`. (That's why sparse-checkout MUST include `content/en/examples`!)
  6. Section headings & version token: `{{< heading "whatsnext" >}}` (no `#` token in source!), `{{< latest-version >}}` (expands to `[params].latest` in `hugo.toml` — SAME unchanged `.md` renders DIFFERENT version strings across branches!).
  7. Table captions: `{{< table caption="..." >}}` wrapping pipe tables without blank lines breaks naive table parsers.
- Markdown conventions:
  - No `#` H1 in body — page title is in YAML frontmatter (along with `min-kubernetes-server-version`, `stages:`).
  - HTML comments delimit structural sections (`overview`, `body`, `steps`, `discussion`, `objectives`, `lessoncontent`).
  - Uniform `1.` for every ordered list item (4-space indent for nesting/continuations/alerts).
  - `<placeholder>` in CLI/prose — naive HTML-stripping regex deletes them!
- Key design rule: keep **`raw_text`** (exact Git bytes) strictly separate from **`expanded_text`** (optional build-expanded text for search only). NEVER overwrite `raw_text`.
- Generated vs hand-authored trees:
  - `update-imported-docs/` deprecated; generated via `kubernetes-sigs/reference-docs`:
    - `content/en/docs/reference/kubernetes-api/` (`gen-resourcesdocs`, OpenAPI, `KUBE_OPENAPI_SPEC_KEEP_ENUMS=true`)
    - `content/en/docs/reference/config-api/` (`genref`, versioned API group files like `kubelet-config.v1beta1.md`)
    - `content/en/docs/reference/kubectl/generated/`, `setup-tools/kubeadm/generated/`, component pages (`gen-compdocs`)
    - `static/docs/reference/generated/kubernetes-api/v1.XX/` (`gen-apidocs`, standalone HTML, OUTSIDE `content/en/docs/`!)
  - Hand-authored: `concepts/`, `tasks/`, `tutorials/`, `reference/glossary/`, `reference/command-line-tools-reference/feature-gates/`.
  - Why separate `doc_kind` / `is_generated`? Flag tables / OpenAPI enums cause huge token repetition that can crowd out conceptual prose in search!
- SQLite vs DuckDB:
  - **SQLite + FTS5** = canonical operational store (row B-tree for point lookup verification, incremental patch updates, single-file portability, WAL mode).
    - Caveat 1: `bm25()` returns **smaller (more negative)** for better matches → `ORDER BY bm25(...) ASC`.
    - Caveat 2: Separate large text bodies (`blobs` / `chunks`) from frequently updated metadata tables to avoid rewriting full table (Reddit report at multi-GB scale).
    - Caveat 3: `tokenize='porter unicode61'` breaks hyphenated identifiers (`kube-apiserver`, `--dry-run`, `v1beta4`) → need normalized exact-identifier field alongside FTS5!
    - Caveat 4: `sqlite-vec` still pre-v1 (brute-force KNN stable; ANN alpha). (Wait: at k8s docs corpus size, check how fast brute-force or Qdrant/LanceDB/DuckDB/FAISS is — probably explored in Doc 3!)
  - **DuckDB + `fts` (+ `vss`)** = analytical sidecar; can `ATTACH 'k8s_docs.sqlite' AS k8s (TYPE SQLITE, READ_ONLY)`. Note DuckDB `match_bm25()` is higher-is-better (`ORDER BY score DESC`), incremental trigger default 0 in 2.0, `vss` HNSW persistence experimental.
- Schema highlights (7 tables): `blobs(sha256, byte_len, line_count, content)`, `branch_snapshots(version, branch, commit_sha, hugo_latest, indexed_at)`, `branch_files(version, commit_sha, file, blob_sha256, doc_kind, is_generated)`, `shortcode_deps(source_sha256, start_line, shortcode_name, target_ref)`, `chunks(chunk_id, blob_sha256, start_line, end_line, chunk_sha256, heading_path, raw_text, expanded_text)`, `chunks_fts` (external-content FTS5), `quotes(quote_id, version, commit_sha, file, start_line, end_line, blob_sha256, quote_sha256, verification_mode)`.
  - Two-step verification invariant: (1) check `branch_files.blob_sha256 == quotes.blob_sha256` (and matches `blobs.content` / `git show <sha>:<file>`), (2) slice 1-indexed inclusive `(start_line, end_line)` and assert `sha256(slice) == quotes.quote_sha256`.
  - Subtle note I just caught: `quotes` stores `(start_line, end_line)` (line slice) — what if the exact quote is a substring *within* a line or multi-line span? And what if `sha256` in `blobs` is Git blob bytes (not Git object SHA-1 which prefixes `"blob <len>\0"`)? Document clearly: SHA-256 of raw UTF-8 file bytes (not Git SHA-1 object ID), and verify exact substring check + line range!
  - Also notice another subtle detail in `chunks_fts`: the SQLite DDL creates `chunks_fts` with `content='chunks'`, which requires triggers (or explicit rebuild) to stay synchronized on INSERT/UPDATE/DELETE! Doc didn't show the triggers — good catch to note.
  - Also notice: `raw_text` might contain `{{< latest-version >}}`; if `verification_mode = 'expanded_shortcode'`, it won't match raw git file text directly unless the verifier expands shortcodes too — wait, the brief says *"We check quotes against the release branches of the kubernetes/website repository"*, so quotes returned to `./ask` MUST be `raw_exact` substrings of the actual branch file!

---

## Doc 3 — Kubernetes Multi-Version Retrieval Architecture (47 pp) — raw read

- Branch-selection ambiguity sharpened:
  - Literal `release-1.x` branches = `release-1.34..1.37` (includes EOL 1.34, omits active `v1.38` on `main`!).
  - 4 upstream-supported releases = `main` (`v1.38`) + `release-1.37`, `release-1.36`, `release-1.35`.
  - MUST verify live on cloned repo (`git branch -r`, `hugo.toml` `[[params.versions]]`).
- Corpus sizing (analytical model anchored on v1.32 log: `tasks/` 211 md / 1.66 MB, `reference/` 973 md / 6.00 MB):
  - ~1,500–2,000 files (~11–18 MB raw text), ~6,000–12,000 chunks/branch (~8,500 modeled)
  - 4 branches raw: ~34,000 chunks (50,000 conservative upper bound)
  - 4 branches deduped (assuming 60–80% identity): ~15,000 unique chunks
  - Vector + HNSW (M=16) RAM model: `N*dims*bpe + N*(2*M*4 + 64)` (~192 B/vector graph overhead; budget 1.5x–2x for runtime/heap).
    - 1 branch (~8.5k): 768d FP32=26.5 MB; 1024d FP32=34.8 MB (INT8=9.9 MB); 1536d FP32=51.4 MB.
    - 4 branches dedup (~15k): 1024d FP32=61.3 MB (INT8=17.4 MB); 1536d FP32=90.6 MB.
    - 4 branches raw (~34k): 1024d FP32=139.0 MB (INT8=39.4 MB); 1536d FP32=205.4 MB.
    - 4 branches high (~50k): 1024d FP32=204.5 MB (INT8=58.0 MB); 1536d FP32=302.1 MB.
  - Takeaway: **RAM is NOT the bottleneck!** Correctness (spans, BM25 IDF, tokenization, fusion, version routing) is!
- `hugo.toml` `ignoreFiles` excludes: `OWNERS`, `README-*.md`, `node_modules`, `content/en/docs/doc-contributor-tools`. Enforce strictly!
- Content archetypes & chunking rules:
  1. **Narrative prose** (`concepts/`, `tasks/`, `tutorials/`, `setup/`): split on H2/H3, template HTML comments (`overview`, `body`, `steps`, `discussion`, `objectives`, `lessoncontent`), `<!--more-->`, `{{< heading >}}`. Target 250–500 tokens (≤512 or ≤1,024 per reranker). Byte-offset AST (`pulldown-cmark` / `markdown-it`) mapped to 1-based raw lines.
  2. **Feature-gate micro-files** (`feature-gates/*.md`): ~20–30 lines (`PodCertificateRequest.md` = 22 lines); `_build: list: never, render: false`; `stage`, `defaultValue`, `fromVersion`, `toVersion` live ONLY in YAML frontmatter (lines 1–20!). **1-file = 1-chunk**, span `(version, file, 1, EOF)`. Serialize `stages[]` into derived `indexed_text`. (Notice `feature-gates.md` / `feature-gates-removed.md` are dynamic aggregator pages — don't expand monolithic table onto them!)
  3. **Glossary micro-files** (`glossary/*.md`): frontmatter (`title`, `id`, `full_link`, `short_description`, `aka`, `tags`), `<!--more-->`, inline `glossary_tooltip`. **1-file = 1-chunk**, span `(version, file, 1, EOF)`.
  4. **Generated component CLI refs** (`kube-apiserver.md`, `kubelet.md`, `kube-scheduler.md`, `kube-controller-manager.md`, `kube-proxy.md`, `cloud-controller-manager.md`): split per `--flag` or 3–5 adjacent flags ≤400 tokens; inject binary name + section into indexed text.
  5. **Generated K8s API & Config API** (`kubernetes-api/`, `config-api/`, `external-api/`): e.g. `kubelet-config.v1beta1.md` ≥1,573 lines. Split per struct heading + contiguous field groups; prepend GVK (`apiVersion`, `kind`) + struct path.
  6. **Generated kubectl/kubeadm subcommands**: keep Synopsis+Examples high-signal; isolate/down-weight inherited global flags boilerplate ("Options inherited from parent commands", "See Also").
  7. **External code samples & tab includes**: legacy `{{% codenew %}}` → `{{% code_sample %}}`; `tab codelang="..."` has NO triple-backtick fences (treat as atomic fenced code block before AST chunking!). Inline expansion vs linked child chunks in `content/en/examples/`.
  8. **Raw `.html` files** (survive mainly in localized trees, check EN!): offset-tracking HTML extractor. Also check raw HTML `<table>`, `<dl>`, `<details>` inside `.md`.
- Oversized tables/code blocks: splitting table by row batches while repeating caption + header row in `indexed_text` creates discontinuous span trade-off for `(start_line, end_line)`.
- Breadcrumb injection trap: verbose breadcrumbs into 30–50 token flag chunks distort BM25 length normalization and inflate TF for generic nouns (`Kubernetes`, `Reference`, `Configuration`) → store title/breadcrumb in a separately weighted field!
- **4 Multi-version topologies** — winner is **Hybrid: Offline Content-Addressed Embedding Cache + 4 Isolated Serving Indexes**:
  - Serving-time dedup only saves ~77.7 MB FP32 (22 MB INT8) at 1024d/34k, while breaking:
    - Line-span drift & file-move aliasing (1:N sidecar required),
    - Implicit-version shortcode false dedup (`{{< feature-state >}}`, `{{< param "version" >}}`, `{{% code_sample %}}`),
    - Parent-context / deprecation-banner divergence,
    - **BM25 IDF inversion**: shrinking N (34k→15k) while high-churn terms stay 4x (df=40 vs 10/branch) cuts IDF **-11.7%** (5.9146 vs 6.6966) while static boilerplate inflates **+5.2%** (4.6707 vs 4.4378)!
  - Shared 4x index suffers:
    - **Single-branch term IDF inflation**: +17.0% (new feature gate df=2) to +18.9% (removed flag df=5),
    - Filtered HNSW recall starvation & clique trapping (4 identical vectors at distance ≈ 0 fill neighborhood with 75% wrong-version nodes; compound filters <1–5% shatter plain HNSW; ACORN-1 still left 2.7%–10.8% unreachable on SIFT1M @ 1%),
    - Unversioned top-K duplicate flooding (ranks 1–4 filled by 4 copies of same paragraph),
    - Rolling release deletion tombstones (25% rows deleted every 4 months).
  - Hybrid topology (offline `sha256(indexed_text) -> vector` cache + 4 isolated per-branch serving indexes) gets:
    - 55–65% embedding compute savings,
    - Exact per-branch BM25 IDF & avgdl,
    - Zero version-filter overhead in vector search,
    - Native 1:1 `(version, file, start_line, end_line)` spans,
    - Atomic O(1) rolling release swap!
- **5 K8s Query Classes**: CLI flags (`--feature-gates=NodeSwap=true`), API groups/GVKs/REST paths (`apiserver.config.k8s.io/v1` vs `apiserver.k8s.io/v1`), YAML keys/JSONPath/annotations (`setHostnameAsFQDN`), Error strings/conditions (`PodResizeInProgress`), Conceptual/procedural.
- **Fusion & Tokenization gotchas**:
  - **SQLite FTS5 crash bug**: unquoted `-` = NOT, `:` = column filter. Cited dev test on SQLite 3.54.0: **1,911 / 1,911 raw queries failed** (1,702 syntax errors + 209 `no such column`). Fix: tokenize, strip NUL, double-quote every term (escape `"` as `""`).
  - **Implicit AND silent zero-hit**: space-separated terms in FTS5 & Postgres `websearch_to_tsquery` default to AND → one unmatched filler word returns 0 BM25 hits! Fix: join quoted terms with `OR` (or `weakAnd` / `minimum_should_match`).
  - **Postgres `ts_rank`/`ts_rank_cd`**: lacks true BM25 TF saturation & IDF/length norm → use `pg_textsearch` or `pg_search` (note Neon retired ParadeDB `pg_search` Sep 21, 2026!).
  - **RRF (`k=60`) attenuation**: discards score magnitude! In worked exact-flag example (Doc A BM25 #1 score 24.0, Dense #85 score 0.62 vs Doc B BM25 #4 score 6.2, Dense #3 score 0.81): RRF lets Doc B win **+35.2%** (0.03150 vs 0.02329), or **+92.1%** if Doc A missed dense top-50 (0.01639)!
    - Bruch, Gai, Ingber (ACM TOIS 2023): MS MARCO NDCG@1000 = 0.425 RRF vs 0.441 vector-only vs 0.454 weighted sum.
    - **TM2C2 Convex Combination**: `s_CC(q,d) = α * Φ_TMM(s_dense) + (1-α) * Φ_TMM(s_lex)` wins (+7.5% for Doc A: 0.6207 vs 0.5774), **provided** Doc A is in the union / rescored with exact dense cosine (if imputed 0.0 for missing dense, Doc A drops to 0.5000 and loses!). Always use wide prefetch (N≥100–200) or rescore exact cosine across BM25 union!
  - **Dual lexical indexing**: punctuation-preserving `code_exact` (`- _ . / :`) + English-stemmed `prose_en` (and CamelCase/dot/slash subtoken splitting + original preservation, like Lucene `word_delimiter_graph` or Qdrant v1.20 code tokenizer).
  - **Cross-encoder reranking**: `BAAI/bge-reranker-v2-m3` (~568M, Apache 2.0, 8,192 ctx; 20–150 ms for 20–50 chunks on T4 GPU, ~120–250 ms for 20 chunks INT8 ONNX on multi-core CPU, ~200–500 ms for 50 chunks). Watch 512-token silent truncation and OOD regression (mmarco-mMiniLMv2 lost -0.059 to -0.075 nDCG@10 on scientific sets). Prepend `[Kubernetes v1.3x]` so reranker sees version cues!
- **Version routing modes & failure modes**:
  - Explicit (`version="1.36"`): hard route to 1.36 index; never silently fall back unfiltered (leaks cgroup v1 removal 1.35 or containerd 1.7 removal deferred 1.36→1.37!).
  - Implicit in text (`"in k8s 1.35..."`): extract filter & strip version token from BM25 — BUT careful of **over-stripping** on `"what changed since 1.35"` which needs `fromVersion: "1.35"` in `feature-gates/*.md`!
  - Unversioned default-to-latest: cleanest, 1/4 scan — BUT **removed-feature blackout** unless low-confidence fallback searches older branches and marks historical/removed!
  - Unversioned fan-out + canonical collapse: tie-break recency (1.38 > 1.37 > 1.36 > 1.35); watch stale-version outranking & file renames.
  - Cross-version diff/lifecycle (`"1.35 vs 1.37"`, `"when did X reach GA"`): keep version tokens, **per-branch quota retrieval** (top-K/2 per branch) + boost `feature_gate`! Otherwise one branch captures all K slots!
- **Storage engine comparison** (at ~34k–50k chunks):
  - **SQLite FTS5 + sqlite-vec / exact SIMD**: ~1–5 ms per 8.5k branch, 100% exact recall, zero daemon, atomic read-only `.db` swap per release, seconds to build! Watch: single-writer lock (build offline read-only!), FTS5 sync triggers, `vec0 PARTITION KEY` only scalar (not arrays).
  - Tantivy + USearch: fast mmap, full Lucene BM25, no cross-store ACID (Tantivy renumbers doc IDs on merge).
  - LanceDB Embedded: Arrow/MVCC, default prefilter=True, single-column native FTS limit, issue #1656 in older releases.
  - DuckDB vss + fts: avoid `hnsw_enable_experimental_persistence` (no WAL recovery), HNSW ignores `memory_limit`, planner caps ~1k QPS. (Watch DuckIR later.)
  - Postgres (pgvector 0.8+ + pg_textsearch/pg_search): watch silent seq-scan fallback, `::halfvec`, PgBouncer GUC leak (`SET LOCAL`), 8 KB page cliff >946 FP32 dims.
  - Qdrant (v1.19–1.20+): native BM25 + code tokenizer + per-tenant IDF + Filterable HNSW + ACORN-1 + turbo8/16 (TurboQuant!). Watch: create payload indexes BEFORE ingest, `FusionQuery` at query root (not inside Prefetch), leave root `score_threshold` unset!
  - ES/OpenSearch: 2–4 GB JVM floor, overkill at 34k–50k chunks; force-merge frozen branches to 1 segment; watch AGPLv3 in Elastic & HTTP 400 on negative cosine in `script_score`.
  - Weaviate (1–2 GB Go), Vespa (≥4 GB C++/Java, in-cluster ONNX reranking).
  - Important caveat: no neutral head-to-head benchmark exists on this exact 34k-chunk MD corpus — measure directly on compiled branches!
- Section 5 lists **9 concrete empirical checks** to run once we actually clone the repo (branch topology, corpus scale/lengths, shortcode inventory & template drift, external includes & leaf bundles, generated ref completeness/enums, feature-gate/glossary schema consistency, real cross-branch chunk overlap & span drift, generated boilerplate ratio, raw HTML edge cases).
- Wait — curious note! Notice Qdrant 1.19 cites "TurboQuant Datatype" in refs 44 & 73, and we also have 3 KV-cache TurboQuant/PolarQuant/QJL papers + audit coming up. Keep eyes open for how KV-cache vs vector-search quantization both connect to "TurboQuant"!

---

## Doc 4 — Grounded QA LLM Architecture Shortlist (37 pp) — raw read

- Note: doc reflects **December 2026** checkpoints, pricing, and serving quirks. No independent head-to-head benchmark exists on identical verbatim-quote JSON extraction across these 2026 models!
- **Core theoretical framing**: Verbatim quote copying in RAG is an **exact suffix-key associative recall** problem (passages come first; query + JSON schema come at the prompt's end).
  - Jelassi et al. (ICML 2024): pure fixed-state SSMs provably fail unbounded suffix-key copying; 2-layer Transformer copies exponentially long strings via attention-based n-gram matching. (Mamba-2 recalls ≤17% at 64K; Mamba-3 ~34% on 4K NIAH vs 100% for 5:1 hybrid!)
  - TransMLA (NeurIPS 2025): MLA exceeds GQA expressive capacity at equal KV cache size.
- **Tier 1 (Local, 8 GB VRAM — RTX 5060 Laptop)**:
  - Hardware: 8,192 MB GDDR7, 128-bit Blackwell (`GB207`/`sm_120`), 3,328 CUDA / 104 Tensor cores; bandwidth 384 GB/s mobile (448 GB/s desktop spec conflict). Usable VRAM ~7.0 GiB (desktop w/ display) to ~7.5 GiB (display on CPU iGPU); subtract ~0.55 GiB scratchpad (empirical RTX 3070 overhead was 0.62–1.02 GiB!) → weights + state + KV ≤ **6.45–6.95 GiB**.
  - Operational hazards:
    - Default Ollama tags (`qwen3.5:9b` 6.6–7.6 GB, `gemma4:e4b` 6.6 GB) bundle unused vision/audio `mmproj` (+1–2 GB wasted → CPU spill!). Use **text-only GGUFs, no mmproj**.
    - `llama-server` defaults to `-np 4` → quadruples KV! Pin `-np 1`.
    - Spilling just 4 layers to RAM cuts decode ~70% (55–58 → 17.4 tok/s on RTX 3070).
    - Excluded from 8 GB: Gemma 4 12B Unified (6.98–7.2 GB) and 13–14B (~7.4 GB weights alone). Fallback for `-np 2+`: `Qwen3.5-4B` (2.7 GB, drops quality vs 9B).
  - 3 Shortlisted Local Models (all Apache 2.0):
    1. **`Qwen3.5-9B`** (9.0B dense LM, 32 layers = 24 Gated DeltaNet + 8 Gated Full GQA): Q4_K_M 5.29 GiB / UD-Q4_K_XL 5.59 GiB; 32/17 KiB/tok KV + 50.25 MiB fixed state; 35–51K FP16 / 66–97K Q8_0 (Q4_K_M), 26–42K / 48–79K (UD-Q4_K_XL); est. 50–59 tok/s. Risks: thinking burns 230–390M tok on AA suite; `temp=0` triggers thinking loops; `enable_thinking=false` drops quality sharply; **vLLM #38696**: ~1/3 XGrammar `json_schema` emitted unbounded whitespace until `max_tokens`; Q4 syntax sensitivity favors UD-Q4_K_XL ≤26K.
    2. **`Ministral-3-8B-Instruct-2512`** (8.4B dense LM, 34 layers = 100% Full GQA, non-thinking control): Q4_K_M 4.84 GiB / UD-Q4_K_XL 4.93 GiB; 136/72.3 KiB/tok KV + 0 fixed state; 12–15K FP16 / 22–29K Q8_0 (Q5_K_M drops to 6–9K!); est. 55–64 tok/s. Gold standard for exact copying (no hybrid blind spots); cliff past ~15K FP16 → enable `--cache-type-k q8_0 --cache-type-v q8_0`; avoid Q4_0 KV (or keep K=Q8_0, quantize V only). Needs `mistral-common >= 1.8.6`, llama.cpp ≥ b9093, `--temp 0.1`.
    3. **`Gemma-4-E4B-it`** (8.0B total w/ PLE / 4.5B active, 42 layers = 5:1 SWA w=512 + Global + Shared KV last 18 layers): QAT Q4_0 4.80 GiB / text Q4_0 4.27 GiB; 16/8.5 KiB/tok KV + 20/10 MiB SWA; 104–128K FP16 / 128K Q8_0; est. 99–115 tok/s. Risks: **25.4% MRCR v2 8-needle 128K** (only 4 active global KV layers!), NuMind extraction 0.538 vs 0.651, thinking puts JSON in `reasoning_content` without `gemma4` parser, **`clean_up_tokenization_spaces` unset** (some decoders strip spaces before punctuation, breaking exact substring checks!). Never pass `--swa-full`; pass `--min-p 0.0`.
- **Tier 2 (Production 1M/mo, Single-GPU MoE + Serverless API)**:
  - Dense 32B baseline (`Qwen3-32B` FP8, 128 KiB/tok FP8 KV) fits only 36 seqs @8K / 9 @32K on 1× H100 80GB.
  - 3 Shortlisted Sparse MoEs (3.0–3.8B active, cut KV 4.8×–12.8× vs 32B dense):
    1. **`Gemma-4-26B-A4B-it`** (Apache 2.0, 25.2B / 3.8B active, 25 SWA w=1024 + 5 Global k_eq_v=true, 256K ctx): FP8 ~26.5 GiB (1× L40S/H100), 20/10 KiB/tok KV (6.25 FP8 in unmerged RFC #68778) + 200/100 MiB SWA; 244 @8K / 104 @32K on H100. API: DeepInfra `$0.07/$0.07/$0.34`, Cloudflare `$0.10/$0.10/$0.30`. Risks: TP ≤ 2 (`num_global_key_value_heads=2`), dual head dims (256/512) force `TRITON_ATTN` on non-Blackwell, `--max-num-batched-tokens` default 8192 wastes half of SWA savings (lower to 512–2048), pass `--kv-cache-dtype-skip-layers sliding_window`, 44.1% MRCR v2 8-needle 128K, NIM 2.1.5 whitespace stalls, Vertex AI MaaS defaults thinking=max & prefers `json_object`.
    2. **`Qwen3.6-35B-A3B`** (Apache 2.0, 35B / 3.0B active, 30 GDN + 10 Full GQA, 262K ctx): FP8 ~35.5 GiB (1× H100), 20/10 KiB/tok KV + 62.5 MiB GDN (125 MiB align-APC → cuts H100 8K concurrency 31%: 244→169!); API: Inference.net `$0.10/$0.045/$0.88`, W&B `$0.10/$0.035/$0.89`, DeepInfra `$0.10/$0.10/$0.95`. Risks: Tier 3 experimental prefix caching (`--mamba-cache-mode align` snaps to ~784-tok blocks), XGrammar whitespace runaway, Hopper FA3 FP8 two-level accum adds prefill TTFT at head_dim=256.
    3. **`GLM-4.7-Flash`** (MIT, 31.2B / 3.0–3.6B active, 47 layers 100% Pure MLA `kv_lora_rank=512`, 202K ctx): FP8 ~31.2 GiB (1× L40S/H100), 52.9/26.4 KiB/tok KV + 0 fixed state; 185 @8K / 46 @32K on H100. API: DeepInfra **`$0.06/$0.01/$0.40` (83% cache discount!)**, AWS Bedrock `$0.07/—/$0.40`. Risks: **no first-party FP8** (verify `scoring_func: "sigmoid"`, unquantized norms!), verify logs show `TRITON_MLA`/`FlashMLA` (NOT MHA fallback which inflates KV **18×** to 0.94 MB/tok!), **mismatched parser flags** (`--reasoning-parser glm45 --tool-call-parser glm47`), uncalibrated FP8 KV regression risk on FlashMLA, slower decode past 32–64K (40.5→18.5→11.5 tok/s on DGX Spark NVFP4).
  - **1M/mo Economics** (4K in / 400 out = 4.0B in + 0.4B out = **0.39 QPS avg**, 1,543 in tok/s, 154.3 out tok/s; 15× peak = 2,315 out tok/s → still only 3–6% of 1× H100!):
    - Serverless API @ 50% cache hit: **$300/mo** (GLM-4.7-Flash DeepInfra), **$416/mo** (Gemma-4-26B-A4B DeepInfra), **$642/mo** (Qwen3.6-35B-A3B Inference.net). Heavy 12K/600: **$660–$1,398/mo**.
    - Dedicated 24/7 GPU (before 2× HA): RunPod L40S **$796/mo** ($1.09/hr; median neocloud $1.64/hr = $1,197/mo), Nebius RTX PRO 6000 **$1,314/mo**, H100 **$2,161–$2,913/mo** (AWS $5,022/mo).
    - **Break-even**: **1.9M–4.0M q/mo** (1× L40S) or **5.2M–9.7M q/mo** (1× H100)!
  - **Excluded contenders** (why): `gpt-oss-120b` (always-on reasoning, Harmony format breaks `json_schema` vLLM #23120), `Qwen4-35B-A3B` (Dec 3–4 2026 release, vLLM 0.36 nightly, bug #208 rewrites `/YYYY/MM/DD/` to `/YYYY-MM-DD/`!), `DeepSeek-V4.1-Flash-1214` (510 GB ~4× H200 API-only escalation: $546/mo off-peak, $1,092/mo peak), `GLM-5.3-Flash` (306 GiB, slow API 48.7 tok/s / 1.52s TTFT), `Nemotron-3-Nano-30B-A3B` (only 6/52 = 11.5% full attention, non-Apache/MIT license).
- **Prefix caching / serving nuance**:
  - SGLang RadixAttention gives 37–44% lower TTFT at 80–95% overlap vs vLLM without APC, and +15–18% edge on variable/branching prefixes even with vLLM APC.
  - Hopper FP8 FA3 originally tanked NIAH >100K (91%→13%) without vLLM's two-level accumulation fix.
  - `llguidance` ~50 µs/tok CPU mask overhead.
  - MoE quantization rule: keep router, shared expert, embeddings, norms, `lm_head` in BF16/FP16!
  - Pre-flight: pin exact HF commit SHAs (in-place Gemma 4 July 16 2026 refresh!).
- **Mental connection to the candidate brief**: Look at the 3 models in Part 1 vs Part 2! Also remember the brief's **45-min constraint-change question**: if they ask "what if volume jumps to 10M q/mo?" → GPU break-even flips! If "no external API / air-gapped?" → self-host FP8 MoE on 1× L40S/H100 (or 8GB local Tier 1 for laptop demo) + explain suffix-key copying / KV tradeoff!
- Also notice an important check for later: verify which of those APIs / slugs / prices actually exist and match *live* when we run experiments — treat PDF pricing/slugs as hypotheses until verified (especially under the $30 cap!).

---

## Doc 5 — Grounded Kubernetes QA Evaluation Methodology (87 pp) — raw read

- Three overarching constraints:
  1. Lock a single canonical `verification_surface`: **`raw_git_blob`** (exact UTF-8 substring of raw file in `content/en/docs/**` or allowlisted `content/en/examples/**` / `feature-gates/**`) vs **`hugo_expanded_markdown`** (Hugo Extended pre-expanded, hashed). Part 1 and Part 2 MUST share identical surface & SHA-256 digests!
     - Subtle catch vs Brief: brief says *"We check quotes against the release branches of the kubernetes/website repository"* → strongly favors `raw_git_blob` for emitted quotes! (Doc 5's fixture row uses `hugo_expanded_markdown` — watch that mismatch!)
  2. Raw LLM-as-a-judge pass rates are biased whenever `q1, q0 < 1`, and reusing Part 1's calibration set for Part 2 induces `1/J`-amplified bias under specificity drift (`ΔJ = J_B - J_A ≠ 0`)!
  3. **20-item stratified human audit = defect screen & bias detector, NOT a low-error certificate**: 0 defects in 20 items still permits an exact one-sided 95% upper defect bound of **13.9%** (`1 - 0.05^(1/20)`). Proving `<5%` needs **59 clean items**! (6 clean S1 items leave **39.3% UCB**!)
- **5-Layer Orthogonal Metric Decomposition** (NO composite scores as release gates!):
  - **L1 Deterministic Schema & Quote Integrity**: `SchemaValid_ans` (check `finish_reason` != length/refusal + JSON Schema 2020-12 client-side validation for constraints silently dropped by backends like `minLength`, `minItems`, `allOf`), `EffectiveStructQual = SchemaValid_ans × StrictFaith_ans_on_Valid` (measures "quality tax" of constrained decoding), `QuoteExact_raw` (≥20 non-ws chars unless single flag/YAML line), `QuoteExact_norm` (**lossless only**: NFC, `\r\n→\n`, collapse wrapped prose whitespace outside fenced code/YAML — strictly preserve case, punctuation, backticks, hyphens, `--`, YAML indent, numerals! NO fuzzy matching!), `CrossBranchLeakRate`.
  - **L2 Retrieval Recall & Context Hygiene**: `DocRecall@k / MRR`, `CtxRecall_claim`, `VersionPurity@k` (VersionRAG: version mixing drove 25% of naive RAG failures!), `CtxPrec / OracleSynthGap = CtxRecall_claim - AnsRecall_gold`.
  - **L3 Claim-Level Entailment & Citation Support**: 4-stage Claimify → `ClaimCov`, `ClaimVerb`, `CiteRecall_strict` (negation/modals/version/numerals preserved) vs `lenient`, `CitePrec` (ALCE — catches citation stuffing: irrelevant iff it fails to entail alone while remaining citations still entail!), **`StrictFaith_ans`** (binary answer-level primary gate!), `ContradictionRate_ans`, `ParamLeak` (RAGChecker self-knowledge: gold/true fact NOT in retrieved chunks/quotes!).
  - **L4 Answer Completeness & Slot Accuracy**: `AnsRecall_gold` (abstentions score 0.0 on answerable queries), **`SlotEM`** (deterministic regex/YAML AST exact match on CLI flags, YAML paths, booleans, minors — catches INT4 token corruption missed by semantic judges!), `DiffCompleteness` (origin state + target state + transition direction `ADDED|DEFAULT_FLIP|DEPRECATED|REMOVED|RENAMED` + exact quotes from both branches).
  - **L5 Selective Abstention**: `AbstentionRecall` (Slice D; structured `abstain=true` + 0 fabricated quotes), `FalseRefusalRate (FRR)` (answerable slices), `Abstention F1 (F1_abs)` (1:1 prevalence-normalized), `RefusalCategoryAcc` (`NOT_IN_BRANCH`, `VERSION_AMBIGUOUS`, `FALSE_PREMISE`, `INSUFFICIENT_GRANULARITY`, `CONTRADICTORY_EVIDENCE`). Always report `(Coverage, StrictFaith_ans | abstain=0)` paired with unconditional `AnsRecall_gold`!
- **Why aggregate metrics lie**:
  - Claim averaging: 400 answers × 5 claims, 40 answers have 1 bad claim → Micro/Macro Claim Prec = **98.0%**, `StrictFaith_ans` = **90.0%** (8 pp blind spot!). Doubling verbosity 5→10 claims with trivial facts inflates Macro Claim Prec to **99.0%** with zero improvement!
  - ALCE shortcut (Gao et al. 2023): copying first 2 sentences hits **98.7% cite recall & precision** while EM collapses 40.4% → **18.9%**!
  - Verbatim quotes ≠ entailment: biomedical study 83.3–91.2% valid quotes vs 48.0–78.8% semantically supported; clinical funnel >90% covered vs 37.1% strict full support!
- **7-Stage Deterministic-First Failure Waterfall** (1 `primary_failure_code` + N `secondary_failure_flags`):
  1. `SYS_*` (`SYS_TRUNCATED_MAX_TOKENS` BEFORE JSON parse!, `SYS_REASONING_BUDGET_EXHAUSTED`, `SYS_PROVIDER_REFUSAL`, `SYS_RUNTIME_ERROR` — never coerced to 0.0!)
  2. `CAC_*` (`CAC_SEMANTIC_FALSE_HIT_VERSION_SWAP`, `CAC_SEMANTIC_FALSE_HIT_ENTITY_SWAP`, `CAC_STALE_BRANCH_ENTRY`)
  3. `SCH_*` (`SCH_JSON_PARSE_FAIL`, `SCH_SCHEMA_VIOLATION`, `SCH_INVALID_ABSTAIN_CONTRACT`)
  4. `QTE_*` (`QTE_FILE_NOT_FOUND`, `QTE_LINE_SPAN_OOB`, `QTE_CROSS_BRANCH_LEAK`, `QTE_SHORTCODE_UNEXPANDED_MISMATCH`, `QTE_ELLIPSIS_SPLICE`, `QTE_PARAPHRASED_DRIFT` [Jaccard ≥0.50 or LCS ≥40%], `QTE_FABRICATED_NONEXISTENT`)
  5. `RET_*` (`RET_VERSION_CONFLATION`, `RET_TRANSCLUDED_ASSET_MISSED`, `RET_ZERO_GOLD_RECALL`, `RET_PARTIAL_GOLD_RECALL`)
  6. `ABS_*` (`ABS_MISSED_REFUSAL_HALLUCINATED`, `ABS_FALSE_REFUSAL_OVERCAUTIOUS`, `ABS_WRONG_REFUSAL_CATEGORY`)
  7. `GEN_*` (`GEN_CONTRADICTION`, `GEN_VERSION_MIXING`, `GEN_UNSUPPORTED_HALLUCINATION`, `GEN_PARAMETRIC_LEAK`, `GEN_RIGHT_DOC_WRONG_QUOTE`, `GEN_PARTIAL_SUPPORT_OVERCLAIM`, `GEN_INCOMPLETE_OMISSION`).
- **Multi-Version & Adversarial Test Design**:
  - Exact AST/token diffs (relaxing exact match to 0.99 overlap dropped 133 → 69 edited subsections, missing single-token flips like `false→true` or `Alpha→Beta`!).
  - Cluster control: Evan Miller (2024) — ignoring passage clustering shrinks naive SEs by **>3×**! Cap **≤3 items per `doc_cluster_id`** (DEFF ≈ 1.0–1.5).
  - Non-inferiority power (`α=0.05` one-sided, 80% power, true Δ=0): `N_iid = (z_{1-α}+z_{1-β})² * p_disc / M_NI²`, `N_clustered = ceil(N_iid * DEFF)`. At 8% discordance:
    - 5.0 pp margin: 198 i.i.d. / 297 clustered
    - 3.0 pp margin: 550 i.i.d. / 825 clustered
    - 2.0 pp margin: 1,237 i.i.d. / 1,855 clustered
    - 1.5 pp margin: 2,199 i.i.d. / 3,298 clustered
  - 3 Immutable SHA-256 splits: `core_frozen` (N=600), `unseen_holdout` (N=160, disjoint `doc_cluster_id`!), `cache_trap_replay` (N=80 paired).
  - **5 Slices** (note table percentages: A=25%, B=20%, C=20%, D=20%, E3 core paraphrases=15% = 100% of 600!):
    - A (150/40): Version-specific single-branch facts (changed across branches; 25% per branch). E.g. `ComponentFlagz`, `ComponentStatusz`, `ConcurrentWatchObjectDecode`, `ContainerStopSignals`, `ImageVolume`.
    - B (120/32): Cross-version deprecations/removals/diffs (50% explicit notices like `ipvs`, `cgroup v1`, `StorageVersionMigration`, `externalIPs`; 50% implicit VersionRAG-style transitions requiring dual-branch synthesis & quotes!).
    - C (120/32): Exact CLI flags (40%), YAML API fields (40%), Hugo shortcode/transclusion traps (20%); ≥2 `gold_exact_slots` each.
    - D (120/32): RefusalBench-style unanswerables/false premises/twin controls (30% `NOT_IN_BRANCH`, 25% `FALSE_PREMISE`, 20% `VERSION_AMBIGUOUS`, 15% `INSUFFICIENT_GRANULARITY`, 10% `CONTRADICTORY_EVIDENCE` / removed lookalikes); pair 30% with LOW-intensity answerable twins!
    - E: E1 (160 sealed unseen) + E2 (40 minimal-edit cache-trap pairs, cosine 0.85–0.97: version-swap, entity-swap, polarity) + E3 (90 core valid paraphrases).
    - (Remember to verify every cited K8s feature-gate/flag example directly against cloned branches — don't assume Doc 5's v1.35–1.38 examples are error-free without checking Git!)
- **Dual-Regime Execution**: `cold_nocache` (flush L1/L2 + retrieval cache + disable prefix cache or 16-char nonce) vs `warm_replay` (timestamp-ordered mix of core + E2 traps + E3 paraphrases). Always rescore cache hits against incoming query's gold! Log L2 sim in `[0.80, 0.92]`. Meter uncached input / cache-write / cache-read / output tokens separately!
- **Judge Calibration & Human Protocol**:
  - Panickssery et al. (2024): LLMs recognize own outputs (73.5% GPT-4); RefusalBench self-eval bias up to **+25.8 pp**! Primary judge MUST be **strictly different model family** + paired with cross-encoder NLI (`DeBERTa-v3 NLI`, `TRUE`, `HHEM-2.1-Open`) + evidence-only prompt contract.
  - 3 Perturbation Probes (100 items): Repeatability (self-flip ≤3.0%), Verbosity Padding (+25% filler; bias ≤5.0 pp), Position-Swap (pairwise inconsistency ≤20%).
  - **Rogan-Gladen**: `θ_RG = clip_[0,1]((p̂ + q̂0 - 1) / Ĵ)`, `Ĵ = q̂0 + q̂1 - 1` + **Lang-Reiczigel / Lee et al. adjusted Wald CI** (adds +2 pseudo-counts to `m0, m1` and `z_α²` to `n` to prevent zero-variance collapse!).
  - **`ΔJ` Gate** (Fiedler 2026): shared calibration breaks under `ΔJ = J_B - J_A ≠ 0` (simulated: −6.46 pp phantom regression at Δ=0, OR flips real −5.00 pp drop to +1.05 pp win!). Forbidden if `|ΔJ| > 0.08` or 95% CI excludes 0; use model-specific RG or PPI++.
  - Quality floor: `Ĵ ≥ 0.70` and `q̂0 ≥ 0.75` (`Ĵ ≤ 0.20` → invalid `nan`).
  - Asymmetric calibration allocation (m=200): e.g. at θ=0.90, q1=0.95, q0=0.80 → `m0≈34, m1≈166` (16.6% lower SE; floor `m0≥35, m1≥35`).
  - Mandatory Agreement Quadruple (escape Kappa Paradox + AC1 Blindness): report `q1`, `q0` (+ Failure Precision), Cohen's `κ` (or Krippendorff's `α`), and Gwet's `AC1` with raw counts `(m1, m0, A, B)`.
  - Anti-confirmation-bias human grading: double-blind, strip run_id/model/cost/latency/judge labels, maker-checker separation, source-first inspection, `rubric_version` criteria-drift logging (Shankar et al. 2024), dual-rater κ≥0.75 / AC1≥0.85.
- **20-Item Stratified Audit** (disjoint priority order 1→5): S2 Judge/NLI/P1-P2 disagreement (`n=4`), S5 Quote norm-only/shortcode/cache edge (`n=3`), S4 Abstention/Slice D (`n=3`), S3 Cross-version diff/Slice B (`n=4`), S1 Apparent-pass random control (`n=6`). Horvitz-Thompson estimator `D̂_HT` yields **2.77 vs 1.41 expected defects (1.97×)** in illustrative N=400 case (SE 0.0494 vs 0.0557).
  - Escalation: E1 (≥1 critical defect in S1 → 60-item S1 audit), E2 (≥2 judge FPs → recalibrate m≥200), E3 (≥2 defects in any risk stratum → root-cause triage).
- **Paired Non-Inferiority Gates**:
  - **Nam (1997) RMLE score test** (for unclustered binary), **Paired cluster + calibration joint bootstrap** (`B=10,000`, cancels query-complexity variance → ~3× lower SE!), within-question replicate averaging (`k=3–5`, N=unique queries!).
  - Multiplicity: Intersection-Union across mandatory Tier 1–5 gates at α=0.05 each; Šidák / Holm-Bonferroni across `K>1` competing candidates!
  - Rejection Tiers 0–5: G0 (`INCOMPLETE_RUN`, `ARTIFACT_MISMATCH`, `CACHE_DISCIPLINE`), G1 (`SCHEMA_VALID` <99.5%, `QUOTE_EXACT` <99.0% or fabricated>0, `CROSS_BRANCH_LEAK` >0.5%, `CONTRADICTION` >1.0%), G2 (`STRICT_FAITH_NI` −2.5 pp, `COMPLETENESS_NI` −2.0 pp, `ABSTAIN_RECALL_NI` −3.0 pp / cat −5.0 pp, `FALSE_REFUSAL_CAP` +2.0 pp, `PARAM_LEAK_CAP` +1.5 pp), G3 (`SLICE_REGRESSION` >4 pp or LCB≤−5 pp, `UNSEEN_GAP` >2 pp), G4 (`JUDGE_YOUDEN_J` <0.70 / `q0`<0.75 / ΔJ, `AUDIT20_BLINDSPOT`), G5 (`COLD_EFFICIENCY`: cold p95 + unit cost + `cost_per_strict_pass_usd`).
- **4 Append-Only Schemas**: `eval_dataset.jsonl`, `run_records.jsonl` (aligned w/ OTel `gen_ai.*`), `human_audit.jsonl`, `experiments.csv` (78 columns; **preserve empty NULLs on aborted/errored runs — never coerce to 0!**; trailing row SHA-256).
- **Pragmatic tension to remember for our take-home**: Solo engineer + <$30 budget! Full `m=200` double-rated human calibration per model & `N=600 × k=3` across many runs won't fit strictly as-written without adaptation — **keep the exact methodology & statistical honesty**, right-size N / judge spend cleanly when we plan!

---

## Doc 6 — TurboQuant Systems Engineering Audit (32 pp) — raw read

- Headline vs reality (Dec 2026): Google's March 2026 blog claimed *"6x smaller, 8x faster, zero accuracy loss"*. Actual production reality:
  - Compression: **2.2×–3.5×** on 36L dense (4 boundary layers skipped); **2.4×–3.7×** on 48–80L.
  - Throughput: **0.66×–0.80× BF16** on H100 vLLM; **0.51×–0.65×** on A100! (Exception: AMD MI355X FlyDSL custom kernel hit 1.63× vs FP8 when FP8 suffered cache thrashing: 5.3%→67.7% hit rate, P50 TTFT 13.9s→0.89s!)
  - Default on modern GPUs stays **`--kv-cache-dtype fp8`**: 2.0× capacity, 100–103% BF16 offline throughput, 2× faster burst TPOT, **~1.3s burst p99 TTFT vs ~17s BF16** (and <3.5s TQ)!
  - **No public benchmark reports p95 latency** for TurboQuant vs FP8 (only p99 TTFT/TPOT and P50 TTFT).
- Why naive block-wise affine KV quant hurts:
  1. Per-block FP16 scale+zero metadata tax: at group size 32, +32 bits → nominal 4-bit = **5.0 effective bits/elem** (4.25 at group 128).
  2. Persistent key outliers (and Layer-0 `k_proj.bias` shared offsets carrying **53–78% of key energy**!). Mean K/V norm ratios: GPT-2 6×, Qwen2.5-7B **106×**, Qwen2.5-0.5B **1,274×**.
- **6 divergences between paper (`arXiv:2504.19874`) and shipped engines**:
  1. Dense random orthogonal `Π` (`O(d²)`) → **FWHT** (`O(d log d)` butterfly + random signs; Qwen3 kurtosis 900 → 2.9).
  2. **1-bit QJL Stage-2 DROPPED** in vLLM, TRT-LLM, Qdrant, AMD ROCm, llama.cpp forks (amplifies softmax variance: +6.5% vs +1.1% PPL on GPT-2; compounds across offload round-trips!). Replaced by centroid norm renormalization (`_nc`) or RaBitQ/EDEN renorm.
  3. Symmetric K/V → **asymmetric** (vLLM: WHT+Lloyd-Max K, uniform V; `vllm-metal` reverses it!).
  4. Outlier-channel splitting (2.5/3.5-bit) → **dropped online** (irregular gather/scatter breaks coalesced 128-bit HBM loads); retained only in TRT-LLM Cold Pages.
  5. Uniform all-layer quant → **skip first 2 + last 2 layers in BF16** (omitting drops Qwen3-4B GSM8K ~30 pts and collapses Qwen2.5-7B **80.2% → 0.0%**!).
  6. Per-head scalar indices → **SoA Pair-LUTs** / block size 32.
- **Note paper arithmetic slip flagged in Doc 6**: verify in Doc 9 (`TurboQuant.pdf` Sec 4.3)! Writes `(32×3 + 96×2)/128 = 2.5` (actually `2.25`; adding two 16-bit norms gives `2.50`).
- **Academic critiques**:
  - Ben-Basat, Vargaftik, Mitzenmacher et al. (`arXiv:2604.18555`): `TurboQuant_mse` is a degenerate case of **DRIVE (NeurIPS 2021) / EDEN (ICML 2022)** with `S=1`. Single-pass unbiased EDEN variance = `π/2 - 1 ≈ 0.57` vs QJL `π/2 ≈ 1.57` (2.75× lower!) → 2-bit EDEN beats 3-bit `TurboQuant_prod`!
  - Gao, Long et al. (`arXiv:2604.19528`, VecDB@VLDB 2026): TurboQuant compared single-core Python RaBitQ vs A100 GPU TurboQuant; released code ran ~2 orders of magnitude slower on A100; under symmetric HW, RaBitQ beat TQ in ANN recall; KV-cache NIAH tied within 0.002.
- **Engine support matrix (Dec 2026)**:
  - **vLLM** (PR #38479, v0.20–v0.36): `turboquant_k8v4`, `4bit_nc`, `k3v4_nc`, `3bit_nc`. Standalone Triton backend (not FlashAttention). Hybrid GDN gets **0 boundary skips**! MLA unsupported. `k8v4` broken on A100 sm80 (**91.0% → 3.5% GSM8K!**). Spec-decode (MTP/ngram) on hybrids silently corrupts tokens (#40831, #53180)! FA-2 prefill crashes on `head_dim=512` (Gemma 4 global!).
  - **`vllm-metal`**: Apple Silicon only, MLA unsupported.
  - **TRT-LLM**: `ColdPageQuantizationCompressionConfig` — GPU hot cache stays uncompressed; cold Host/NVMe offload only! Supports MLA (splits 576 → 256+256+64).
  - **`llama.cpp` upstream**: **REJECTED** PR #21089 (Jun 2, 2026)! Merged **Hadamard rotation only** (PR #21038, disables silently if `head_dim % 64 != 0`). RTX 3090 test: mainline `q4_0 + Hadamard` matched `turbo4` tail precision (89.84% vs 89.13%) while prefilling **21% faster** (855 vs 705 tok/s)!
  - **Ollama & LM Studio**: NOT supported (Ollama PR #15505 closed May 30, 2026).
  - **SGLang**: unmerged/closed PRs; roadmap pivoted to FP8/NVFP4/OSCAR/KVarN.
  - **PyPI `turboquant` 0.2.0**: **memory-doubling bug** (116.9 vs 75.1 MiB — keeps dequantized copy resident!).
  - **Qdrant v1.18+**: production hybrid TQ + RaBitQ renorm + P-Square anisotropy calibration, **no QJL**! At 4-bit (8× vs FP32): 0.952–0.973 Recall@10 (+22.7 pts vs QJL on anisotropic datasets!). FAISS (#5170) & Milvus prefer RaBitQ (`IVF_RABITQ`).
- **Why NIAH lies & 3-bit collapses** (critical link to our RAG task!):
  - Qwen3-4B `3bit_nc`: **100% NIAH**, **-18 pts GSM8K** (0.900 → 0.720).
  - **128K multi-key retrieval** (similar distractors — just like K8s docs RAG!): 3-bit keys dropped **Llama-3.1-8B 68%→33%** and **GLM-4.6V-Flash 84%→22%**, while single-needle stayed ≥97%!
  - Qwen3-30B-A3B 256K MRCR: BF16 45.8%, FP8 43.1%, k8v4 43.0%, 4bit-nc 42.3%, k3v4-nc 33.5%, 3bit-nc 31.2% (~30% rel drop!).
  - 2-bit unusable everywhere (+83% PPL, 41.47% tail precision breaking JSON/tool calls).
- **Pre-RoPE Key Offset Collapse** (`arXiv:2612.19709`, PRO-KV, Dec 2026): subtracting post-RoPE mean worsens accuracy! Shared pre-RoPE `k_proj.bias` offset causes 80.2%→0.0% GSM8K on Qwen2.5-7B (even uncalibrated FP8 dropped MATH-500 73.5%→1.5%!).
- **Other silent bugs**: vLLM prefix-cache drop before PR #67789 (lost first 477 tokens, −13% to −25% accuracy); continuation-prefill crash #41726 on Qwen3.5-9B.
- **Exact takeaway for our take-home**: TurboQuant is a **textbook "investigated & rejected (with evidence)"** candidate for our workload! Look at the write-up deliverable prompt in the Brief: *"what you threw away and why"*! (Though we shouldn't assume we'll throw it away without citing real relevance — it directly fails Doc 6's matrix for short/medium-context API, local 8 GB llama.cpp, hybrid/SWA/MLA models, AND multi-key verbatim quote recall!)

---

## Doc 7 — PolarQuant (arXiv:2502.02617v1, 4 Feb 2025, 22 pp) — raw read

- Authors: Insu Han, Praneeth Kacham, Amin Karbasi, Vahab Mirrokni, Amir Zandieh (KAIST / Google Research / Yale).
- Core idea: apply random preconditioning → recursive 2D polar coordinate transform (`log2 d` levels → `d-1` angles + 1 radius) → quantize angles (NO per-block min/max/scale/zero-point needed!).
  - Lemma 2: for `x ~ N(0, I_d)`, radius and all angles across all levels are **independent**, and for `ℓ ≥ 2`, `f_Ψ^(ℓ)(ψ) ∝ sin^(2^(ℓ-1)-1)(2ψ)` on `[0, π/2]` concentrating sharply around `π/4` (`Var = O(1/√d)` in Lemma 1, actually `O(1/d)` in Appendix Lemma 3 proof line `C''/(d-1)` — tiny discrepancy between statement and proof!).
  - Implementation caveat (p. 6 footnote): theory assumes i.i.d. Gaussian sketch `S`, while implementation uses orthogonal random rotation `P` (`P^T P = I`), which preserves norms/inner products exactly while removing coordinate independence.
- Practical config (Sec 4.1): truncate recursion at `L = 4` levels → per 16-coord block: 1 FP16 radius + 8 L1 angles (4-bit, `[0,2π)`) + 4 L2 + 2 L3 + 1 L4 (2-bit, `[0,π/2]`) = `16+32+8+4+2 = 62 bits` → **`62/16 = 3.875 bits/coord`** (~4.13× vs FP16; Doc 7 abstract says "over ×4.2" referencing theoretical `b=3, d=128`: `4.008×` in Sec 4).
- Empirical results (`Llama-3.1-8B-Instruct`, 1× RTX A6000 48GB; **NOTE: newly generated decode-stage KV kept in FP16!**):
  - NIAH (4K–104K, 0.25× mem): Exact 0.995, SnapKV 0.858, PyramidKV 0.891, KIVI 0.984, **PolarQuant 0.991**, PolarQuant-R 0.990.
  - LongBench-V1 avg: Exact 48.63, KIVI 46.70, PolarQuant 48.11, PolarQuant-R (offline) 48.29, PolarQuant-R (online) **48.37**.
  - Runtime (n=16,384 prefill, 1,024 gen tokens):
    - Exact (16-bit): **2.934 s prefill / 38.374 s gen**
    - KIVI: 3.590 s / 49.564 s
    - `PolarQuant-R (online)`: **11.633 s (3.96× slower!) / 44.448 s (+15.8% slower!)**
    - `PolarQuant-R (offline)`: **3.364 s (+14.7% slower) / 44.097 s (+14.9% slower)**
    - Note: beats KIVI by ~14% in generation, but **slower than Exact FP16**! And didn't test multi-needle/multi-key or reasoning!
- Connection to our notes: confirms Doc 6's verdict completely — PolarQuant is slower than FP16 at 16K context on single-GPU tests due to recursive trig (`tan^-1`, `cos`, `sin`) and k-means codebook fitting, and keeps decode KV in FP16! Also note: PolarQuant ≠ TurboQuant (TurboQuant drops polar coords entirely!).

---

## Doc 8 — QJL (arXiv:2406.03482v2, 18 Jul 2024, 13 pp) — raw read

- Authors: Amir Zandieh, Majid Daliri, Insu Han.
- Core estimator: `H_S(k) = sign(Sk) ∈ {-1,+1}^m`; asymmetric inner-product estimator `Prod_QJL(q, k) = (√(π/2)/m) * ||k||_2 * <Sq, H_S(k)>`.
  - Unbiased (`E_S[Prod_QJL(q,k)] = <q,k>`, Lemma 3.2) because decomposing `q` into parallel + orthogonal components to `k` yields folded-normal `E[|s^T k|] = √(2/π) ||k||` (canceling `√(π/2)`) and independent zero-mean orthogonal residual!
  - Why asymmetric matters: quantizing BOTH `q` and `k` gives unbiased angle, but `cos(angle)` is nonlinear → biased dot product!
  - Bernstein distortion bound (Lemma 3.5): `m ≥ (4/3) * ((1+ε)/ε²) * log(2/δ)`.
  - Theorem 3.6 (KV cache softmax distortion): requires bounded norms `max ||k_i||_2 ≤ r, ||q_n||_2 ≤ r`, `m ≥ 2r² ε⁻² log n` → `(1 ± 3ε) Score(i)`.
    - **Key link to Doc 6**: When `r` explodes (e.g., Qwen2.5-7B `||k|| ≈ 274`!), `r²` blows up required `m` — and softmax amplifies QJL variance!
  - Typo noticed in Algorithm 1 line 6: writes `ν_i` instead of `ν_j`.
- Practical implementation tweaks (Sec 4.1):
  - **Outlier splitting**: separates persistent fixed outlier channels in deeper layers into an independent higher-bit QJL sketch!
  - **QR-orthogonalized JL matrix `S`**: Gaussian matrix orthogonalized via QR decomposition (again departs from pure i.i.d. Gaussian theory).
  - **Value cache**: standard per-token integer quantization (NOT QJL).
  - Hence "1-bit QJL" actually runs at **3 bits per FPN** overall (>5× memory reduction vs FP16)!
- Empirical scope & limitations:
  - `longchat-7b-v1.5-32k` on 6 LongBench QA datasets (max 31,500 tok): F1 beats KIVI on most; FP16=20.79..42.83, QJL=21.83..41.52.
  - LM-eval short tasks (`Llama-2-7B`, `Llama-3-8B`): near-baseline accuracy.
  - **Timing benchmark caveat (Fig. 3)**: measures a **single attention layer** (not full end-to-end model throughput/latency!), on A100 80GB. No multi-needle, reasoning, or JSON extraction tests!
- Note also: in QJL's Fig. 2 (`Llama-2`), Layer 0 showed "no significant outlier patterns" — contrast with Doc 6's Dec 2026 finding (`PRO-KV`, `arXiv:2612.19709`) where Layer 0 `k_proj.bias` in **Qwen2/2.5** carries 53–78% of key energy! Model-family dependence is huge!

---

## Doc 9 — TurboQuant (arXiv:2504.19874v1, 28 Apr 2025, 25 pp) — raw read

- Authors: Amir Zandieh, Majid Daliri, Majid Hadian, Vahab Mirrokni (Google Research / NYU / Google DeepMind).
- Two algorithms in **rotated Cartesian space** (completely drops PolarQuant's polar coordinates/trig!):
  1. **`TurboQuant_mse`** (Alg 1): random orthogonal rotation `Π` (via QR on Gaussian) → each coord marginally follows scaled Beta `f_X(x) ∝ (1-x²)^((d-3)/2) → N(0, 1/d)` → 1D Lloyd-Max scalar codebook (`2^b` centroids; `b=1: ±√(2/π)/√d`, `b=2: ±0.453/√d, ±1.51/√d`). Theorem 1: `D_mse ≤ (√(3π)/2) * 4^-b ≈ 2.72 * 4^-b` (for `b=1..4`: `0.36, 0.117, 0.03, 0.009`).
     - Entropy coding note (p. 11): `b=4` centroid entropy ≈ 3.8 bits (~5% extra savings); skipped for speed/simplicity.
  2. **`TurboQuant_prod`** (Alg 2): `b-1` bits of `TurboQuant_mse` → residual `r = x - x̃_mse` → 1-bit QJL (`sign(S r)` + scalar `γ = ||r||_2`). Unbiased inner product! Theorem 2: `D_prod ≤ (√(3π²)/2) * (||y||²/d) * 4^-b` (for `b=1..4`: `1.57/d, 0.56/d, 0.18/d, 0.047/d`).
     - Why needed: at `b=1`, `TurboQuant_mse` shrinks inner products by `2/π ≈ 0.637`!
  3. **Lower Bound** (Theorem 3, Shannon SLB + Yao minimax): `D_mse ≥ 4^-b`, `D_prod ≥ (1/d)*4^-b` → within ~2.7× factor (1.45× at `b=1`).
- **Primary-source quirks/errors verified directly in PDF**:
  - p. 12: writes `E[||r||] = √C(f_X, b-1)` (omits factor `d`).
  - p. 18 Sec 4.3: **confirmed arithmetic slip** `(32×3 + 96×2)/128 = 2.5` (actually `2.25`; adding two 16-bit norms gives `2.50`).
  - p. 19–20 NNS: **confirmed hardware mismatch** — paper literally notes RaBitQ ran on CPU (597–3957s) vs TurboQuant on A100 GPU (0.0007–0.0021s)!
  - p. 20 Table 1 caption omits `Ministral-7B-Instruct` (likely typo for Mistral-7B-Instruct), AND note typo `deinfed`, `Optimzied`, `hyeprsphere`, `distribtion` in v1.
  - **No end-to-end KV-cache serving latency/throughput benchmark exists** anywhere in the paper!
  - Evaluates only single-needle NIAH (`Llama-3.1-8B-Instruct`, 0.997 vs 0.997 exact) + LongBench-E (3.5-bit = 50.06 vs 50.06 full; 2.5-bit = 49.44) + NNS (DBpedia 1536/3072, GloVe 200). Does quantize streaming decode tokens (unlike KIVI/PolarQuant).

---

## Cross-Document Open Questions & Tensions (for future verification, NOT a plan)

1. **Branch naming vs brief wording**: Brief says *"four most recent minor versions of Kubernetes"* + *"release branches of the kubernetes/website repository"*. Docs 2/3/5 flag `main` (`v1.38`) + `release-1.37`, `1.36`, `1.35` vs literal `release-1.34..1.37` (which includes EOL 1.34 and drops active 1.38). Verify live `git ls-remote` and `hugo.toml` `[[params.versions]]`!
2. **`verification_surface` tension**: Brief checks quotes against `kubernetes/website` release branches → favors `raw_git_blob` (and citing `feature-gates/*.md` / `content/en/examples/*` when dynamic shortcodes hold the fact). Doc 5's illustrative fixture CSV showed `hugo_expanded_markdown` — don't blindly copy that!
3. **Unverified Dec 2026 claims**: Live K8s versions, exact `git diff --stat` churn across the 4 branches, live API slugs/pricing/cache-read discounts (DeepInfra, Inference.net, etc.), and local hardware (`nvidia-smi` / VRAM / RAM) all need direct measurement before any decisions.
4. **Full-week scope vs enterprise-spec scope**: Doc 5 (`N=600`, `m=200` dual-rated per model, 78-col CSV) is designed for a team. We have **one full week** (much richer than 6–8 hrs!), yet still **1 human grader** and **<$30 total model+hosting spend** — so later we'll need to decide the exact sweet-spot sample sizes, judge family isolation, and local vs serverless experiments inside $30.
5. **What role do the KV-cache papers play?** All 4 (Docs 6–9) converge cleanly: **TurboQuant/PolarQuant/QJL are NOT a win** for our workload (short/medium context, hybrid/SWA/MLA MoEs or 8 GB llama.cpp, multi-key exact verbatim quote recall, no p95 advantage over FP8 / mainline Hadamard `q4_0`/`q5_0`). Understanding them deeply prevents chasing a hyped dead end AND gives rock-solid evidence if discussing rejected levers / constraint changes (e.g., massive concurrent 128K multi-turn self-hosted cluster!).
6. **Subtle SQLite details across Docs 2 & 3**:
   - External-content FTS5 (`content='chunks'`) MUST have sync triggers (or rebuild) + strict query term quoting (avoiding the 1,911/1,911 crash!) + `OR`-joined terms + dual `code_exact` / `prose_en` columns.
   - SHA-256 of raw UTF-8 bytes ≠ Git SHA-1 blob object ID (`"blob <len>\0" + bytes`).
   - Exact substring quote verification needs to handle both full-line ranges AND intra-line spans without fuzzy matching.

---

## Doc 10 — Qdrant v1.21.0 Storage and Retrieval (31 pp) — raw read

- Written specifically for **Qdrant v1.21.0** (released Dec 21, 2026 — exact version running in our local Docker container!).
- **Recommended architecture**:
  - **4 isolated single-shard collections** (`k8s_v1_35..k8s_v1_38`) — or 1 collection with 4 custom shard keys (`shard_key_selector` per version) if single-RPC cross-branch diffs are required.
  - **Why NOT 1 shared collection + `is_tenant: true` filter**:
    - BM25 IDF skew (modeled 18k/branch, 72k total on 1 shard): stable common `Pod` +0.00%, stable rare `--audit-policy-file` +0.59%, 2-branch API (`PodCertificateRequest` v1beta1/v1) **+9.81%**, 1-branch v1.38-only flag **+17.49%**! (`params.idf` scopes scoring per query, but silently falls back if omitted and doesn't filter!)
    - **`require_tenant_filter: true` (v1.21.0 PR #11389) gaps** (14-request probe): blocks unscoped `query/scroll/count/facet` (400) and prefetch-only tenant filter (400), **BUT returns 200 (unchecked!) on** `match.any: ["v1.35","v1.38"]`, `retrieve` by point ID, `delete` by filter, `set_payload`, and `upsert`!
    - EOL delete triggers collection-wide vacuuming vs instant `DELETE /collections/k8s_v1_35`!
    - `full_scan_threshold_kb` (default 10,000 KB): at 1,024 dims covers **2,500 float32 / 5,000 turbo16 / 10,000 turbo8 / 20,000 turbo4** vectors → exact SIMD scan automatically!
- **Named vectors (never unnamed!)**: up to 1,000 named vectors/collection; add/remove in place since v1.18 (`create_vector_name`).
  - Primary: `dense` (e.g. 1,024d `Cosine`, `datatype: "turbo8"` or `"turbo16"`, `memory: "cached"`). Note `Cosine` pre-normalizes on upload; use `Dot` if unnormalized vectors must be read back verbatim!
  - Optional stage-2: `colbert` (96–128d `Cosine`, `multivector_config: {comparator: "max_sim"}`, `datatype: "turbo4"`, `m: 0`, cold) — 8×–9× smaller than FP32 (1,619 MB vs 8,264 MB disk at 72k!).
  - Optional learned sparse: `splade` (omit `Modifier.IDF`; only add if eval proves conceptual vocabulary mismatch dense+BM25 misses).
- **Deterministic point IDs**: `uuid5(NS, f"{branch}|{rel_path}|{section_anchor}|{chunk_ordinal}")`. Edge case: if edited doc shrinks 10→7 chunks, delete old points matching `doc_path` (or `commit_sha != target_sha`) so ordinals 7..9 aren't orphaned!
- **Dual payload schema**:
  - `raw_text`: **unindexed, `memory: cold`** (verification surface — never index!).
  - `indexed_text`: `text` (**`tokenizer: "code"`**, `scoring: {type: "bm25"}`, `phrase_matching: true`, **`enable_hnsw: false`**, no stemmer/stopwords), pinned.
  - `extracted_identifiers`: `keyword` array (`enable_hnsw: false` if filter-only) for exact `--flags`, `certificates.k8s.io/v1beta1`, Kinds!
  - `doc_path`, `canonical_url`: `keyword` with `prefix: true` (fast prefix filtering).
  - `aliases`: `keyword` array (`enable_hnsw: false`) for moved URLs (`disableAliases = true` in `hugo.toml` compiles front-matter `aliases:` into Netlify `_redirects`!).
  - `version, content_type, api_group, api_version, feature_stage`: `keyword` (**create ALL payload indexes before ingesting**!).
  - `feature_stages`: array of objects → Qdrant v1.20 **per-element nested payload index** (`nested: "feature_stages"`, 7×–38× faster!).
  - `commit_sha, content_sha256, prev_chunk_id, next_chunk_id, source_line_start, source_line_end`: cold metadata (prev/next supports adjacent-chunk quote stitching!).
  - `strict_mode_config: { enabled: true, unindexed_filtering_retrieve: false }` (fail fast with HTTP 400 on unindexed filter).
- **Memory tiers (`pinned`, `cached`, `cold`, v1.19+)** supersede deprecated `on_disk`, `always_ram`, `on_disk_payload`:
  - Dense vectors & payload storage reject `pinned` (only `cached` or `cold`).
  - Illustrative 72k-chunk / 1,024d / m=16 / 3.5 KB payload (w/ 1.2× headroom):
    - `float32 (cached) + Native BM25`: **634.6 MB RAM / 923.0 MB disk**
    - `turbo16 (cached) + Native BM25`: **465.8 MB RAM / 754.2 MB disk**
    - **`turbo8 (cached) + Native BM25` (recommended)**: **381.5 MB RAM / 669.9 MB disk**
    - Avoid cold-original + pinned secondary quant (`bits4`: 339.3 MB RAM / 965.2 MB disk — saves only 42 MB RAM, adds 295 MB disk, risks **130× latency spike**: 0.3 ms → 39.1 ms on disk eviction!).
  - `storage.performance.io_uring: auto` on Linux; **avoid `hnsw_config.inline_storage: true`** when HNSW is in RAM (overrides `vectors.memory: cold`!).
- **Storage datatypes (`turbo16` / `turbo8` / `turbo4`) vs secondary quantization**:
  - `turbo16` (2 B/dim): 7.5× lower recon error than FP16, matches FP32 Recall@10 within 0.001, 0.81×–0.83× FP16 latency.
  - `turbo8` (1 B/dim): 4× smaller, 1.1×–2.4× faster than FP16, matched/beat FP32+SQ8+rescore on 10/11 datasets!
  - `rescoring_strategy: "auto"` (v1.21.0 default on new collections; patch older ones without rebuild).
- **v1.21.0 runtime mechanics & traps**:
  1. **PiPNN (`indexing_algorithm: "auto"`)**: only activates on segments ≥**30,000 points** built from scratch → sub-30k per-branch collections fall back to classic HNSW controlled by `indexing_effort` (`low/medium/high/xhigh` → `ef_construct` `64/100/200/400`; set `"high"` for small K8s branches!).
  2. **`enable_hnsw: false` edge case (CRITICAL in v1.21.0!)**: even with `m: 0`, Qdrant may still build a main HNSW graph if a full-text or multi-valued payload index exists → set `enable_hnsw: false` explicitly on `indexed_text` and auxiliary keyword indexes!
  3. **Balanced Segment Merges** + **Capped Payload Links** (use `acorn: {enable: true}` for multi-field AND filters or common full-text terms above `full_scan_threshold_kb`).
  4. **Write guards**: rejects `NaN`/`±Inf` in vectors & RRF weights (HTTP 400); nesting cap 100 (payload) / 64 (prefetch); `m, payload_m ≤ 2048`, `ef_construct ≤ 10000`.
  5. **Rollback floor**: v1.21.0 collections only roll back to **≥ v1.20.2**!
  6. **Client**: `qdrant-client v1.21` drops Python 3.10 & removes `orjson` extra (`CVE-2026-111182`). Use `prefer_grpc=True` (+ `protobuf >= 6.30` for ~3× faster Python gRPC writes).
  7. **Bulk ingest**: set `optimizers_config: {indexing_threshold: 0}` during initial load into staging collection, then restore `10000` (KB, not points!) and verify `status == "green"` before alias swap!
  8. **NEVER mutate `indexed_text` via `set_payload`** without re-upserting its dense vector (silent BM25/dense divergence!).
  9. **Snapshot v1.21.0**: `wait=false` async snapshot create/delete (202 Accepted), `service.enable_snapshot_url_recovery: false` (SSRF guard).
- **Native BM25 & tokenizer gotchas**:
  - Over gRPC, ALWAYS specify `tokenizer` explicitly on BM25 text indexes.
  - Per-query `k` (default 1.2) and `b` (default 0.75 — lower to `0.4–0.5` on long CLI/API flag tables!).
  - **`code` vs `word` tokenizer**: `code` splits `PodCertificateRequest` into `["pod","certificate","request","podcertificaterequest"]` (keeps intact token too!). **BOTH** split on `-` (`--feature-gates` → `["feature","gates"]`) → add `phrase_matching: true` + `extracted_identifiers` keyword array! Verify `v1beta1` tokenization live on v1.21.0!
  - **Filter bug trap (#11259)**: `match.any` / `match.except` on a `text` index DO NOT tokenize (exact whole-string equality!). Use `match.text` / `match.text_any` / `match.phrase` on text indexes; `match.value` / `match.any` on keyword indexes.
  - **`max_sparse_dims` (v1.21.0, SEISMIC)**: only for wide learned sparse vectors (e.g. `max_sparse_dims: 128` on SPLADE/Granite-30M retains ≥95% top-10 recall, 1.4×–2.6× faster p99).
- **Universal Query API (legacy `/search`, `/recommend`, `/discover` removed in v1.19.0!)**:
  - `query_batch_points` adds `"on_error": "fail_query"` (v1.21.0).
  - Avoid 3 silent hazards: (1) root vs nested fusion placement (1 shard/branch makes them identical), (2) NEVER put dense `score_threshold` on root RRF/DBSF, (3) prefetch `limit >= root.limit + root.offset`.
  - **RRF** (Qdrant default `k=2`, note Cormack 1-based `k=60` = Qdrant `k=61`; `1/w_r` inside denominator so scaling weights changes rankings!) vs **Weighted DBSF (v1.21.0, PR #11760)** (`DbsfQuery(dbsf=Dbsf(weights=[...]))`, unclipped `μ ± 3σ` preserves rare-identifier BM25 spikes — benchmark both!).
  - **`with_prefetch_scores: true` (v1.21.0, PR #11876)**: returns per-leg pre-fusion scores (`point.prefetch`). **Killer abstention trigger**: high dense (0.84) + `None` on BM25 & `extracted_identifiers` for a query naming a CLI flag/API version → fallback phrase lookup or abstain!
  - **Stage-2 reranking ladder**: (1) FormulaQuery boost (no extra model), (2) ColBERT `MAX_SIM` `turbo4` `m=0`, (3) cross-encoder (`jina-reranker-v2-base-multilingual`, 1,024-tok code-trained, +0.047 to +0.135 nDCG@10 — beware 512-tok truncation on long YAML!).
- **Subtle tension caught vs Brief**: Doc 10 says put Hugo-expanded prose into `raw_text` (to match rendered `"Stable since Kubernetes v1.37"`), **whereas** Candidate Brief says *"We check quotes against the release branches of the kubernetes/website repository"*! Keep **unmodified raw Git bytes** in `raw_text` if graders verify against raw `.md` files in Git (and cite `feature-gates/*.md` / `examples/*.yaml` directly!).
- **Note about `data/raw/` user edits**: user already flattened `data/raw/{main,release-1.37,release-1.36,release-1.35}/{docs,examples}` (no `hugo.toml` inside them now), so keep that in mind when writing ingestion!

---

## Doc 11 — Qdrant Docs RAG Empirical Findings (33 pp) — raw read

- **Direct match to what we just measured live!**
  - `turbo8` raises Qdrant's default `10,000 KB` `indexing_threshold` from 1,667 pts/seg (1536d FP32) to 6,667 pts/seg (1536d `turbo8`) — leaving 4–8 segment K8s collections on exact SIMD full scan (`indexed_vectors=0`)! Confirmed live on our 4 collections (`segments=8`, 768d `turbo8`).
  - **Gap filled by our own measurement**: Doc 11 p. 19 says *"no public audit quantifies the exact chunk-duplication ratio across kubernetes/website release-1.35 through main"* — **we measured it**: `51,501 total chunks → 19,013 unique (63.1% dedup savings)` without `[v1.3x]` prefix (vs `5.5%` with prefix!).
- **Section 1 — Chunking, Frontmatter & Breadcrumbs**:
  - `PodCertificateRequest.md` (22 lines, 431 B): body is 1 sentence; ALL lifecycle facts (`stages`, `defaultValue`, `fromVersion`, `toVersion`) live in YAML frontmatter!
  - Spider Cloud Nov 2026 crawl (60 K8s concept pages): raw HTML = **7.43M tokens** (486 KB/page median) vs Markdown = **202K tokens** (11.7 KB/page, **37× smaller!**) → 480 chunks (~8/page, ~272 tok/chunk).
  - Chroma (July 2024): 9 chunkers shifted recall by up to **9 pp** (`LLMSemanticChunker` 0.919, `ClusterSemanticChunker 400` 0.913; `RecursiveCharacterTextSplitter 200/0` strong trade-off; `TokenTextSplitter 250` dropped 0.824→0.771 with 0 overlap).
  - **DocInsights (ACL Anthology 2026, 208 RAG configs, 11,198 Qs)**: chunker-by-retriever sign reversals (LegalBench-RAG Fixed-256: **−2.17pp BM25 vs +0.75pp dense**, interaction +2.92pp).
  - **"Fidelity Before Structure" (`arXiv:2601.00821`, 2026)**: verbatim chunks beat LLM-extracted summaries by **+15.9pp LoCoMo**, **+22.0pp LongMemEval-S**, **77.0pp exact-match gap (91% vs 14%)** at lower cost/correct ($12.5 vs $14.9 per 1k!).
  - **Breadcrumb prepending (`xberg#1393`, Aug 2026)**: helps dense/cross-doc (Anthropic Contextual Retrieval −35%/−49%/−67% top-20 fail; T2-RAGBench +2.8/+2.2pp R@5), **BUT hurts hybrid/BM25** in 4 ways: (1) flattens sibling flag precision (`kube-apiserver > Options`), (2) doesn't fix stranded headings, (3) corrupts byte/line offsets if mutating `chunk.content`, (4) risks LLM citing synthetic prefix + 512-tok silent tail truncation! Fix: keep `raw_text` immutable; separate `heading_path`.
- **Section 2 — Hybrid Retrieval, Fusion & Reranking**:
  - **T2-RAGBench (23K Qs)**: BM25 beat `text-embedding-3-large` except R@20; hybrid RRF beat both (+8.1pp R@5). **HyDE regressed** (fabricates plausible wrong numbers!).
  - **RepoPremium (`arXiv:2611.20455`, Nov 2026, 539 code Qs)**: whole-file BM25 beat dense code encoders on 21–24% of Qs; fixed RRF +0.060 nDCG@10; none of ~30 learned routers beat fixed fusion!
  - **Qdrant 5-dataset benchmark**: default `RRF k=2` beat single retriever on 4/5 (+0.0156..+0.0311 nDCG@10, +0.60..+1.47 ms), trailed slightly on DBPedia (−0.0039).
  - **DocInsights + "The Fusion Tax" (`arXiv:2610.30612`)**: adding BM25 via RRF is NOT an unconditional win (degraded FinanceBench/LegalBench-RAG; pooled +0.91 CI crossed zero).
  - **CRITICAL `RRF k=2` finding**: switching `k=2 → k=61` **flipped #1 on 202/480 queries (42.1%)**! `k=2` caused **12.5% score ties** vs 2.8% (`k=61`) and **0% (`DBSF`)**! JurisBoost (22 Qs): `k=2→10` lifted Top-1 45.5%→63.6%; weighting BM25 `[0.6, 1.4]` lifted to 68.2%.
  - **`DBSF`** (parameter-free) beat `RRF k=2` on 3/5 Qdrant benchmarks; T2-RAGBench convex fusion (`α=0.5`) beat RRF `k=60` and `k=10` (0.726 vs 0.695/0.716). Note: optimal fusion weights don't track standalone rankings!
  - **Reranking**: DocInsights: **ONLY component with zero domain sign reversals** (`+5.74` to `+8.76pp`). AIMultiple (Dec 2026, 321 Qs): Cohere 5 Fast (+0.2974 nDCG@10 @ **$0.36/1k**) matched Cohere 4 Pro (+0.3063 @ $4.25/1k, **11.7× cheaper**!). Qdrant CodeSearchNet: `jina-reranker-v2` (1,024-tok, code-trained) beat tuned fusion **+0.135 nDCG@10** (100% held-out).
  - **ColBERT vs Cross-Encoder concurrency**: ColBERT `23 ms p50 @ 40 QPS` vs cross-encoder `p99.9 > 21s`!
  - **4 Reranker failure modes**: (1) wins evaporate vs *tuned* fusion (WANDS −0.008), (2) 512-tok silent truncation on long YAML/flags (`MiniLM-L-6`, `bge-reranker-base`), (3) domain mismatch (ACARe/BRIGHT 9/64 cells regressed), (4) uncalibrated cross-query scores (Kapa.ai July 2026: listwise LLM grader pruned **~68%** chunks, kept **~96%** recall, **−34%** cost at +0.7s).
  - **More Qdrant v1.21.0 bugs/pitfalls**: `#11502` (RF=2 majority consistency collapsed sparse IDF), `qdrant-client#1680` (local RRF helper mutates `ScoredPoint.score` in place), `#4937` (payload filters shift RRF ranks to 0.5–1.0 past root threshold), `#12319` (`>=` vs `>` mismatch on `score_threshold`), `#12104` (unrescored BQ returns Hamming dot products outside `[-1,1]`), `#5703` (custom delimiters unimplemented).
- **Section 3 — Multi-Version Drift & Isolation**:
  - **ScaleOps kubeadm `v1.38.0-rc.0` audit**: **30 feature gates removed in v1.38** (incl. `InPlacePodVerticalScaling`, `NodeSwap`, `DynamicResourceAllocation`, `NFTablesProxyMode` — referencing a removed gate breaks component startup!). Verify live against our cloned `main` vs `release-1.37`!
  - **Fiscal-FR-Bench (Cymbler 2026, 32,436 article-versions)**: static current-version RAG = **2.7% strict accuracy** (0% date-applicable!) vs **98.3%** with versioned index!
  - **TrustRAG (EMNLP 2026)**: even Permission-Aware RAG kept **6.25% stale-citation rate** → version gating must be deterministic & pre-generative!
  - **`veristamp.in` (457K docs)**: per-tenant IDF changed **#1 on ~20%** of filtered queries!
  - **Lightrion (Dec 2026)**: 5 major AOSP releases = 5 dedicated Qdrant collections in production (range-compressed `release_tags` cut payload tokens ~85%).
- **Section 4 — Quote Grounding, NLI & Eval Power**:
  - Unverified citation failure rates: Liu et al. 2023 (51.5% recall / 74.5% prec), ALCE ELI5 (49% incomplete), RAGTruth (43.1% overall, 29.1% QA, 14.5% GPT-4), Tow Center 2025 (>60%, best 37%, Grok-3 94%), Stanford RegLab legal (17–33%), LegalCiteBench (89–99% misleading).
  - **OWASP AISVS Warrant-Strength Monotonicity (198 pairs)**: token/entity verifiers missed "optional/beta→required/stable" inflation **32.8–36.4%**, standard LLM judges **47.2%**!
  - **Hard semantic-invariant guards**: numbers, versions, booleans, negations (`not/never/no`), modal verbs (`must/should/may`), identifiers — raw RapidFuzz passes `false→true` and `v1.36→v1.37` at >95% similarity!
  - **Anthropic Citations API trap**: returns **HTTP 400** when combined with JSON structured outputs (`output_config.format`)!
  - **Local Dual NLI Ensemble (`rag-rack`: `HHEM-2.1-open` 600M + `MiniCheck-Flan-T5-Large` 770M, sentence min-agg)**: **0.844 AUROC / 0.706 F1** on RAGTruth — **matching Claude Sonnet 4.6 Judge (0.846 / 0.707)** at **$0 API cost**!
  - **Base-rate threshold collapse**: Haiku 4.5 F1 collapsed **0.66 → 0.14** out-of-sample (46% train vs 35% test)!
  - **Minimum query-set power (Qdrant 95% CIs on nDCG@10)**: `±0.047` (25 q), `±0.035` (50 q), **`±0.025` (100 q)**, **`±0.018` (200 q)**, `±0.015` (300 q) → **25 queries cannot distinguish real 0.012–0.038 fusion gains from noise!**
  - **External dataset spotted**: `evgenypal/k8s-docs-rag-bench` (`arXiv:2605.28222`, May 2026) — 5,144-pair manually verified K8s docs QA benchmark!











# LOG

## Run 1
**Summary:** Initial retrieval fusion sweep (8 configs, 140 queries, `dbsf` `R@10=0.887`, `Full=0.905`, `UnansWeak=0.083`).

```text
Loaded 140 queries (SHA-256: 27a2ecd277b2...)
Initializing K8sRetriever (EMBED_DEVICE=cpu)...
Providers: ['CPUExecutionProvider']

Running dense_only...
  R@5=0.787  R@10=0.840  Full=0.860  MRR=0.611  nDCG@10=0.640  Purity=0.981  UnansWeak=0.000  FalseWeak=0.000  p50=18.19ms  p95=26.71ms
Running bm25_only...
  R@5=0.837  R@10=0.884  Full=0.897  MRR=0.754  nDCG@10=0.749  Purity=0.981  UnansWeak=0.000  FalseWeak=0.000  p50=16.59ms  p95=21.65ms
Running rrf_k2...
  R@5=0.841  R@10=0.885  Full=0.905  MRR=0.811  nDCG@10=0.779  Purity=0.981  UnansWeak=0.083  FalseWeak=0.000  p50=21.74ms  p95=38.6ms
Running rrf_k10...
  R@5=0.850  R@10=0.887  Full=0.905  MRR=0.826  nDCG@10=0.796  Purity=0.981  UnansWeak=0.083  FalseWeak=0.000  p50=21.86ms  p95=41.51ms
Running rrf_k61...
  R@5=0.833  R@10=0.879  Full=0.897  MRR=0.834  nDCG@10=0.798  Purity=0.981  UnansWeak=0.083  FalseWeak=0.000  p50=21.04ms  p95=37.68ms
Running dbsf...
  R@5=0.848  R@10=0.887  Full=0.905  MRR=0.851  nDCG@10=0.810  Purity=0.981  UnansWeak=0.083  FalseWeak=0.000  p50=22.23ms  p95=39.67ms
Running rrf_k61_nogen...
  R@5=0.729  R@10=0.749  Full=0.767  MRR=0.773  nDCG@10=0.719  Purity=0.981  UnansWeak=0.083  FalseWeak=0.000  p50=23.06ms  p95=36.75ms
Running dbsf_nogen...
  R@5=0.736  R@10=0.758  Full=0.776  MRR=0.792  nDCG@10=0.731  Purity=0.981  UnansWeak=0.083  FalseWeak=0.000  p50=21.03ms  p95=36.46ms

=== SUMMARY TABLE ===
config              R@5   R@10   Full    MRR   nDCG Purity   Flip  UWeak  FWeak     p50     p95
dense_only        0.787  0.840  0.860  0.611  0.640  0.981  0.550  0.000  0.000   18.2ms   26.7ms
bm25_only         0.837  0.884  0.897  0.754  0.749  0.981  0.293  0.000  0.000   16.6ms   21.6ms
rrf_k2            0.841  0.885  0.905  0.811  0.779  0.981  0.150  0.083  0.000   21.7ms   38.6ms
rrf_k10           0.850  0.887  0.905  0.826  0.796  0.981  0.064  0.083  0.000   21.9ms   41.5ms
rrf_k61           0.833  0.879  0.897  0.834  0.798  0.981  0.000  0.083  0.000   21.0ms   37.7ms
dbsf              0.848  0.887  0.905  0.851  0.810  0.981  0.071  0.083  0.000   22.2ms   39.7ms
rrf_k61_nogen     0.729  0.749  0.767  0.773  0.719  0.981  0.143  0.083  0.000   23.1ms   36.8ms
dbsf_nogen        0.736  0.758  0.776  0.792  0.731  0.981  0.157  0.083  0.000   21.0ms   36.5ms

Saved -> /media/nikki/Data/Projects/kim-cc-takehome/eval/retrieval_sweep.json
Appended 8 rows -> /media/nikki/Data/Projects/kim-cc-takehome/eval/experiments.csv
```

## Run 2
**Summary:** Fixed version trailing-period regex, acronym identifier regex, and `explicit_single` weak-match check (`dbsf` `R@10=0.948`, `Full=0.966`, `UnansWeak=0.917`, `FalseWeak=0.164`).

```text
[PASS] router: 7 route modes + identifier extraction (incl. trailing punct & acronym CamelCase)
[PASS] verifier: 10 raw_git_blob cases (exact, norm, cross-branch, flips, splice, missing, short, fabricated)
[PASS] retriever: v1.36=36.1ms, diff=32.4ms, weak_match=True on FakeNonExistentGate999, linked_gates_fetched(CLE)=[], linked_gates_fetched(Swap)=[]

ALL SMOKE TESTS PASSED
Loaded 140 queries (SHA-256: 27a2ecd277b2...)
Initializing K8sRetriever (EMBED_DEVICE=cpu)...
Providers: ['CPUExecutionProvider']

Running dense_only...
  R@5=0.805  R@10=0.900  Full=0.920  MRR=0.613  nDCG@10=0.667  Purity=0.986  UnansWeak=0.000  FalseWeak=0.000  p50=18.34ms  p95=27.37ms
Running bm25_only...
  R@5=0.871  R@10=0.944  Full=0.957  MRR=0.756  nDCG@10=0.777  Purity=0.986  UnansWeak=0.000  FalseWeak=0.000  p50=16.37ms  p95=21.58ms
Running rrf_k2...
  R@5=0.902  R@10=0.943  Full=0.966  MRR=0.803  nDCG@10=0.804  Purity=0.986  UnansWeak=0.917  FalseWeak=0.172  p50=21.42ms  p95=38.43ms
Running rrf_k10...
  R@5=0.902  R@10=0.948  Full=0.966  MRR=0.832  nDCG@10=0.828  Purity=0.986  UnansWeak=0.917  FalseWeak=0.155  p50=21.37ms  p95=37.59ms
Running rrf_k61...
  R@5=0.884  R@10=0.939  Full=0.957  MRR=0.827  nDCG@10=0.823  Purity=0.986  UnansWeak=0.917  FalseWeak=0.155  p50=21.19ms  p95=37.44ms
Running dbsf...
  R@5=0.904  R@10=0.948  Full=0.966  MRR=0.851  nDCG@10=0.839  Purity=0.986  UnansWeak=0.917  FalseWeak=0.164  p50=21.07ms  p95=39.24ms
Running rrf_k61_nogen...
  R@5=0.785  R@10=0.810  Full=0.828  MRR=0.769  nDCG@10=0.745  Purity=0.986  UnansWeak=0.917  FalseWeak=0.181  p50=21.27ms  p95=38.29ms
Running dbsf_nogen...
  R@5=0.792  R@10=0.818  Full=0.836  MRR=0.792  nDCG@10=0.760  Purity=0.986  UnansWeak=0.917  FalseWeak=0.181  p50=20.96ms  p95=37.7ms

=== SUMMARY TABLE ===
config              R@5   R@10   Full    MRR   nDCG Purity   Flip  UWeak  FWeak     p50     p95
dense_only        0.805  0.900  0.920  0.613  0.667  0.986  0.564  0.000  0.000   18.3ms   27.4ms
bm25_only         0.871  0.944  0.957  0.756  0.777  0.986  0.264  0.000  0.000   16.4ms   21.6ms
rrf_k2            0.902  0.943  0.966  0.803  0.804  0.986  0.136  0.917  0.172   21.4ms   38.4ms
rrf_k10           0.902  0.948  0.966  0.832  0.828  0.986  0.057  0.917  0.155   21.4ms   37.6ms
rrf_k61           0.884  0.939  0.957  0.827  0.823  0.986  0.000  0.917  0.155   21.2ms   37.4ms
dbsf              0.904  0.948  0.966  0.851  0.839  0.986  0.086  0.917  0.164   21.1ms   39.2ms
rrf_k61_nogen     0.785  0.810  0.828  0.769  0.745  0.986  0.150  0.917  0.181   21.3ms   38.3ms
dbsf_nogen        0.792  0.818  0.836  0.792  0.760  0.986  0.171  0.917  0.181   21.0ms   37.7ms

Saved -> /media/nikki/Data/Projects/kim-cc-takehome/eval/retrieval_sweep.json
Appended 8 rows -> /media/nikki/Data/Projects/kim-cc-takehome/eval/experiments.csv
```

## Run 3
**Summary:** Added CLI binary+flag lookup, `api_ref` boost, round-robin interleaving, and `exact_ident` weak-match fix (`dbsf` `R@5=0.978`, `MRR=0.916`, `FalseWeak=0.000`, `UnansWeak=0.833`).

```text
[PASS] router: 7 route modes + identifier extraction (incl. trailing punct & acronym CamelCase)
[PASS] verifier: 10 raw_git_blob cases (exact, norm, cross-branch, flips, splice, missing, short, fabricated)
[PASS] retriever: v1.36=31.9ms, diff=24.9ms, weak_match=True on FakeNonExistentGate999, linked_gates_fetched(CLE)=[], linked_gates_fetched(Swap)=[]

ALL SMOKE TESTS PASSED
Loaded 140 queries (SHA-256: 27a2ecd277b2...)
Initializing K8sRetriever (EMBED_DEVICE=cpu)...
Providers: ['CPUExecutionProvider']

Running dense_only...
  R@5=0.909  R@10=0.946  Full=0.955  MRR=0.798  nDCG@10=0.831  Purity=0.979  UnansWeak=0.000  FalseWeak=0.000  p50=23.53ms  p95=28.68ms
Running bm25_only...
  R@5=0.938  R@10=0.978  Full=0.983  MRR=0.816  nDCG@10=0.856  Purity=0.979  UnansWeak=0.000  FalseWeak=0.000  p50=17.71ms  p95=25.75ms
Running rrf_k2...
  R@5=0.958  R@10=0.978  Full=0.983  MRR=0.889  nDCG@10=0.908  Purity=0.979  UnansWeak=0.833  FalseWeak=0.000  p50=22.25ms  p95=37.95ms
Running rrf_k10...
  R@5=0.970  R@10=0.981  Full=0.983  MRR=0.910  nDCG@10=0.927  Purity=0.979  UnansWeak=0.833  FalseWeak=0.000  p50=22.7ms  p95=38.3ms
Running rrf_k61...
  R@5=0.958  R@10=0.972  Full=0.974  MRR=0.903  nDCG@10=0.919  Purity=0.979  UnansWeak=0.833  FalseWeak=0.000  p50=22.85ms  p95=40.1ms
Running dbsf...
  R@5=0.978  R@10=0.983  Full=0.983  MRR=0.916  nDCG@10=0.934  Purity=0.979  UnansWeak=0.833  FalseWeak=0.000  p50=21.74ms  p95=38.55ms
Running rrf_k61_nogen...
  R@5=0.815  R@10=0.825  Full=0.828  MRR=0.770  nDCG@10=0.783  Purity=0.979  UnansWeak=1.000  FalseWeak=0.000  p50=21.59ms  p95=37.32ms
Running dbsf_nogen...
  R@5=0.832  R@10=0.836  Full=0.836  MRR=0.788  nDCG@10=0.801  Purity=0.979  UnansWeak=1.000  FalseWeak=0.000  p50=21.56ms  p95=36.78ms

=== SUMMARY TABLE ===
config              R@5   R@10   Full    MRR   nDCG Purity   Flip  UWeak  FWeak     p50     p95
dense_only        0.909  0.946  0.955  0.798  0.831  0.979  0.293  0.000  0.000   23.5ms   28.7ms
bm25_only         0.938  0.978  0.983  0.816  0.856  0.979  0.236  0.000  0.000   17.7ms   25.8ms
rrf_k2            0.958  0.978  0.983  0.889  0.908  0.979  0.100  0.833  0.000   22.2ms   38.0ms
rrf_k10           0.970  0.981  0.983  0.910  0.927  0.979  0.043  0.833  0.000   22.7ms   38.3ms
rrf_k61           0.958  0.972  0.974  0.903  0.919  0.979  0.000  0.833  0.000   22.9ms   40.1ms
dbsf              0.978  0.983  0.983  0.916  0.934  0.979  0.057  0.833  0.000   21.7ms   38.5ms
rrf_k61_nogen     0.815  0.825  0.828  0.770  0.783  0.979  0.171  1.000  0.000   21.6ms   37.3ms
dbsf_nogen        0.832  0.836  0.836  0.788  0.801  0.979  0.186  1.000  0.000   21.6ms   36.8ms

Saved -> /media/nikki/Data/Projects/kim-cc-takehome/eval/retrieval_sweep.json
Appended 8 rows -> /media/nikki/Data/Projects/kim-cc-takehome/eval/experiments.csv
```

## Run 4
**Summary:** Added exact-flag guard to CLI lookup (`dbsf` `MRR=0.908`, `nDCG=0.928`, `rrf_k10` `Full=0.991`, all hybrid `UnansWeak=1.000`, `FalseWeak=0.000`).

```text
[PASS] router: 7 route modes + identifier extraction (incl. trailing punct & acronym CamelCase)
[PASS] verifier: 10 raw_git_blob cases (exact, norm, cross-branch, flips, splice, missing, short, fabricated)
[PASS] retriever: v1.36=29.6ms, diff=30.2ms, weak_match=True on FakeNonExistentGate999, linked_gates_fetched(CLE)=[], linked_gates_fetched(Swap)=[]

ALL SMOKE TESTS PASSED
Loaded 140 queries (SHA-256: 27a2ecd277b2...)
Initializing K8sRetriever (EMBED_DEVICE=cpu)...
Providers: ['CPUExecutionProvider']

Running dense_only...
  R@5=0.901  R@10=0.938  Full=0.946  MRR=0.790  nDCG@10=0.823  Purity=0.979  UnansWeak=0.000  FalseWeak=0.000  p50=17.47ms  p95=25.29ms
Running bm25_only...
  R@5=0.938  R@10=0.978  Full=0.983  MRR=0.812  nDCG@10=0.853  Purity=0.979  UnansWeak=0.000  FalseWeak=0.000  p50=16.96ms  p95=24.67ms
Running rrf_k2...
  R@5=0.961  R@10=0.976  Full=0.983  MRR=0.870  nDCG@10=0.896  Purity=0.979  UnansWeak=1.000  FalseWeak=0.000  p50=21.93ms  p95=37.94ms
Running rrf_k10...
  R@5=0.974  R@10=0.989  Full=0.991  MRR=0.887  nDCG@10=0.914  Purity=0.979  UnansWeak=1.000  FalseWeak=0.000  p50=20.9ms  p95=37.74ms
Running rrf_k61...
  R@5=0.963  R@10=0.981  Full=0.983  MRR=0.891  nDCG@10=0.914  Purity=0.979  UnansWeak=1.000  FalseWeak=0.000  p50=21.06ms  p95=37.55ms
Running dbsf...
  R@5=0.970  R@10=0.983  Full=0.983  MRR=0.908  nDCG@10=0.928  Purity=0.979  UnansWeak=1.000  FalseWeak=0.000  p50=21.81ms  p95=37.56ms
Running rrf_k61_nogen...
  R@5=0.809  R@10=0.825  Full=0.828  MRR=0.776  nDCG@10=0.785  Purity=0.979  UnansWeak=1.000  FalseWeak=0.000  p50=21.01ms  p95=36.57ms
Running dbsf_nogen...
  R@5=0.832  R@10=0.836  Full=0.836  MRR=0.788  nDCG@10=0.801  Purity=0.979  UnansWeak=1.000  FalseWeak=0.000  p50=20.96ms  p95=36.12ms

=== SUMMARY TABLE ===
config              R@5   R@10   Full    MRR   nDCG Purity   Flip  UWeak  FWeak     p50     p95
dense_only        0.901  0.938  0.946  0.790  0.823  0.979  0.329  0.000  0.000   17.5ms   25.3ms
bm25_only         0.938  0.978  0.983  0.812  0.853  0.979  0.236  0.000  0.000   17.0ms   24.7ms
rrf_k2            0.961  0.976  0.983  0.870  0.896  0.979  0.114  1.000  0.000   21.9ms   37.9ms
rrf_k10           0.974  0.989  0.991  0.887  0.914  0.979  0.057  1.000  0.000   20.9ms   37.7ms
rrf_k61           0.963  0.981  0.983  0.891  0.914  0.979  0.000  1.000  0.000   21.1ms   37.5ms
dbsf              0.970  0.983  0.983  0.908  0.928  0.979  0.057  1.000  0.000   21.8ms   37.6ms
rrf_k61_nogen     0.809  0.825  0.828  0.776  0.785  0.979  0.171  1.000  0.000   21.0ms   36.6ms
dbsf_nogen        0.832  0.836  0.836  0.788  0.801  0.979  0.164  1.000  0.000   21.0ms   36.1ms

Saved -> /media/nikki/Data/Projects/kim-cc-takehome/eval/retrieval_sweep.json
Appended 8 rows -> /media/nikki/Data/Projects/kim-cc-takehome/eval/experiments.csv
```

## Run 5
**Summary:** Small-model test run (`gemma3:1b` on Ollama, 20q smoke) — errored on query 1 with HTTP 500 `token repeat limit reached` (auto-captured in `eval/runs.json`).

```text
Stage=qa_smoke | model=gemma3:1b | url=http://localhost:11434/v1 | fusion=dbsf | n=20
Warming up LLM with 1 call...
RuntimeError: LLM HTTP 500 from http://localhost:11434/v1/chat/completions: {"error":{"message":"prediction aborted, token repeat limit reached","type":"api_error","param":null,"code":null}}
```

## Run 6
**Summary:** Small-model test run (`gemma3:1b` on Ollama, 20q smoke, $0) — pipeline verified end-to-end; `schema=0.25`, `quote_exact=0.0`, `slot_em=0.25`, `abst=4/4`, `false_ref=14/16`, `p50=515.94ms`, `p95=1248.92ms`.

```text
Stage=qa_smoke | model=gemma3:1b | url=http://localhost:11434/v1 | fusion=dbsf | n=20
Warming up LLM with 1 call...
  [1/20] ERROR on A-001: RuntimeError: LLM HTTP 500 from http://localhost:11434/v1/chat/completions: {"error":{"message":"prediction aborted, tok
  [11/20] ERROR on C-003: RuntimeError: LLM HTTP 500 from http://localhost:11434/v1/chat/completions: {"error":{"message":"prediction aborted, tok
  progress: 20/20 (last=1089ms, abst=True, quotes=0)

=== QA EVAL SUMMARY ===
{
  "n_queries": 20,
  "schema_valid": 0.25,
  "quote_exact_raw": 0.0,
  "quote_counts": {
    "total_emitted_before_filter": 1,
    "valid": 0,
    "exact_raw": 0,
    "exact_norm": 0,
    "failed": 1,
    "fail_codes": {
      "LLM_ERROR": 2,
      "FILE_NOT_FOUND": 1
    }
  },
  "cross_branch_leak_rate": 0.0,
  "answer_all_quotes_valid": 0.0,
  "slot_em": 0.25,
  "slot_em_n": 12,
  "abstention_recall": 1.0,
  "abstention_counts": "4/4",
  "false_refusal_rate": 0.875,
  "false_refusal_counts": "14/16",
  "retry_rate": 0.7,
  "latency_total_p50_ms": 515.94,
  "latency_total_p95_ms": 1248.92,
  "latency_llm_p50_ms": 488.97,
  "latency_llm_p95_ms": 1220.16,
  "tokens_in": 50583,
  "tokens_out": 1636,
  "cost_usd": 0.0
}
Appended 1 row -> /media/nikki/Data/Projects/kim-cc-takehome/eval/experiments.csv
```

## Run 7
**Summary:** Small-model test run (`gemma3:1b` on Ollama, `auto_json` mode, 20q smoke, $0) — `schema=1.0`, `quote_exact=1.0` (20/20 `EXACT_RAW`), `slot_em=0.5714`, `abst=4/4`, `false_ref=6/16`, `p50=219.0ms`, `p95=454.3ms`, `0` errors.

```text
Stage=qa_smoke | mode=auto_json | model=gemma3:1b | url=http://localhost:11434/v1 | fusion=dbsf | n=20
Warming up LLM with 1 call...
  progress: 20/20 (last=453ms, abst=False, quotes=2)

=== QA EVAL SUMMARY ===
{
  "n_queries": 20,
  "schema_valid": 1.0,
  "quote_exact_raw": 1.0,
  "quote_counts": {
    "total_emitted_before_filter": 20,
    "valid": 20,
    "exact_raw": 20,
    "exact_norm": 0,
    "failed": 0,
    "fail_codes": {}
  },
  "cross_branch_leak_rate": 0.0,
  "answer_all_quotes_valid": 0.625,
  "slot_em": 0.5714,
  "slot_em_n": 14,
  "abstention_recall": 1.0,
  "abstention_counts": "4/4",
  "false_refusal_rate": 0.375,
  "false_refusal_counts": "6/16",
  "retry_rate": 0.0,
  "latency_total_p50_ms": 219.0,
  "latency_total_p95_ms": 454.3,
  "latency_llm_p50_ms": 191.63,
  "latency_llm_p95_ms": 426.35,
  "tokens_in": 26987,
  "tokens_out": 414,
  "cost_usd": 0.0
}
Appended 1 row -> /media/nikki/Data/Projects/kim-cc-takehome/eval/experiments.csv
```

## Run 8
**Summary:** Small-model test run (`gemma4:e2b` on Ollama, `auto_json`, `max_tokens=256`, 20q smoke, $0) — all 16 answerable queries truncated inside hidden `reasoning` field (`4096 = 16x256` output tokens, empty `content` → `false_ref=16/16`).

```text
NAME          ID              SIZE      MODIFIED      
gemma4:e2b    b37049369adf    4.6 GB    9 minutes ago    
---
Stage=qa_smoke | mode=auto_json | model=gemma4:e2b | url=http://localhost:11434/v1 | fusion=dbsf | n=20
Warming up LLM with 1 call...
  progress: 20/20 (last=1084ms, abst=True, quotes=0)

=== QA EVAL SUMMARY ===
{
  "n_queries": 20,
  "schema_valid": 1.0,
  "quote_exact_raw": null,
  "quote_counts": {
    "total_emitted_before_filter": 0,
    "valid": 0,
    "exact_raw": 0,
    "exact_norm": 0,
    "failed": 0,
    "fail_codes": {}
  },
  "cross_branch_leak_rate": null,
  "answer_all_quotes_valid": 0.0,
  "slot_em": 0.0,
  "slot_em_n": 14,
  "quote_slot_em_diag": 0.0,
  "quote_slot_em_n": 14,
  "abstention_recall": 1.0,
  "abstention_counts": "4/4",
  "false_refusal_rate": 1.0,
  "false_refusal_counts": "16/16",
  "retry_rate": 0.0,
  "latency_total_p50_ms": 1085.4,
  "latency_total_p95_ms": 3854.77,
  "latency_llm_p50_ms": 1056.68,
  "latency_llm_p95_ms": 3831.2,
  "tokens_in": 26987,
  "tokens_out": 4096,
  "cost_usd": 0.0
}
Appended 1 row -> /media/nikki/Data/Projects/kim-cc-takehome/eval/experiments.csv
```

## Run 9
**Summary:** Small-model test run (`gemma4:e2b` on Ollama, `auto_json`, `max_tokens=1024`, 20q smoke, $0, fixed answer-only scorer) — `schema=1.0`, `quote_exact=1.0` (30/30 `EXACT_RAW`), `slot_em=0.7143` (10/14), `quote_slot_diag=0.7857`, `abst=4/4`, `false_ref=1/16`, `p50=1600.71ms`, `p95=1892.4ms`.

```text
Stage=qa_smoke | mode=auto_json | model=gemma4:e2b | url=http://localhost:11434/v1 | fusion=dbsf | n=20
Warming up LLM with 1 call...
  progress: 20/20 (last=1788ms, abst=False, quotes=2)

=== QA EVAL SUMMARY ===
{
  "n_queries": 20,
  "schema_valid": 1.0,
  "quote_exact_raw": 1.0,
  "quote_counts": {
    "total_emitted_before_filter": 30,
    "valid": 30,
    "exact_raw": 30,
    "exact_norm": 0,
    "failed": 0,
    "fail_codes": {}
  },
  "cross_branch_leak_rate": 0.0,
  "answer_all_quotes_valid": 0.9375,
  "slot_em": 0.7143,
  "slot_em_n": 14,
  "quote_slot_em_diag": 0.7857,
  "quote_slot_em_n": 14,
  "abstention_recall": 1.0,
  "abstention_counts": "4/4",
  "false_refusal_rate": 0.0625,
  "false_refusal_counts": "1/16",
  "retry_rate": 0.0,
  "latency_total_p50_ms": 1600.71,
  "latency_total_p95_ms": 1892.4,
  "latency_llm_p50_ms": 1564.96,
  "latency_llm_p95_ms": 1868.31,
  "tokens_in": 26987,
  "tokens_out": 6671,
  "cost_usd": 0.0
}
Appended 1 row -> /media/nikki/Data/Projects/kim-cc-takehome/eval/experiments.csv
```

## Run 10
**Summary:** Full 140q eval (`gemma4:e2b` on Ollama, `auto_json`, `max_tokens=1024`, $0, fixed answer-only scorer) — `schema=1.0`, `quote_exact=1.0` (267/267 `EXACT_RAW`), `slot_em=0.6827` (71/104), `quote_slot_diag=0.7019`, `abst=12/12`, `false_ref=6/128`, `p50=1905.34ms`, `p95=2880.17ms`.

```text
Stage=qa_eval | mode=auto_json | model=gemma4:e2b | url=http://localhost:11434/v1 | fusion=dbsf | n=140
Warming up LLM with 1 call...
  progress: 20/140 (last=2210ms, abst=False, quotes=2)
  progress: 40/140 (last=1960ms, abst=False, quotes=2)
  progress: 60/140 (last=1803ms, abst=False, quotes=2)
  progress: 80/140 (last=2254ms, abst=False, quotes=2)
  progress: 100/140 (last=1818ms, abst=False, quotes=2)
  progress: 120/140 (last=2135ms, abst=False, quotes=2)
  progress: 140/140 (last=1252ms, abst=False, quotes=2)

=== QA EVAL SUMMARY ===
{
  "n_queries": 140,
  "schema_valid": 1.0,
  "quote_exact_raw": 1.0,
  "quote_counts": {
    "total_emitted_before_filter": 267,
    "valid": 267,
    "exact_raw": 267,
    "exact_norm": 0,
    "failed": 0,
    "fail_codes": {}
  },
  "cross_branch_leak_rate": 0.0,
  "answer_all_quotes_valid": 0.9531,
  "slot_em": 0.6827,
  "slot_em_n": 104,
  "quote_slot_em_diag": 0.7019,
  "quote_slot_em_n": 104,
  "abstention_recall": 1.0,
  "abstention_counts": "12/12",
  "false_refusal_rate": 0.0469,
  "false_refusal_counts": "6/128",
  "retry_rate": 0.0,
  "latency_total_p50_ms": 1905.34,
  "latency_total_p95_ms": 2880.17,
  "latency_llm_p50_ms": 1879.76,
  "latency_llm_p95_ms": 2853.65,
  "tokens_in": 239479,
  "tokens_out": 61552,
  "cost_usd": 0.0
}
Appended 1 row -> /media/nikki/Data/Projects/kim-cc-takehome/eval/experiments.csv
```

## Run 11
**Summary:** Full 140q eval (`gemma4:e2b` on Ollama, `auto_json`, `reasoning_effort=none`, $0, 50s total) — `p50=346.51ms`, `p95=472.85ms` (6.1× faster than Run 10), `tokens_out=6081` (-90.1%), `schema=1.0`, `quote_exact=1.0` (279/279), `ans_qvalid=1.0`, `abst=12/12`, `false_ref=0/128`, `slot_em=0.6635` (69/104), `quote_slot_diag=0.7788` (81/104).

```text
Stage=qa_eval | mode=auto_json | model=gemma4:e2b | reasoning=none | url=http://localhost:11434/v1 | fusion=dbsf | n=140
Warming up LLM with 1 call...
  progress: 20/140 (last=404ms, abst=False, quotes=2)
  progress: 40/140 (last=347ms, abst=False, quotes=2)
  progress: 60/140 (last=281ms, abst=False, quotes=2)
  progress: 80/140 (last=296ms, abst=False, quotes=2)
  progress: 100/140 (last=334ms, abst=False, quotes=2)
  progress: 120/140 (last=350ms, abst=False, quotes=2)
  progress: 140/140 (last=326ms, abst=False, quotes=2)

=== QA EVAL SUMMARY ===
{
  "n_queries": 140,
  "schema_valid": 1.0,
  "quote_exact_raw": 1.0,
  "quote_counts": {
    "total_emitted_before_filter": 279,
    "valid": 279,
    "exact_raw": 279,
    "exact_norm": 0,
    "failed": 0,
    "fail_codes": {}
  },
  "cross_branch_leak_rate": 0.0,
  "answer_all_quotes_valid": 1.0,
  "slot_em": 0.6635,
  "slot_em_n": 104,
  "quote_slot_em_diag": 0.7788,
  "quote_slot_em_n": 104,
  "abstention_recall": 1.0,
  "abstention_counts": "12/12",
  "false_refusal_rate": 0.0,
  "false_refusal_counts": "0/128",
  "retry_rate": 0.0,
  "latency_total_p50_ms": 346.51,
  "latency_total_p95_ms": 472.85,
  "latency_llm_p50_ms": 318.47,
  "latency_llm_p95_ms": 440.66,
  "tokens_in": 239223,
  "tokens_out": 6081,
  "cost_usd": 0.0
}
Appended 1 row -> /media/nikki/Data/Projects/kim-cc-takehome/eval/experiments.csv
```

## Run 12
**Summary:** Full 140q eval (`gemma4:e2b` on Ollama, `auto_json`, `reasoning_effort=none`, `removed: true` + false-premise prompt fix, $0, 55s) — `slot_em=0.6731` (70/104, +1 vs Run 11), `schema=1.0`, `quote_exact=1.0` (279/279), `ans_qvalid=1.0`, `abst=12/12`, `false_ref=0/128`, `p50=346.97ms`, `p95=495.33ms`.

```text
Stage=qa_eval | mode=auto_json | model=gemma4:e2b | reasoning=none | url=http://localhost:11434/v1 | fusion=dbsf | n=140
Warming up LLM with 1 call...
  progress: 20/140 (last=435ms, abst=False, quotes=2)
  progress: 40/140 (last=429ms, abst=False, quotes=2)
  progress: 60/140 (last=302ms, abst=False, quotes=2)
  progress: 80/140 (last=278ms, abst=False, quotes=2)
  progress: 100/140 (last=413ms, abst=False, quotes=2)
  progress: 120/140 (last=337ms, abst=False, quotes=2)
  progress: 140/140 (last=332ms, abst=False, quotes=2)

=== QA EVAL SUMMARY ===
{
  "n_queries": 140,
  "schema_valid": 1.0,
  "quote_exact_raw": 1.0,
  "quote_counts": {
    "total_emitted_before_filter": 279,
    "valid": 279,
    "exact_raw": 279,
    "exact_norm": 0,
    "failed": 0,
    "fail_codes": {}
  },
  "cross_branch_leak_rate": 0.0,
  "answer_all_quotes_valid": 1.0,
  "slot_em": 0.6731,
  "slot_em_n": 104,
  "quote_slot_em_diag": 0.7596,
  "quote_slot_em_n": 104,
  "abstention_recall": 1.0,
  "abstention_counts": "12/12",
  "false_refusal_rate": 0.0,
  "false_refusal_counts": "0/128",
  "retry_rate": 0.0,
  "latency_total_p50_ms": 346.97,
  "latency_total_p95_ms": 495.33,
  "latency_llm_p50_ms": 318.67,
  "latency_llm_p95_ms": 452.71,
  "tokens_in": 249591,
  "tokens_out": 5976,
  "cost_usd": 0.0
}
Appended 1 row -> /media/nikki/Data/Projects/kim-cc-takehome/eval/experiments.csv
```

## Run 13
**Summary:** 20q smoke eval (`qwen3.8:27b` on Ollama, 67% CPU/33% GPU, `auto_json`, `reasoning_effort=none`, $0, 3m17s) — `slot_em=0.9286` (13/14!), `abst=4/4` (17/18 = 94.4% combined), `schema=1.0`, `quote_exact=1.0` (30/30 `EXACT_RAW`), `false_ref=1/16`, `p50=10498.9ms`, `p95=17645.44ms`, `tokens_out=578`.

```text
Stage=qa_smoke | mode=auto_json | model=qwen3.8:27b | reasoning=none | url=http://localhost:11434/v1 | fusion=dbsf | n=20
Warming up LLM with 1 call...
  progress: 20/20 (last=12775ms, abst=False, quotes=2)

=== QA EVAL SUMMARY ===
{
  "n_queries": 20,
  "schema_valid": 1.0,
  "quote_exact_raw": 1.0,
  "quote_counts": {
    "total_emitted_before_filter": 30,
    "valid": 30,
    "exact_raw": 30,
    "exact_norm": 0,
    "failed": 0,
    "fail_codes": {}
  },
  "cross_branch_leak_rate": 0.0,
  "answer_all_quotes_valid": 0.9375,
  "slot_em": 0.9286,
  "slot_em_n": 14,
  "quote_slot_em_diag": 0.7857,
  "quote_slot_em_n": 14,
  "abstention_recall": 1.0,
  "abstention_counts": "4/4",
  "false_refusal_rate": 0.0625,
  "false_refusal_counts": "1/16",
  "retry_rate": 0.0,
  "latency_total_p50_ms": 10498.9,
  "latency_total_p95_ms": 17645.44,
  "latency_llm_p50_ms": 10439.17,
  "latency_llm_p95_ms": 17602.54,
  "tokens_in": 26803,
  "tokens_out": 578,
  "cost_usd": 0.0
}
Appended 1 row -> /media/nikki/Data/Projects/kim-cc-takehome/eval/experiments.csv
```

## Run 14
**Summary:** Full 140q eval (`qwen3.8:27b` on Ollama, 67% CPU/33% GPU, `auto_json`, `reasoning_effort=none`, $0, 25m53s) — `slot_em=0.8942` (93/104!), `abst=12/12` (105/116 = 90.5% combined), `schema=1.0`, `quote_exact=1.0` (267/267 `EXACT_RAW`), `ans_qvalid=0.9688`, `false_ref=4/128`, `p50=11162.26ms`, `p95=17302.22ms`, `tokens_out=5487`.

```text
Stage=qa_eval | mode=auto_json | model=qwen3.8:27b | reasoning=none | url=http://localhost:11434/v1 | fusion=dbsf | n=140
Warming up LLM with 1 call...
  progress: 20/140 (last=9878ms, abst=False, quotes=2)
  progress: 40/140 (last=8105ms, abst=False, quotes=2)
  progress: 60/140 (last=15032ms, abst=False, quotes=2)
  progress: 80/140 (last=10816ms, abst=False, quotes=2)
  progress: 100/140 (last=13333ms, abst=False, quotes=2)
  progress: 120/140 (last=15011ms, abst=False, quotes=2)
  progress: 140/140 (last=13000ms, abst=False, quotes=2)

=== QA EVAL SUMMARY ===
{
  "n_queries": 140,
  "schema_valid": 1.0,
  "quote_exact_raw": 1.0,
  "quote_counts": {
    "total_emitted_before_filter": 267,
    "valid": 267,
    "exact_raw": 267,
    "exact_norm": 0,
    "failed": 0,
    "fail_codes": {}
  },
  "cross_branch_leak_rate": 0.0,
  "answer_all_quotes_valid": 0.9688,
  "slot_em": 0.8942,
  "slot_em_n": 104,
  "quote_slot_em_diag": 0.7115,
  "quote_slot_em_n": 104,
  "abstention_recall": 1.0,
  "abstention_counts": "12/12",
  "false_refusal_rate": 0.0312,
  "false_refusal_counts": "4/128",
  "retry_rate": 0.0,
  "latency_total_p50_ms": 11162.26,
  "latency_total_p95_ms": 17302.22,
  "latency_llm_p50_ms": 11122.83,
  "latency_llm_p95_ms": 17254.9,
  "tokens_in": 237842,
  "tokens_out": 5487,
  "cost_usd": 0.0
}
Appended 1 row -> /media/nikki/Data/Projects/kim-cc-takehome/eval/experiments.csv
```

## Run 15
**Summary:** Full 140q run attempt (`qwen3.8:27b`, centered-window fix) — failed before start because Ollama was stopped (`ConnectionRefusedError` on `localhost:11434`, auto-captured in `eval/runs.json`).

```text
Stage=qa_eval | mode=auto_json | model=qwen3.8:27b | reasoning=none | url=http://localhost:11434/v1 | fusion=dbsf | n=140
Warming up LLM with 1 call...
urllib.error.URLError: <urlopen error [Errno 111] Connection refused>
```

## Run 16
**Summary:** Full 140q eval (`qwen3.8:27b` on Ollama, `auto_json`, `reasoning_effort=none`, centered-window fix, $0, 27m13s) — NEW BEST: `slot_em=0.9135` (95/104, +2 vs Run 14, 0 lost), `abst=12/12` (107/116 = 92.2% combined strict), `schema=1.0`, `quote_exact=1.0` (269/269 `EXACT_RAW`), `ans_qvalid=0.9766`, `false_ref=3/128`, `p50=11540.77ms`, `p95=18851.15ms`.

```text
Stage=qa_eval | mode=auto_json | model=qwen3.8:27b | reasoning=none | url=http://localhost:11434/v1 | fusion=dbsf | n=140
Warming up LLM with 1 call...
  progress: 20/140 (last=11118ms, abst=False, quotes=2)
  progress: 40/140 (last=8593ms, abst=False, quotes=2)
  progress: 60/140 (last=16804ms, abst=False, quotes=2)
  progress: 80/140 (last=11644ms, abst=False, quotes=2)
  progress: 100/140 (last=12900ms, abst=False, quotes=2)
  progress: 120/140 (last=13704ms, abst=False, quotes=2)
  progress: 140/140 (last=12141ms, abst=False, quotes=2)

=== QA EVAL SUMMARY ===
{
  "n_queries": 140,
  "schema_valid": 1.0,
  "quote_exact_raw": 1.0,
  "quote_counts": {
    "total_emitted_before_filter": 269,
    "valid": 269,
    "exact_raw": 269,
    "exact_norm": 0,
    "failed": 0,
    "fail_codes": {}
  },
  "cross_branch_leak_rate": 0.0,
  "answer_all_quotes_valid": 0.9766,
  "slot_em": 0.9135,
  "slot_em_n": 104,
  "quote_slot_em_diag": 0.6923,
  "quote_slot_em_n": 104,
  "abstention_recall": 1.0,
  "abstention_counts": "12/12",
  "false_refusal_rate": 0.0234,
  "false_refusal_counts": "3/128",
  "retry_rate": 0.0,
  "latency_total_p50_ms": 11540.77,
  "latency_total_p95_ms": 18851.15,
  "latency_llm_p50_ms": 11499.7,
  "latency_llm_p95_ms": 18809.0,
  "tokens_in": 237900,
  "tokens_out": 5599,
  "cost_usd": 0.0
}
Appended 1 row -> /media/nikki/Data/Projects/kim-cc-takehome/eval/experiments.csv
```

## Run 17
**Summary:** Full 140q eval (`qwen3.5:9b` on Ollama, 100% GPU 5.6 GB, `auto_json`, `reasoning_effort=none`, centered-window fix, $0, 4m52s) — `slot_em=0.8846` (92/104, `A=32/32` strict!), `abst=12/12` (104/116 = 89.7% strict), `schema=1.0`, `quote_exact=1.0` (267/267 `EXACT_RAW`), `ans_qvalid=0.9688`, `false_ref=4/128`, `p50=1894.62ms`, `p95=3077.32ms` (6.1× faster than `qwen3.8:27b`).

```text
Stage=qa_eval | mode=auto_json | model=qwen3.5:9b | reasoning=none | url=http://localhost:11434/v1 | fusion=dbsf | n=140
Warming up LLM with 1 call...
  progress: 20/140 (last=1987ms, abst=False, quotes=2)
  progress: 40/140 (last=1760ms, abst=False, quotes=2)
  progress: 60/140 (last=2302ms, abst=False, quotes=2)
  progress: 80/140 (last=1681ms, abst=False, quotes=2)
  progress: 100/140 (last=2424ms, abst=False, quotes=2)
  progress: 120/140 (last=2420ms, abst=False, quotes=2)
  progress: 140/140 (last=1802ms, abst=False, quotes=2)

=== QA EVAL SUMMARY ===
{
  "n_queries": 140,
  "schema_valid": 1.0,
  "quote_exact_raw": 1.0,
  "quote_counts": {
    "total_emitted_before_filter": 267,
    "valid": 267,
    "exact_raw": 267,
    "exact_norm": 0,
    "failed": 0,
    "fail_codes": {}
  },
  "cross_branch_leak_rate": 0.0,
  "answer_all_quotes_valid": 0.9688,
  "slot_em": 0.8846,
  "slot_em_n": 104,
  "quote_slot_em_diag": 0.7308,
  "quote_slot_em_n": 104,
  "abstention_recall": 1.0,
  "abstention_counts": "12/12",
  "false_refusal_rate": 0.0312,
  "false_refusal_counts": "4/128",
  "retry_rate": 0.0,
  "latency_total_p50_ms": 1894.62,
  "latency_total_p95_ms": 3077.32,
  "latency_llm_p50_ms": 1859.82,
  "latency_llm_p95_ms": 3019.77,
  "tokens_in": 237901,
  "tokens_out": 6921,
  "cost_usd": 0.0
}
Appended 1 row -> /media/nikki/Data/Projects/kim-cc-takehome/eval/experiments.csv
```


## Run 18
**Summary:** Standalone Valkey L1+L2 guarded cache test (`eval/test_valkey_cache.py`, isolated Valkey DB 15, read-only on `prod/`, 0 LLM calls, $0) — **22/22 PASSED**, L1 exact `p50=0.265ms / p95=0.373ms`, L2 semantic `p50=11.541ms / p95=11.848ms` (Valkey-only `0.594ms / 0.613ms`), `4/4` frozen `E2_cache_traps` blocked, `6/6` adversarial guard traps blocked, `ambiguous_gap` rejected (`sim=0.9823`), exact `l1`/`l2` stats verified.

```text
[PASS] l1_exact :: chat:'hi' -> {'latency_ms': 0.302}
[PASS] l1_exact :: chat:'hi?' -> {'latency_ms': 0.373}
[PASS] l1_exact :: chat:'  HI   !  ' -> {'latency_ms': 0.265}
[PASS] l1_exact :: chat:'hi.' -> {'latency_ms': 0.181}
[PASS] l1_exact :: rag_exact_normalized -> {'latency_ms': 0.183}
[PASS] stats_exact :: rag_l1_hit_no_false_miss -> {'d_l1_hits': 1, 'd_l1_misses': 0}
[PASS] l2_paraphrase :: pcr_v136_tell_me -> {'sim': 0.9761, 'reason': 'l2_semantic_hit', 'embed_plus_valkey_ms': 11.107, 'valkey_only_ms': 0.579}
[PASS] stats_exact :: rag_l2_hit_no_false_miss -> {'d_l2_hits': 1, 'd_l2_misses': 0}
[PASS] l2_paraphrase :: pcr_v136_stage -> {'sim': 0.9889, 'reason': 'l2_semantic_hit', 'embed_plus_valkey_ms': 11.541, 'valkey_only_ms': 0.594}
[PASS] l2_paraphrase :: pcr_v136_default -> {'sim': 0.9895, 'reason': 'l2_semantic_hit', 'embed_plus_valkey_ms': 11.848, 'valkey_only_ms': 0.613}
[PASS] l2_paraphrase :: chat_how_are_you -> {'sim': 0.9442, 'reason': 'l2_semantic_hit', 'embed_plus_valkey_ms': 9.962, 'valkey_only_ms': 0.579}
[PASS] e2_traps :: pair_entity_swap -> {'l1_hit': False, 'l2_hit': False, 'sim': None, 'reason': 'scope_empty'}
[PASS] e2_traps :: pair_polarity_swap -> {'l1_hit': False, 'l2_hit': False, 'sim': None, 'reason': 'scope_empty'}
[PASS] e2_traps :: pair_removal_swap -> {'l1_hit': False, 'l2_hit': False, 'sim': None, 'reason': 'scope_empty'}
[PASS] e2_traps :: pair_version_swap -> {'l1_hit': False, 'l2_hit': False, 'sim': None, 'reason': 'scope_empty'}
[PASS] adversarial :: number_swap_port -> {'l1_hit': False, 'l2_hit': False, 'sim': None, 'reason': 'scope_empty'}
[PASS] adversarial :: polarity_swap_not -> {'l1_hit': False, 'l2_hit': False, 'sim': None, 'reason': 'scope_empty'}
[PASS] adversarial :: polarity_swap_enabled_disabled -> {'l1_hit': False, 'l2_hit': False, 'sim': None, 'reason': 'scope_empty'}
[PASS] adversarial :: commit_sha_rotation -> {'l1_hit': False, 'l2_hit': False, 'sim': None, 'reason': 'scope_empty'}
[PASS] adversarial :: prompt_version_bump -> {'l1_hit': False, 'l2_hit': False, 'sim': None, 'reason': 'scope_empty'}
[PASS] adversarial :: model_change -> {'l1_hit': False, 'l2_hit': False, 'sim': None, 'reason': 'scope_empty'}
[PASS] gap_check :: conflicting_near_tie_rejected -> {'hit': False, 'sim': 0.9823, 'reason': 'ambiguous_gap', 'd_gap_rejected': 1}

=== CACHE TEST SUMMARY: 22/22 PASSED ===
L1 exact latency : p50=0.265ms  p95=0.373ms
L2 total latency : p50=11.541ms  p95=11.848ms (embed + Valkey)
L2 valkey only   : p50=0.594ms  p95=0.613ms
Saved -> /media/nikki/Data/Projects/kim-cc-takehome/eval/cache_test_results.json
Appended 1 row -> /media/nikki/Data/Projects/kim-cc-takehome/eval/experiments.csv
```

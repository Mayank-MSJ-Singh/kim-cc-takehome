"""Step 2 ($0): Retrieval fusion sweep across the SHA-locked 140-query eval set.

Compares:
  - dense_only
  - bm25_only
  - rrf_k2
  - rrf_k10
  - rrf_k61
  - dbsf
Plus checks exclude_generated=True on the top hybrid modes (`rrf_k61`, `dbsf`).

Reports overall & per-slice:
  Recall@5, Recall@10, MRR, nDCG@10, FullContextRecall, VersionPurity@10,
  #1 flip rate vs rrf_k61, WeakMatch recall on unanswerables, FalseWeak rate on
  answerables, and latency p50/p95 (ms).

Outputs:
  - eval/retrieval_sweep.json
  - eval/experiments.csv (append-only, creates header if missing)
"""

from __future__ import annotations

import csv
import json
import math
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.retriever import K8sRetriever
from src.run_logger import record_run

DATASET_PATH = ROOT / "eval" / "eval_dataset.jsonl"
EVAL_MANIFEST_PATH = ROOT / "eval" / "eval_manifest.json"
SWEEP_OUT_PATH = ROOT / "eval" / "retrieval_sweep.json"
EXP_CSV_PATH = ROOT / "eval" / "experiments.csv"

CSV_COLUMNS = [
    "timestamp_utc",
    "run_id",
    "stage",
    "eval_sha256",
    "fusion",
    "exclude_generated",
    "embed_device",
    "model",
    "cache_mode",
    "n_queries",
    "recall_at_5",
    "recall_at_10",
    "full_ctx_recall",
    "mrr",
    "ndcg_at_10",
    "version_purity",
    "unans_weak_recall",
    "ans_false_weak",
    "flip_rate_vs_rrf_k61",
    "p50_ms",
    "p95_ms",
    "strict_faith_ans",
    "quote_exact_raw",
    "slot_em",
    "cost_usd",
    "notes",
]


def dedupe_docs(chunks: list[Any]) -> list[tuple[str, str]]:
    seen: set[tuple[str, str]] = set()
    out: list[tuple[str, str]] = []
    for c in chunks:
        key = (c.version, c.file)
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def compute_ndcg_at_k(ranked: list[tuple[str, str]], gold: set[tuple[str, str]], k: int = 10) -> float:
    if not gold:
        return 0.0
    dcg = 0.0
    for i, doc in enumerate(ranked[:k], start=1):
        if doc in gold:
            dcg += 1.0 / math.log2(i + 1)
    ideal_hits = min(len(gold), k)
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, ideal_hits + 1))
    return dcg / idcg if idcg > 0 else 0.0


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    xs = sorted(values)
    idx = (len(xs) - 1) * (p / 100.0)
    lo = int(math.floor(idx))
    hi = min(len(xs) - 1, lo + 1)
    frac = idx - lo
    return xs[lo] * (1.0 - frac) + xs[hi] * frac


def append_csv(row: dict[str, Any]) -> None:
    EXP_CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    exists = EXP_CSV_PATH.exists() and EXP_CSV_PATH.stat().st_size > 0
    with EXP_CSV_PATH.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        if not exists:
            w.writeheader()
        w.writerow({col: row.get(col, "") for col in CSV_COLUMNS})


def evaluate_config(
    retriever: K8sRetriever,
    rows: list[dict[str, Any]],
    fusion: str,
    exclude_generated: bool = False,
    top_k: int = 10,
    per_branch_k: int = 4,
) -> dict[str, Any]:
    # Warm-up 3 queries (not timed)
    for wq in rows[:3]:
        retriever.search(
            wq["query"],
            top_k=top_k,
            per_branch_k=per_branch_k,
            fusion=fusion,
            exclude_generated=exclude_generated,
        )

    latencies_ms: list[float] = []
    per_slice: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    top1_by_id: dict[str, tuple[str, str] | None] = {}
    overall_r5: list[float] = []
    overall_r10: list[float] = []
    overall_full: list[float] = []
    overall_mrr: list[float] = []
    overall_ndcg: list[float] = []
    overall_purity: list[float] = []
    overall_false_weak: list[float] = []
    unans_weak: list[float] = []
    unans_no_ident_hit: list[float] = []
    missed_examples: list[dict[str, Any]] = []

    for r in rows:
        t0 = time.perf_counter()
        res = retriever.search(
            r["query"],
            top_k=top_k,
            per_branch_k=per_branch_k,
            fusion=fusion,
            exclude_generated=exclude_generated,
            fetch_linked_gates=True,
            enable_fallback=False,  # isolate pure single/multi-branch retrieval quality
        )
        dt_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(dt_ms)

        ranked_docs = dedupe_docs(res.chunks)
        top1_by_id[r["id"]] = ranked_docs[0] if ranked_docs else None

        sl = r["slice"]
        gold_set = {(g["version"], g["file"]) for g in r.get("gold_sources", [])}
        per_slice[sl]["latency_ms"].append(dt_ms)

        if not r.get("answerable", True):
            # Unanswerable Slice D (nonexistent or future_in_old_branch)
            unans_weak.append(1.0 if res.weak_match else 0.0)
            idents = set(res.route.identifiers)
            any_ident = any(idents.intersection(c.extracted_identifiers) for c in res.chunks[:5]) if idents else False
            unans_no_ident_hit.append(0.0 if any_ident else 1.0)
            per_slice[sl]["unans_weak"].append(1.0 if res.weak_match else 0.0)
            continue

        if not gold_set:
            continue

        hits5 = len(gold_set & set(ranked_docs[:5])) / len(gold_set)
        hits10 = len(gold_set & set(ranked_docs[:10])) / len(gold_set)
        hits_full = len(gold_set & set(ranked_docs)) / len(gold_set)
        ndcg10 = compute_ndcg_at_k(ranked_docs, gold_set, k=10)
        mrr = 0.0
        for idx, doc in enumerate(ranked_docs, start=1):
            if doc in gold_set:
                mrr = 1.0 / idx
                break

        target_vers = set(r.get("target_versions", []))
        purity = (
            sum(1 for c in res.chunks[:10] if c.version in target_vers) / max(1, len(res.chunks[:10]))
            if target_vers
            else 1.0
        )

        # Track core answerable retrieval metrics (A, B, C, E, E2)
        if sl in ("A_single_version", "B_cross_version_diff", "C_exact_cli_api_sc", "E_external_holdout", "E2_cache_traps"):
            overall_r5.append(hits5)
            overall_r10.append(hits10)
            overall_full.append(hits_full)
            overall_mrr.append(mrr)
            overall_ndcg.append(ndcg10)
            overall_purity.append(purity)
            overall_false_weak.append(1.0 if res.weak_match else 0.0)

        per_slice[sl]["recall_at_5"].append(hits5)
        per_slice[sl]["recall_at_10"].append(hits10)
        per_slice[sl]["full_ctx_recall"].append(hits_full)
        per_slice[sl]["mrr"].append(mrr)
        per_slice[sl]["ndcg_at_10"].append(ndcg10)
        per_slice[sl]["version_purity"].append(purity)
        per_slice[sl]["false_weak"].append(1.0 if res.weak_match else 0.0)

        if hits10 < 1.0 and len(missed_examples) < 12:
            missed_examples.append(
                {
                    "id": r["id"],
                    "slice": sl,
                    "subkind": r.get("subkind", ""),
                    "query": r["query"],
                    "gold": sorted(list(gold_set)),
                    "top5": ranked_docs[:5],
                    "exact_ident_triggered": res.exact_ident_triggered,
                    "linked_gates_fetched": res.linked_gates_fetched,
                }
            )

    def avg(xs: list[float]) -> float:
        return round(sum(xs) / len(xs), 4) if xs else 0.0

    slice_summary = {}
    for sl, metrics in sorted(per_slice.items()):
        slice_summary[sl] = {k: avg(v) for k, v in metrics.items()}
        slice_summary[sl]["n"] = len(metrics.get("latency_ms", []))

    return {
        "fusion": fusion,
        "exclude_generated": exclude_generated,
        "overall": {
            "n_scored": len(overall_r10),
            "recall_at_5": avg(overall_r5),
            "recall_at_10": avg(overall_r10),
            "full_ctx_recall": avg(overall_full),
            "mrr": avg(overall_mrr),
            "ndcg_at_10": avg(overall_ndcg),
            "version_purity": avg(overall_purity),
            "ans_false_weak": avg(overall_false_weak),
            "unans_weak_recall": avg(unans_weak),
            "unans_no_ident_hit": avg(unans_no_ident_hit),
            "p50_ms": round(percentile(latencies_ms, 50), 2),
            "p95_ms": round(percentile(latencies_ms, 95), 2),
        },
        "per_slice": slice_summary,
        "top1_by_id": top1_by_id,
        "missed_examples": missed_examples,
    }


def main() -> None:
    embed_device = os.environ.get("EMBED_DEVICE", "cpu")
    eval_manifest = json.loads(EVAL_MANIFEST_PATH.read_text(encoding="utf-8"))
    eval_sha = eval_manifest["sha256"]
    rows = [json.loads(line) for line in DATASET_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]

    configs = [
        ("dense_only", False),
        ("bm25_only", False),
        ("rrf_k2", False),
        ("rrf_k10", False),
        ("rrf_k61", False),
        ("dbsf", False),
        ("rrf_k61", True),
        ("dbsf", True),
    ]

    with record_run(
        script="eval/sweep_retrieval.py",
        config={
            "eval_sha256": eval_sha,
            "n_queries": len(rows),
            "embed_device": embed_device,
            "configs": [{"fusion": f, "exclude_generated": eg} for f, eg in configs],
        },
        summary="Retrieval fusion sweep",
    ) as run:
        print(f"Loaded {len(rows)} queries (SHA-256: {eval_sha[:12]}...)")
        print(f"Initializing K8sRetriever (EMBED_DEVICE={embed_device})...")
        retriever = K8sRetriever(embed_device=embed_device)
        print(f"Providers: {retriever.embed_providers}\n")

        results: list[dict[str, Any]] = []
        for fusion, excl_gen in configs:
            label = f"{fusion}{'_nogen' if excl_gen else ''}"
            print(f"Running {label}...")
            res = evaluate_config(retriever, rows, fusion=fusion, exclude_generated=excl_gen)
            res["label"] = label
            results.append(res)
            ov = res["overall"]
            print(
                f"  R@5={ov['recall_at_5']:.3f}  R@10={ov['recall_at_10']:.3f}  Full={ov['full_ctx_recall']:.3f}  "
                f"MRR={ov['mrr']:.3f}  nDCG@10={ov['ndcg_at_10']:.3f}  Purity={ov['version_purity']:.3f}  "
                f"UnansWeak={ov['unans_weak_recall']:.3f}  FalseWeak={ov['ans_false_weak']:.3f}  "
                f"p50={ov['p50_ms']}ms  p95={ov['p95_ms']}ms"
            )

        # Compute #1 rank flip rate vs rrf_k61 (exclude_generated=False)
        ref = next(r for r in results if r["label"] == "rrf_k61")["top1_by_id"]
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        run_stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

        for r in results:
            t1 = r.pop("top1_by_id")
            flips = sum(1 for qid, doc in ref.items() if t1.get(qid) != doc)
            flip_rate = round(flips / max(1, len(ref)), 4)
            r["overall"]["flip_rate_vs_rrf_k61"] = flip_rate

            ov = r["overall"]
            append_csv(
                {
                    "timestamp_utc": now_iso,
                    "run_id": f"ret_{run_stamp}_{r['label']}",
                    "stage": "retrieval_sweep",
                    "eval_sha256": eval_sha,
                    "fusion": r["fusion"],
                    "exclude_generated": r["exclude_generated"],
                    "embed_device": embed_device,
                    "model": "",
                    "cache_mode": "cold_nocache",
                    "n_queries": len(rows),
                    "recall_at_5": ov["recall_at_5"],
                    "recall_at_10": ov["recall_at_10"],
                    "full_ctx_recall": ov["full_ctx_recall"],
                    "mrr": ov["mrr"],
                    "ndcg_at_10": ov["ndcg_at_10"],
                    "version_purity": ov["version_purity"],
                    "unans_weak_recall": ov["unans_weak_recall"],
                    "ans_false_weak": ov["ans_false_weak"],
                    "flip_rate_vs_rrf_k61": flip_rate,
                    "p50_ms": ov["p50_ms"],
                    "p95_ms": ov["p95_ms"],
                    "strict_faith_ans": "",
                    "quote_exact_raw": "",
                    "slot_em": "",
                    "cost_usd": 0.0,
                    "notes": f"v4_cli_exact_flag_guard; bm25=body_only; linked_gates=True; fallback=False; label={r['label']}",
                }
            )

        out_payload = {
            "timestamp_utc": now_iso,
            "eval_sha256": eval_sha,
            "n_queries": len(rows),
            "embed_device": embed_device,
            "results": results,
        }
        SWEEP_OUT_PATH.write_text(json.dumps(out_payload, indent=2) + "\n", encoding="utf-8")

        dbsf_ov = next(r["overall"] for r in results if r["label"] == "dbsf")
        rrf10_ov = next(r["overall"] for r in results if r["label"] == "rrf_k10")
        run.summary = (
            f"dbsf R@10={dbsf_ov['recall_at_10']:.3f} Full={dbsf_ov['full_ctx_recall']:.3f} "
            f"MRR={dbsf_ov['mrr']:.3f} UWeak={dbsf_ov['unans_weak_recall']:.3f} FWeak={dbsf_ov['ans_false_weak']:.3f}; "
            f"rrf_k10 Full={rrf10_ov['full_ctx_recall']:.3f}"
        )
        run.raw_data = out_payload

        print("\n=== SUMMARY TABLE ===")
        print(f"{'config':<16} {'R@5':>6} {'R@10':>6} {'Full':>6} {'MRR':>6} {'nDCG':>6} {'Purity':>6} {'Flip':>6} {'UWeak':>6} {'FWeak':>6} {'p50':>7} {'p95':>7}")
        for r in results:
            o = r["overall"]
            print(
                f"{r['label']:<16} {o['recall_at_5']:>6.3f} {o['recall_at_10']:>6.3f} {o['full_ctx_recall']:>6.3f} "
                f"{o['mrr']:>6.3f} {o['ndcg_at_10']:>6.3f} {o['version_purity']:>6.3f} {o['flip_rate_vs_rrf_k61']:>6.3f} "
                f"{o['unans_weak_recall']:>6.3f} {o['ans_false_weak']:>6.3f} {o['p50_ms']:>6.1f}ms {o['p95_ms']:>6.1f}ms"
            )
        print(f"\nSaved -> {SWEEP_OUT_PATH}")
        print(f"Appended {len(results)} rows -> {EXP_CSV_PATH}")


if __name__ == "__main__":
    main()

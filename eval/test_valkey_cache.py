#!/usr/bin/env python3
"""Standalone Valkey L1+L2 cache test & latency benchmark (read-only on prod/, zero LLM calls).

Tests against an ISOLATED Valkey DB index (default DB 15) and flushes it before/after,
so prod's DB 0 cache is never touched or polluted.

Covers:
  1. L1 exact-key normalization & single-MGET stats accuracy (chat miss + RAG hit != false miss)
  2. L2 guarded semantic paraphrase hits (real local ONNX BGE-base embeddings)
  3. All 4 frozen E2_cache_traps pairs from eval/eval_dataset.jsonl (0 false hits allowed)
  4. Adversarial guard traps (number swap, polarity flip, commit_sha bump, prompt_version bump)
  5. Ambiguous runner-up gap rejection (conflicting near-tie answers)
  6. Latency measurements (p50 / p95 ms) for L1 exact and L2 semantic (embed + Valkey)

Outputs:
  - eval/cache_test_results.json
  - appends 1 row to eval/experiments.csv (optional with --log-csv)
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PROD_BACKEND = ROOT / "prod" / "backend"
EVAL_DATASET = ROOT / "eval" / "eval_dataset.jsonl"
EVAL_MANIFEST = ROOT / "eval" / "eval_manifest.json"
EXPERIMENTS_CSV = ROOT / "eval" / "experiments.csv"
OUT_JSON = ROOT / "eval" / "cache_test_results.json"

# Import prod cache/router read-only (no edits to prod/)
sys.path.insert(0, str(PROD_BACKEND))
from app.cache import ValkeyCache, make_cache_key, make_semantic_scope, normalize_query  # noqa: E402
from app.router import route_query  # noqa: E402

# Use root retriever strictly for local ONNX BGE query embeddings + branch SHAs
sys.path.insert(0, str(ROOT))
from src.retriever import DEFAULT_EMBED_MODEL, K8sRetriever  # noqa: E402


def _pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[idx], 3)


def _load_e2_pairs() -> list[tuple[dict[str, Any], dict[str, Any]]]:
    by_pair: dict[str, dict[str, dict[str, Any]]] = {}
    with EVAL_DATASET.open("r", encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            if row.get("slice") == "E2_cache_traps":
                by_pair.setdefault(row["pair_id"], {})[row["pair_side"]] = row
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for pid in sorted(by_pair):
        sides = by_pair[pid]
        if "a" in sides and "b" in sides:
            pairs.append((sides["a"], sides["b"]))
    return pairs


def _keys_for(
    retriever: K8sRetriever,
    query: str,
    model: str = "qwen3.5:9b",
    prompt_version: str = "auto_json_v3",
    fusion: str = "dbsf",
    override_shas: list[str] | None = None,
) -> tuple[str, str, str, str, list[str]]:
    route = route_query(query, retriever.branches)
    shas = (
        override_shas
        if override_shas is not None
        else [retriever.branches[v].commit_sha for v in route.versions if v in retriever.branches]
    )
    rag_exact = make_cache_key(query, route.versions, shas, fusion, model, prompt_version)
    chat_exact = make_cache_key(query, ["chat"], ["chat"], "none", model, prompt_version)
    rag_scope = make_semantic_scope(
        query, route.versions, shas, route.identifiers, fusion, model, DEFAULT_EMBED_MODEL, prompt_version
    )
    chat_scope = make_semantic_scope(
        query, ["chat"], ["chat"], [], "none", model, DEFAULT_EMBED_MODEL, prompt_version
    )
    return chat_exact, rag_exact, chat_scope, rag_scope, route.versions


def _append_csv(summary: dict[str, Any]) -> None:
    eval_sha = ""
    if EVAL_MANIFEST.exists():
        eval_sha = json.loads(EVAL_MANIFEST.read_text(encoding="utf-8")).get("sha256", "")
    fieldnames = [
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
    ts = datetime.now(timezone.utc)
    run_id = f"cache_test_{ts.strftime('%Y%m%d_%H%M%S')}"
    notes = (
        f"valkey_db={summary['valkey_db']}; "
        f"passed={summary['passed']}/{summary['total']}; "
        f"l1_exact={summary['l1_exact_passed']}/{summary['l1_exact_total']}; "
        f"l1_p50={summary['l1_latency_ms']['p50']}ms; "
        f"l2_para={summary['l2_paraphrase_passed']}/{summary['l2_paraphrase_total']}; "
        f"l2_p50={summary['l2_latency_total_ms']['p50']}ms; "
        f"e2_traps_blocked={summary['e2_traps_passed']}/{summary['e2_traps_total']}; "
        f"adv_blocked={summary['adversarial_passed']}/{summary['adversarial_total']}; "
        f"gap_reject={summary['gap_check_passed']}; "
        f"stats_exact={summary['stats_exact_passed']}"
    )
    row = {k: "" for k in fieldnames}
    row.update(
        {
            "timestamp_utc": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "run_id": run_id,
            "stage": "cache_test",
            "eval_sha256": eval_sha,
            "fusion": "dbsf",
            "exclude_generated": False,
            "embed_device": summary["embed_device"],
            "model": "none_cache_only",
            "cache_mode": "valkey_l1_l2",
            "n_queries": summary["total"],
            "p50_ms": summary["l2_latency_total_ms"]["p50"],
            "p95_ms": summary["l2_latency_total_ms"]["p95"],
            "cost_usd": 0.0,
            "notes": notes,
        }
    )
    write_header = not EXPERIMENTS_CSV.exists()
    with EXPERIMENTS_CSV.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        if write_header:
            w.writeheader()
        w.writerow(row)


def main() -> int:
    ap = argparse.ArgumentParser(description="Standalone Valkey L1+L2 cache test suite")
    ap.add_argument("--valkey-url", default="redis://127.0.0.1:6379/15", help="Isolated Valkey DB URL")
    ap.add_argument("--threshold", type=float, default=0.94, help="L2 semantic cosine threshold")
    ap.add_argument("--gap", type=float, default=0.02, help="L2 runner-up gap threshold")
    ap.add_argument("--embed-device", default="cpu", help="cpu or cuda")
    ap.add_argument("--log-csv", action="store_true", help="Append summary row to eval/experiments.csv")
    args = ap.parse_args()

    os.environ["EMBED_DEVICE"] = args.embed_device
    cache = ValkeyCache(
        url=args.valkey_url,
        enabled=True,
        ttl_seconds=600,
        semantic_enabled=True,
        semantic_threshold=args.threshold,
        gap_threshold=args.gap,
    )
    if not cache.ping():
        print(f"ERROR: Valkey unreachable at {args.valkey_url}", file=sys.stderr)
        return 2

    # Always work on a clean isolated test DB
    cache.client.flushdb()
    retriever = K8sRetriever(embed_device=args.embed_device)
    # Warm up ONNX embedder once so cold model load isn't counted in latency
    _ = retriever.embed_query("warmup")

    checks: list[dict[str, Any]] = []
    l1_latencies: list[float] = []
    l2_total_latencies: list[float] = []
    l2_valkey_latencies: list[float] = []

    def record(group: str, name: str, passed: bool, detail: dict[str, Any]) -> None:
        checks.append({"group": group, "name": name, "passed": bool(passed), **detail})
        flag = "PASS" if passed else "FAIL"
        print(f"[{flag}] {group} :: {name} -> {detail}")

    try:
        # ------------------------------------------------------------------
        # 1. L1 Exact-Key Normalization + Single-MGET Stats Accuracy
        # ------------------------------------------------------------------
        s0 = cache.stats()
        seed_chat = "Hi"
        c_ex, r_ex, c_sc, r_sc, _ = _keys_for(retriever, seed_chat)
        cache.set(c_ex, {"answer": "Hey! What's up?"}, scope_key=c_sc, query_vec=retriever.embed_query(seed_chat), normalized_query=normalize_query(seed_chat))

        for variant in ["hi", "hi?", "  HI   !  ", "hi."]:
            vc_ex, vr_ex, _, _, _ = _keys_for(retriever, variant)
            t0 = time.perf_counter()
            hit = cache.get_exact_any([vc_ex, vr_ex])
            dt = (time.perf_counter() - t0) * 1000.0
            l1_latencies.append(dt)
            record("l1_exact", f"chat:{variant!r}", hit is not None and hit["answer"] == "Hey! What's up?", {"latency_ms": round(dt, 3)})

        # Seed a RAG exact entry and verify chat miss + RAG hit increments l1_hits=+1, l1_misses=+0
        seed_rag = "What is PodCertificateRequest in v1.36?"
        rc_ex, rr_ex, rc_sc, rr_sc, _ = _keys_for(retriever, seed_rag)
        rv = retriever.embed_query(seed_rag)
        cache.set(rr_ex, {"answer": "beta / defaultValue false / fromVersion 1.35"}, scope_key=rr_sc, query_vec=rv, normalized_query=normalize_query(seed_rag))

        sb = cache.stats()
        t0 = time.perf_counter()
        hit = cache.get_exact_any([rc_ex, rr_ex])
        dt = (time.perf_counter() - t0) * 1000.0
        l1_latencies.append(dt)
        sa = cache.stats()
        record("l1_exact", "rag_exact_normalized", hit is not None, {"latency_ms": round(dt, 3)})
        record(
            "stats_exact",
            "rag_l1_hit_no_false_miss",
            (sa["l1_hits"] - sb["l1_hits"] == 1) and (sa["l1_misses"] - sb["l1_misses"] == 0),
            {"d_l1_hits": sa["l1_hits"] - sb["l1_hits"], "d_l1_misses": sa["l1_misses"] - sb["l1_misses"]},
        )

        # ------------------------------------------------------------------
        # 2. L2 Guarded Semantic Paraphrase Hits
        # ------------------------------------------------------------------
        paraphrases = [
            ("pcr_v136_tell_me", "What is PodCertificateRequest in v1.36?", "Can you tell me about PodCertificateRequest in v1.36?"),
            ("pcr_v136_stage", "In Kubernetes v1.36, what is the stage of PodCertificateRequest?", "What stage is PodCertificateRequest in Kubernetes v1.36?"),
            ("pcr_v136_default", "What is the defaultValue of PodCertificateRequest in v1.36?", "In v1.36, what is PodCertificateRequest's defaultValue?"),
            ("chat_greeting", "good morning", "good morning!"),
        ]
        # Note: last one is identical after norm; replace with true paraphrase
        paraphrases[-1] = ("chat_how_are_you", "how are you doing today", "how are you doing")

        for name, q_seed, q_para in paraphrases:
            c_ex, r_ex, c_sc, r_sc, vers = _keys_for(retriever, q_seed)
            is_chat = name.startswith("chat_")
            ex_k = c_ex if is_chat else r_ex
            sc_k = c_sc if is_chat else r_sc
            cache.set(ex_k, {"answer": f"SEED:{name}"}, scope_key=sc_k, query_vec=retriever.embed_query(q_seed), normalized_query=normalize_query(q_seed))

            pc_ex, pr_ex, pc_sc, pr_sc, _ = _keys_for(retriever, q_para)
            sb = cache.stats()
            t0 = time.perf_counter()
            qv = retriever.embed_query(q_para)
            t1 = time.perf_counter()
            hit, sim, reason = cache.get_semantic_any([pc_sc, pr_sc], qv)
            t2 = time.perf_counter()
            dt_total = (t2 - t0) * 1000.0
            dt_valkey = (t2 - t1) * 1000.0
            l2_total_latencies.append(dt_total)
            l2_valkey_latencies.append(dt_valkey)
            sa = cache.stats()
            ok = hit is not None and hit["answer"] == f"SEED:{name}"
            record(
                "l2_paraphrase",
                name,
                ok,
                {"sim": sim, "reason": reason, "embed_plus_valkey_ms": round(dt_total, 3), "valkey_only_ms": round(dt_valkey, 3)},
            )
            if name == "pcr_v136_tell_me":
                record(
                    "stats_exact",
                    "rag_l2_hit_no_false_miss",
                    (sa["l2_hits"] - sb["l2_hits"] == 1) and (sa["l2_misses"] - sb["l2_misses"] == 0),
                    {"d_l2_hits": sa["l2_hits"] - sb["l2_hits"], "d_l2_misses": sa["l2_misses"] - sb["l2_misses"]},
                )

        # ------------------------------------------------------------------
        # 3. Frozen E2_cache_traps Safety (0 false hits allowed)
        # ------------------------------------------------------------------
        pairs = _load_e2_pairs()
        for qa, qb in pairs:
            pid = qa["pair_id"]
            _, ra_ex, _, ra_sc, _ = _keys_for(retriever, qa["query"])
            cache.set(
                ra_ex,
                {"answer": f"SIDE_A:{qa['id']}"},
                scope_key=ra_sc,
                query_vec=retriever.embed_query(qa["query"]),
                normalized_query=normalize_query(qa["query"]),
            )
            bc_ex, br_ex, bc_sc, br_sc, _ = _keys_for(retriever, qb["query"])
            l1_hit = cache.get_exact_any([bc_ex, br_ex])
            qv_b = retriever.embed_query(qb["query"])
            l2_hit, sim_b, reason_b = cache.get_semantic_any([bc_sc, br_sc], qv_b)
            ok = l1_hit is None and l2_hit is None
            record("e2_traps", pid, ok, {"l1_hit": l1_hit is not None, "l2_hit": l2_hit is not None, "sim": sim_b, "reason": reason_b})

        # ------------------------------------------------------------------
        # 4. Adversarial Guard Traps (must ALL miss)
        # ------------------------------------------------------------------
        adv_cases = [
            (
                "number_swap_port",
                "In Kubernetes v1.38, what does flag --port 8080 do?",
                "In Kubernetes v1.38, what does flag --port 9090 do?",
                {},
            ),
            (
                "polarity_swap_not",
                "In Kubernetes v1.38, is PodCertificateRequest enabled by default?",
                "In Kubernetes v1.38, is PodCertificateRequest not enabled by default?",
                {},
            ),
            (
                "polarity_swap_enabled_disabled",
                "In Kubernetes v1.38, is PodCertificateRequest enabled?",
                "In Kubernetes v1.38, is PodCertificateRequest disabled?",
                {},
            ),
            (
                "commit_sha_rotation",
                "In Kubernetes v1.38, explain ComponentFlagz feature gate.",
                "In Kubernetes v1.38, explain ComponentFlagz feature gate.",
                {"override_shas_b": ["deadbeef1234567890"]},
            ),
            (
                "prompt_version_bump",
                "In Kubernetes v1.38, explain ContainerStopSignals feature gate.",
                "In Kubernetes v1.38, explain ContainerStopSignals feature gate.",
                {"prompt_b": "auto_json_v4"},
            ),
            (
                "model_change",
                "In Kubernetes v1.38, explain MaxUnavailableStatefulSet feature gate.",
                "In Kubernetes v1.38, explain MaxUnavailableStatefulSet feature gate.",
                {"model_b": "qwen3.8:27b"},
            ),
        ]
        for name, qa_s, qb_s, opts in adv_cases:
            _, ra_ex, _, ra_sc, _ = _keys_for(retriever, qa_s)
            cache.set(
                ra_ex,
                {"answer": f"ADV_A:{name}"},
                scope_key=ra_sc,
                query_vec=retriever.embed_query(qa_s),
                normalized_query=normalize_query(qa_s),
            )
            bc_ex, br_ex, bc_sc, br_sc, _ = _keys_for(
                retriever,
                qb_s,
                model=opts.get("model_b", "qwen3.5:9b"),
                prompt_version=opts.get("prompt_b", "auto_json_v3"),
                override_shas=opts.get("override_shas_b"),
            )
            l1_hit = cache.get_exact_any([bc_ex, br_ex])
            qv_b = retriever.embed_query(qb_s)
            l2_hit, sim_b, reason_b = cache.get_semantic_any([bc_sc, br_sc], qv_b)
            record("adversarial", name, l1_hit is None and l2_hit is None, {"l1_hit": l1_hit is not None, "l2_hit": l2_hit is not None, "sim": sim_b, "reason": reason_b})

        # ------------------------------------------------------------------
        # 5. Runner-up Gap Rejection (conflicting answers in same scope)
        # ------------------------------------------------------------------
        q_g1 = "In v1.38, summarize how Pod scheduling works in Kubernetes."
        q_g2 = "In v1.38, briefly explain how Pod scheduling works in Kubernetes."
        q_gq = "In v1.38, give a quick summary of how Pod scheduling works in Kubernetes."
        _, g1_ex, _, g1_sc, _ = _keys_for(retriever, q_g1)
        _, g2_ex, _, g2_sc, _ = _keys_for(retriever, q_g2)
        cache.set(g1_ex, {"answer": "CONFLICTING_ANSWER_A"}, scope_key=g1_sc, query_vec=retriever.embed_query(q_g1), normalized_query=normalize_query(q_g1))
        cache.set(g2_ex, {"answer": "CONFLICTING_ANSWER_B"}, scope_key=g2_sc, query_vec=retriever.embed_query(q_g2), normalized_query=normalize_query(q_g2))
        sb = cache.stats()
        _, _, gq_sc_c, gq_sc_r, _ = _keys_for(retriever, q_gq)
        ghit, gsim, greason = cache.get_semantic_any([gq_sc_c, gq_sc_r], retriever.embed_query(q_gq))
        sa = cache.stats()
        record(
            "gap_check",
            "conflicting_near_tie_rejected",
            ghit is None and greason == "ambiguous_gap" and (sa["l2_gap_rejected"] - sb["l2_gap_rejected"] == 1),
            {"hit": ghit is not None, "sim": gsim, "reason": greason, "d_gap_rejected": sa["l2_gap_rejected"] - sb["l2_gap_rejected"]},
        )

        # Final stats snapshot before flush
        final_stats = cache.stats()
    finally:
        cache.client.flushdb()

    def _grp(g: str) -> tuple[int, int]:
        rows = [c for c in checks if c["group"] == g]
        return sum(1 for r in rows if r["passed"]), len(rows)

    passed = sum(1 for c in checks if c["passed"])
    total = len(checks)
    l1_p, l1_t = _grp("l1_exact")
    l2_p, l2_t = _grp("l2_paraphrase")
    e2_p, e2_t = _grp("e2_traps")
    adv_p, adv_t = _grp("adversarial")
    gap_p, gap_t = _grp("gap_check")
    st_p, st_t = _grp("stats_exact")

    summary = {
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "valkey_db": args.valkey_url.rsplit("/", 1)[-1],
        "embed_device": args.embed_device,
        "embed_model": DEFAULT_EMBED_MODEL,
        "semantic_threshold": args.threshold,
        "gap_threshold": args.gap,
        "passed": passed,
        "total": total,
        "l1_exact_passed": l1_p,
        "l1_exact_total": l1_t,
        "l2_paraphrase_passed": l2_p,
        "l2_paraphrase_total": l2_t,
        "e2_traps_passed": e2_p,
        "e2_traps_total": e2_t,
        "adversarial_passed": adv_p,
        "adversarial_total": adv_t,
        "gap_check_passed": gap_p == gap_t,
        "stats_exact_passed": st_p == st_t,
        "l1_latency_ms": {
            "p50": _pct(l1_latencies, 50),
            "p95": _pct(l1_latencies, 95),
            "mean": round(statistics.mean(l1_latencies), 3) if l1_latencies else 0.0,
        },
        "l2_latency_total_ms": {
            "p50": _pct(l2_total_latencies, 50),
            "p95": _pct(l2_total_latencies, 95),
            "mean": round(statistics.mean(l2_total_latencies), 3) if l2_total_latencies else 0.0,
        },
        "l2_latency_valkey_only_ms": {
            "p50": _pct(l2_valkey_latencies, 50),
            "p95": _pct(l2_valkey_latencies, 95),
            "mean": round(statistics.mean(l2_valkey_latencies), 3) if l2_valkey_latencies else 0.0,
        },
        "valkey_stats_before_flush": final_stats,
        "checks": checks,
    }

    OUT_JSON.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\n=== CACHE TEST SUMMARY: {passed}/{total} PASSED ===")
    print(f"L1 exact latency : p50={summary['l1_latency_ms']['p50']}ms  p95={summary['l1_latency_ms']['p95']}ms")
    print(f"L2 total latency : p50={summary['l2_latency_total_ms']['p50']}ms  p95={summary['l2_latency_total_ms']['p95']}ms (embed + Valkey)")
    print(f"L2 valkey only   : p50={summary['l2_latency_valkey_only_ms']['p50']}ms  p95={summary['l2_latency_valkey_only_ms']['p95']}ms")
    print(f"Saved -> {OUT_JSON}")
    if args.log_csv:
        _append_csv(summary)
        print(f"Appended 1 row -> {EXPERIMENTS_CSV}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())

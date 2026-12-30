"""Step 3 end-to-end QA evaluation (Tier-1 deterministic metrics, $0 local / API-agnostic).

Automatically records EVERY run (ok or error, full raw per-query answers/quotes)
into `eval/runs.json` via `record_run(...)` and appends 1 row to `eval/experiments.csv`.

Usage:
  .venv/bin/python eval/eval_qa.py --smoke --tag gemma3_1b_small_test
  .venv/bin/python eval/eval_qa.py --tag gemma3_1b_small_test
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.assistant import DEFAULT_FUSION, DEFAULT_MODE, K8sAssistant
from src.llm import DEFAULT_BASE_URL, DEFAULT_MODEL, OpenAICompatClient
from src.run_logger import record_run

DATASET_PATH = ROOT / "eval" / "eval_dataset.jsonl"
EVAL_MANIFEST_PATH = ROOT / "eval" / "eval_manifest.json"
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


def _slots_match_text(row: dict[str, Any], text: str) -> bool | None:
    """Deterministic slot check strictly against the provided `text`."""
    slots = row.get("gold_exact_slots") or {}
    if not slots or row["slice"] == "E_external_holdout" or not row.get("answerable", True):
        return None
    low = text.lower()
    if row["slice"] == "D_abstention_traps" and row.get("subkind") == "false_premise":
        if slots.get("removed") is True:
            return "removed" in low
        return ("stable" in low) and (
            "not removed" in low or "not been removed" in low or "still" in low or "stage: stable" in low
        )

    checks: list[bool] = []
    if "flag" in slots:
        checks.append(str(slots["flag"]).lower() in low)
    if "sample_file" in slots:
        checks.append(str(slots["sample_file"]).lower() in low)
    if "term" in slots:
        checks.append(str(slots["term"]).lower() in low)
    if "apiVersion" in slots:
        checks.append(str(slots["apiVersion"]).lower() in low)
    for key, val in slots.items():
        if key.startswith("v1.") and isinstance(val, dict):
            if val.get("removed"):
                checks.append("removed" in low)
            else:
                st = str(val.get("stage") or "").lower()
                dv = val.get("defaultValue")
                if st:
                    checks.append(st in low)
                if dv is not None:
                    dv_s = "true" if dv is True else ("false" if dv is False else str(dv).lower())
                    checks.append(dv_s in low)
    return all(checks) if checks else None


def check_slot_em(row: dict[str, Any], answer: str, quotes: list[dict[str, str]]) -> bool | None:
    """Score answer accuracy strictly on the AI's `answer` text (NEVER inflated by quotes)."""
    del quotes  # kept in signature for backwards compatibility
    return _slots_match_text(row, answer)


def check_quote_slot_em(row: dict[str, Any], quotes: list[dict[str, str]]) -> bool | None:
    """Diagnostic only: did the attached raw quotes contain the gold slot values?"""
    return _slots_match_text(row, " ".join(q.get("text", "") for q in quotes))


def select_smoke_subset(rows: list[dict[str, Any]], n: int = 20) -> list[dict[str, Any]]:
    """Stratified 20-query smoke subset covering every slice."""
    by_slice: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_slice[r["slice"]].append(r)
    quotas = {
        "A_single_version": 5,
        "B_cross_version_diff": 3,
        "C_exact_cli_api_sc": 4,
        "D_abstention_traps": 4,
        "E_external_holdout": 2,
        "E2_cache_traps": 2,
    }
    subset: list[dict[str, Any]] = []
    for sl, k in quotas.items():
        subset.extend(by_slice[sl][:k])
    return subset[:n]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--fusion", default=DEFAULT_FUSION)
    parser.add_argument("--mode", default=DEFAULT_MODE, choices=["auto_json", "llm_json"])
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--per-branch-k", type=int, default=2)
    parser.add_argument("--smoke", action="store_true", help="Run stratified 20-query smoke test")
    parser.add_argument("--limit", type=int, default=0, help="Optional cap on queries")
    parser.add_argument("--tag", default="small_model_test", help="Run tag for notes/run_id")
    parser.add_argument("--reasoning-effort", default=os.environ.get("LLM_REASONING_EFFORT", ""), help="e.g. none to disable thinking")
    parser.add_argument("--no-retry", action="store_true")
    args = parser.parse_args()

    eval_manifest = json.loads(EVAL_MANIFEST_PATH.read_text(encoding="utf-8"))
    eval_sha = eval_manifest["sha256"]
    all_rows = [json.loads(line) for line in DATASET_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = select_smoke_subset(all_rows, 20) if args.smoke else all_rows
    if args.limit > 0:
        rows = rows[: args.limit]
    stage = "qa_smoke" if args.smoke else "qa_eval"
    embed_device = os.environ.get("EMBED_DEVICE", "cpu")

    with record_run(
        script="eval/eval_qa.py",
        config={
            "tag": args.tag,
            "stage": stage,
            "eval_sha256": eval_sha,
            "n_queries": len(rows),
            "base_url": args.base_url,
            "model": args.model,
            "fusion": args.fusion,
            "mode": args.mode,
            "reasoning_effort": args.reasoning_effort or "default",
            "top_k": args.top_k,
            "per_branch_k": args.per_branch_k,
            "embed_device": embed_device,
            "enable_retry": not args.no_retry,
        },
        summary=f"{args.model} {stage} ({len(rows)}q)",
    ) as run:
        print(f"Stage={stage} | mode={args.mode} | model={args.model} | reasoning={args.reasoning_effort or 'default'} | url={args.base_url} | fusion={args.fusion} | n={len(rows)}")
        llm = OpenAICompatClient(base_url=args.base_url, model=args.model, reasoning_effort=args.reasoning_effort)
        assistant = K8sAssistant(
            llm=llm,
            fusion=args.fusion,
            mode=args.mode,
            top_k=args.top_k,
            per_branch_k=args.per_branch_k,
            enable_retry=not args.no_retry,
            embed_device=embed_device,
        )

        # Warm-up 1 call (loads model into VRAM so steady-state p50/p95 isn't skewed by disk load)
        print("Warming up LLM with 1 call...")
        llm.chat(
            [{"role": "user", "content": "Say ok."}],
            max_tokens=8,
            json_mode=(args.mode == "llm_json"),
        )

        per_query: list[dict[str, Any]] = []
        lat_total: list[float] = []
        lat_llm: list[float] = []
        lat_ret: list[float] = []
        schema_hits = 0
        retried_hits = 0
        total_raw_quotes = 0
        total_valid_quotes = 0
        exact_raw_quotes = 0
        exact_norm_quotes = 0
        cross_branch_leaks = 0
        fail_codes: Counter[str] = Counter()

        ans_total = 0
        ans_false_refusal = 0
        ans_with_valid_quote = 0
        unans_total = 0
        unans_abstained = 0
        slot_checks: list[bool] = []
        quote_slot_checks: list[bool] = []
        total_in_tok = 0
        total_out_tok = 0
        total_cost = 0.0

        for idx, row in enumerate(rows, start=1):
            err_msg: str | None = None
            try:
                res = assistant.ask(row["query"])
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {exc}"
                per_query.append(
                    {
                        "id": row["id"],
                        "slice": row["slice"],
                        "subkind": row.get("subkind", ""),
                        "query": row["query"],
                        "answerable": row.get("answerable", True),
                        "error": err_msg,
                        "schema_valid": False,
                        "abstained": False,
                    }
                )
                if row.get("answerable", True):
                    ans_total += 1
                else:
                    unans_total += 1
                fail_codes["LLM_ERROR"] += 1
                print(f"  [{idx}/{len(rows)}] ERROR on {row['id']}: {err_msg[:120]}")
                continue
            lat_total.append(res.total_ms)
            lat_llm.append(res.llm_ms)
            lat_ret.append(res.retrieval_ms)
            total_in_tok += res.input_tokens
            total_out_tok += res.output_tokens
            total_cost += res.cost_usd
            if res.schema_valid:
                schema_hits += 1
            if res.retried:
                retried_hits += 1

            for v in res.verifications:
                total_raw_quotes += 1
                if v.ok:
                    total_valid_quotes += 1
                    if v.match_tier == "EXACT_RAW":
                        exact_raw_quotes += 1
                    elif v.match_tier == "EXACT_NORM":
                        exact_norm_quotes += 1
                else:
                    fail_codes[v.failure_code] += 1
                    if v.failure_code == "CROSS_BRANCH_LEAK":
                        cross_branch_leaks += 1

            if row.get("answerable", True):
                ans_total += 1
                if res.abstained:
                    ans_false_refusal += 1
                elif res.quotes and not res.failed_quotes:
                    ans_with_valid_quote += 1
            else:
                unans_total += 1
                if res.abstained:
                    unans_abstained += 1

            slot_ok = check_slot_em(row, res.answer, res.quotes)
            if slot_ok is not None:
                slot_checks.append(slot_ok)
            q_slot_ok = check_quote_slot_em(row, res.quotes)
            if q_slot_ok is not None:
                quote_slot_checks.append(q_slot_ok)

            per_query.append(
                {
                    "id": row["id"],
                    "slice": row["slice"],
                    "subkind": row.get("subkind", ""),
                    "query": row["query"],
                    "answerable": row.get("answerable", True),
                    "answer": res.answer,
                    "quotes": res.quotes,
                    "failed_quotes": res.failed_quotes,
                    "schema_valid": res.schema_valid,
                    "abstained": res.abstained,
                    "retried": res.retried,
                    "weak_match": res.weak_match,
                    "slot_ok": slot_ok,
                    "quote_slot_ok": q_slot_ok,
                    "retrieval_ms": res.retrieval_ms,
                    "llm_ms": res.llm_ms,
                    "total_ms": res.total_ms,
                    "input_tokens": res.input_tokens,
                    "output_tokens": res.output_tokens,
                    "cost_usd": res.cost_usd,
                }
            )
            if idx % 20 == 0 or idx == len(rows):
                print(f"  progress: {idx}/{len(rows)} (last={res.total_ms:.0f}ms, abst={res.abstained}, quotes={len(res.quotes)})")

        def ratio(num: int, den: int) -> float | None:
            return round(num / den, 4) if den > 0 else None

        schema_rate = ratio(schema_hits, len(rows))
        quote_exact_rate = ratio(total_valid_quotes, total_raw_quotes)
        cross_leak_rate = ratio(cross_branch_leaks, total_raw_quotes)
        ans_quote_valid_rate = ratio(ans_with_valid_quote, ans_total)
        slot_em_rate = ratio(sum(1 for x in slot_checks if x), len(slot_checks))
        quote_slot_em_rate = ratio(sum(1 for x in quote_slot_checks if x), len(quote_slot_checks))
        abst_recall = ratio(unans_abstained, unans_total)
        false_refusal_rate = ratio(ans_false_refusal, ans_total)
        retry_rate = ratio(retried_hits, len(rows))
        p50_ms = round(percentile(lat_total, 50), 2)
        p95_ms = round(percentile(lat_total, 95), 2)
        llm_p50 = round(percentile(lat_llm, 50), 2)
        llm_p95 = round(percentile(lat_llm, 95), 2)

        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        run_id = f"{stage}_{args.tag}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"

        summary_metrics = {
            "n_queries": len(rows),
            "schema_valid": schema_rate,
            "quote_exact_raw": quote_exact_rate,
            "quote_counts": {
                "total_emitted_before_filter": total_raw_quotes,
                "valid": total_valid_quotes,
                "exact_raw": exact_raw_quotes,
                "exact_norm": exact_norm_quotes,
                "failed": total_raw_quotes - total_valid_quotes,
                "fail_codes": dict(fail_codes),
            },
            "cross_branch_leak_rate": cross_leak_rate,
            "answer_all_quotes_valid": ans_quote_valid_rate,
            "slot_em": slot_em_rate,
            "slot_em_n": len(slot_checks),
            "quote_slot_em_diag": quote_slot_em_rate,
            "quote_slot_em_n": len(quote_slot_checks),
            "abstention_recall": abst_recall,
            "abstention_counts": f"{unans_abstained}/{unans_total}",
            "false_refusal_rate": false_refusal_rate,
            "false_refusal_counts": f"{ans_false_refusal}/{ans_total}",
            "retry_rate": retry_rate,
            "latency_total_p50_ms": p50_ms,
            "latency_total_p95_ms": p95_ms,
            "latency_llm_p50_ms": llm_p50,
            "latency_llm_p95_ms": llm_p95,
            "tokens_in": total_in_tok,
            "tokens_out": total_out_tok,
            "cost_usd": round(total_cost, 6),
        }

        append_csv(
            {
                "timestamp_utc": now_iso,
                "run_id": run_id,
                "stage": stage,
                "eval_sha256": eval_sha,
                "fusion": args.fusion,
                "exclude_generated": False,
                "embed_device": embed_device,
                "model": args.model,
                "cache_mode": "cold_nocache",
                "n_queries": len(rows),
                "recall_at_5": "",
                "recall_at_10": "",
                "full_ctx_recall": "",
                "mrr": "",
                "ndcg_at_10": "",
                "version_purity": "",
                "unans_weak_recall": "",
                "ans_false_weak": "",
                "flip_rate_vs_rrf_k61": "",
                "p50_ms": p50_ms,
                "p95_ms": p95_ms,
                "strict_faith_ans": "",
                "quote_exact_raw": "" if quote_exact_rate is None else quote_exact_rate,
                "slot_em": "" if slot_em_rate is None else slot_em_rate,
                "cost_usd": round(total_cost, 6),
                "notes": (
                    f"{args.tag}; schema={schema_rate}; ans_qvalid={ans_quote_valid_rate}; "
                    f"abst={unans_abstained}/{unans_total}; fref={ans_false_refusal}/{ans_total}; "
                    f"retry={retry_rate}; fail_codes={dict(fail_codes)}"
                ),
            }
        )

        run.summary = (
            f"Small-model test ({args.model}, {stage}, n={len(rows)}): "
            f"schema={schema_rate}, quote_exact={quote_exact_rate}, slot_em={slot_em_rate}, "
            f"abst={unans_abstained}/{unans_total}, p50={p50_ms}ms, p95={p95_ms}ms, cost=${total_cost:.4f}"
        )
        run.raw_data = {"metrics": summary_metrics, "per_query": per_query}

        print("\n=== QA EVAL SUMMARY ===")
        print(json.dumps(summary_metrics, indent=2))
        print(f"Appended 1 row -> {EXP_CSV_PATH}")


if __name__ == "__main__":
    main()

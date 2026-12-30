"""Standalone special audit runner that saves FULL retrieved docs alongside every Q&A.

Designed specifically for rigorous LLM-as-judge / human faithfulness audits:
- Does NOT modify `eval/runs.json`, `eval/experiments.csv`, or `LOG.md`.
- Imports existing modules read-only (`src/retriever.py`, `src/assistant.py`, `src/llm.py`, `src/verifier.py`).
- Writes a self-contained pretty-printed JSON file (default: `eval/context_audit_run.json`)
  containing the question, gold key, EVERY retrieved chunk sent to the LLM (full raw_text,
  version, file, lines, scores, source), the model's answer, verified quotes, and timings.

Usage:
  .venv/bin/python eval/run_with_context.py --model qwen3.8:27b --reasoning-effort none
  .venv/bin/python eval/run_with_context.py --model gemma4:e2b --reasoning-effort none --smoke
  .venv/bin/python eval/run_with_context.py --model qwen3.8:27b --reasoning-effort none --ids A-006,B-001,C-003,C-017,C-023,D-013,E-003,E-013
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.assistant import (
    ABSTAIN_MSG,
    DEFAULT_FUSION,
    DEFAULT_MAX_TOKENS,
    PLAIN_SYSTEM_PROMPT,
    _auto_select_quotes,
    _format_context,
    _is_abstention_text,
)
from src.llm import DEFAULT_BASE_URL, DEFAULT_MODEL, OpenAICompatClient
from src.retriever import K8sRetriever
from src.verifier import QuoteVerifier

DATASET_PATH = ROOT / "eval" / "eval_dataset.jsonl"
EVAL_MANIFEST_PATH = ROOT / "eval" / "eval_manifest.json"
DEFAULT_OUT_PATH = ROOT / "eval" / "context_audit_run.json"


def select_smoke_subset(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    quotas = {
        "A_single_version": 5,
        "B_cross_version_diff": 3,
        "C_exact_cli_api_sc": 4,
        "D_abstention_traps": 4,
        "E_external_holdout": 2,
        "E2_cache_traps": 2,
    }
    by_slice: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_slice.setdefault(r["slice"], []).append(r)
    out: list[dict[str, Any]] = []
    for sl, k in quotas.items():
        out.extend(by_slice.get(sl, [])[:k])
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Save full retrieved docs + Q&A into a standalone JSON for LLM-as-judge.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--fusion", default=DEFAULT_FUSION)
    parser.add_argument("--reasoning-effort", default=os.environ.get("LLM_REASONING_EFFORT", ""))
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--per-branch-k", type=int, default=2)
    parser.add_argument("--max-ctx-chunks", type=int, default=8)
    parser.add_argument("--max-chars-per-chunk", type=int, default=1600)
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument("--smoke", action="store_true", help="Run stratified 20-query subset")
    parser.add_argument("--ids", default="", help="Comma-separated query IDs to run (e.g. B-001,C-003,E-013)")
    parser.add_argument("--limit", type=int, default=0, help="Optional cap on number of queries")
    parser.add_argument("--out", default=str(DEFAULT_OUT_PATH), help="Output JSON path")
    args = parser.parse_args()

    embed_device = os.environ.get("EMBED_DEVICE", "cpu")
    eval_manifest = json.loads(EVAL_MANIFEST_PATH.read_text(encoding="utf-8"))
    eval_sha = eval_manifest["sha256"]
    all_rows = [json.loads(line) for line in DATASET_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]

    if args.ids.strip():
        wanted = {x.strip() for x in args.ids.split(",") if x.strip()}
        rows = [r for r in all_rows if r["id"] in wanted]
    elif args.smoke:
        rows = select_smoke_subset(all_rows)
    else:
        rows = all_rows

    if args.limit > 0:
        rows = rows[: args.limit]

    print(
        f"Context audit run | model={args.model} | reasoning={args.reasoning_effort or 'default'} "
        f"| fusion={args.fusion} | n={len(rows)} | out={args.out}"
    )

    retriever = K8sRetriever(embed_device=embed_device)
    verifier = QuoteVerifier()
    llm = OpenAICompatClient(
        base_url=args.base_url,
        model=args.model,
        reasoning_effort=args.reasoning_effort,
    )

    # Warm-up 1 call so timings reflect steady state
    llm.chat([{"role": "user", "content": "Say ok."}], max_tokens=8, json_mode=False)

    items: list[dict[str, Any]] = []
    t_run = time.perf_counter()

    for idx, row in enumerate(rows, start=1):
        q = row["query"]
        t_total = time.perf_counter()

        # 1) Retrieve (exact same logic as K8sAssistant.ask)
        t_ret = time.perf_counter()
        ret = retriever.search(
            q,
            top_k=args.top_k,
            per_branch_k=args.per_branch_k,
            fusion=args.fusion,
            fetch_linked_gates=True,
            enable_fallback=True,
        )
        ret_ms = (time.perf_counter() - t_ret) * 1000.0

        # Order feature_gate chunks first on lifecycle queries (matching src/assistant.py)
        q_low = q.lower()
        if any(kw in q_low for kw in ("feature gate", "stage", "default", "defaultvalue", "removed")):
            ordered_chunks = sorted(
                ret.chunks,
                key=lambda c: (
                    0 if c.doc_kind == "feature_gate" else 1,
                    0 if c.source in ("exact_ident", "linked_gate") else 1,
                ),
            )
            ctx_chunks = ordered_chunks[: args.max_ctx_chunks]
        else:
            ctx_chunks = ret.chunks[: args.max_ctx_chunks]

        retrieved_docs_record = [
            {
                "excerpt_num": i,
                "version": c.version,
                "file": c.file,
                "start_line": c.start_line,
                "end_line": c.end_line,
                "doc_kind": c.doc_kind,
                "is_generated": c.is_generated,
                "source": c.source,
                "score": round(float(c.score), 4),
                "dense_score": round(float(c.dense_score), 4) if c.dense_score is not None else None,
                "bm25_score": round(float(c.bm25_score), 4) if c.bm25_score is not None else None,
                "linked_gates": c.linked_gates,
                "raw_text_full": c.raw_text,
                "raw_text_sent_to_llm": c.raw_text[: args.max_chars_per_chunk],
                "was_truncated_for_llm": len(c.raw_text) > args.max_chars_per_chunk,
            }
            for i, c in enumerate(ctx_chunks, start=1)
        ]

        # 2) Weak-match abstention or LLM call
        if ret.weak_match and not ret.fallback_used:
            answer = ABSTAIN_MSG
            abstained = True
            raw_quotes: list[dict[str, str]] = []
            verifications = []
            verified_quotes: list[dict[str, str]] = []
            llm_ms = 0.0
            in_tok = 0
            out_tok = 0
            cost_usd = 0.0
            llm_called = False
        else:
            context_block = _format_context(ctx_chunks, max_chars_per_chunk=args.max_chars_per_chunk)
            user_msg = (
                f"Question: {q}\n"
                f"Target version(s): {', '.join(ret.route.versions)}\n\n"
                f"Documentation excerpts:\n{context_block}"
            )
            messages = [
                {"role": "system", "content": PLAIN_SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ]
            resp = llm.chat(messages, temperature=0.0, max_tokens=args.max_tokens, json_mode=False)
            answer = resp.text.strip() or ABSTAIN_MSG
            abstained = _is_abstention_text(answer)
            raw_quotes = (
                []
                if abstained
                else _auto_select_quotes(ctx_chunks, q, answer, ret.route.versions, ret.route.is_diff)
            )
            verifications = verifier.verify_all(raw_quotes)
            verified_quotes = [rq for rq, v in zip(raw_quotes, verifications) if v.ok]
            llm_ms = resp.latency_ms
            in_tok = resp.input_tokens
            out_tok = resp.output_tokens
            cost_usd = resp.cost_usd
            llm_called = True

        total_ms = (time.perf_counter() - t_total) * 1000.0
        items.append(
            {
                "id": row["id"],
                "slice": row["slice"],
                "subkind": row.get("subkind", ""),
                "query": q,
                "answerable": row.get("answerable", True),
                "gold_sources": row.get("gold_sources", []),
                "gold_exact_slots": row.get("gold_exact_slots", {}),
                "route": {
                    "mode": ret.route.mode,
                    "versions": ret.route.versions,
                    "is_diff": ret.route.is_diff,
                    "identifiers": ret.route.identifiers,
                },
                "weak_match": ret.weak_match,
                "fallback_used": ret.fallback_used,
                "linked_gates_fetched": ret.linked_gates_fetched,
                "llm_called": llm_called,
                "abstained": abstained,
                "answer": answer,
                "quotes": verified_quotes,
                "quote_verifications": [
                    {
                        "ok": v.ok,
                        "match_tier": v.match_tier,
                        "failure_code": v.failure_code,
                        "version": v.version,
                        "file": v.file,
                        "line_start": v.line_start,
                        "line_end": v.line_end,
                    }
                    for v in verifications
                ],
                "retrieved_docs_count": len(retrieved_docs_record),
                "any_doc_truncated": any(d["was_truncated_for_llm"] for d in retrieved_docs_record),
                "retrieved_docs": retrieved_docs_record,
                "latency_ms": {
                    "retrieval": round(ret_ms, 2),
                    "llm": round(llm_ms, 2),
                    "total": round(total_ms, 2),
                },
                "tokens": {"in": in_tok, "out": out_tok},
                "cost_usd": round(cost_usd, 8),
            }
        )
        print(
            f"  [{idx}/{len(rows)}] {row['id']} ({row['slice']}) | "
            f"docs={len(retrieved_docs_record)} | trunc={sum(d['was_truncated_for_llm'] for d in retrieved_docs_record)} | "
            f"quotes={len(verified_quotes)} | {total_ms:.0f}ms"
        )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "metadata": {
            "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "eval_sha256": eval_sha,
            "model": args.model,
            "base_url": args.base_url,
            "reasoning_effort": args.reasoning_effort or "default",
            "fusion": args.fusion,
            "embed_device": embed_device,
            "top_k": args.top_k,
            "per_branch_k": args.per_branch_k,
            "max_ctx_chunks": args.max_ctx_chunks,
            "max_chars_per_chunk": args.max_chars_per_chunk,
            "n_queries": len(items),
            "duration_s": round(time.perf_counter() - t_run, 2),
            "system_prompt": PLAIN_SYSTEM_PROMPT,
        },
        "items": items,
    }
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nSaved -> {out_path} ({out_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()

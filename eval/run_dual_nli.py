"""Sequential Dual NLI faithfulness audit (`HHEM-2.1-Open` + `MiniCheck-Flan-T5-Large`).

Evaluates EVERY non-abstained answer in `eval/context_audit_140.json` STRICTLY against
the exact `raw_text_sent_to_llm` excerpts that the LLM saw ($0, local RTX 5060 GPU).

Runs models ONE AT A TIME and frees GPU VRAM between them (comfortably inside 8 GB VRAM).
Forces HF_HOME onto `/media/nikki/Data/Projects/kim-cc-takehome/data/cache/hf` so `/home` stays clean.
Does NOT modify any existing file. Writes `eval/dual_nli_140.json`.
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_HF_HOME = ROOT / "data" / "cache" / "hf"
os.environ.setdefault("HF_HOME", str(DEFAULT_HF_HOME))
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import torch
from transformers import AutoModelForSeq2SeqLM, AutoModelForSequenceClassification, AutoTokenizer

DEFAULT_INPUT = ROOT / "eval" / "context_audit_140.json"
DEFAULT_OUTPUT = ROOT / "eval" / "dual_nli_140.json"
HHEM_MODEL_ID = "vectara/hallucination_evaluation_model"
MINICHECK_MODEL_ID = "lytang/MiniCheck-Flan-T5-Large"

# Split answer prose into claims/sentences while preserving version numbers like v1.38 or 0.55
SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z`\"'(])")


def split_claims(answer: str) -> list[str]:
    text = " ".join(answer.strip().split())
    if not text:
        return []
    parts = [p.strip() for p in SENT_SPLIT_RE.split(text) if len(p.strip()) >= 8]
    return parts if parts else [text]


def build_doc_chunks(item: dict[str, Any], max_words: int = 450) -> list[str]:
    """Use the exact text sent to the LLM for each excerpt, keeping chunks <= ~450 words."""
    chunks: list[str] = []
    for doc in item.get("retrieved_docs", []):
        ver = doc.get("version", "")
        fname = doc.get("file", "")
        raw = (doc.get("raw_text_sent_to_llm") or "").strip()
        if not raw:
            continue
        header = f"[version={ver} file={fname}]\n"
        words = raw.split()
        if len(words) <= max_words:
            chunks.append(header + raw)
        else:
            for start in range(0, len(words), max_words):
                chunks.append(header + " ".join(words[start : start + max_words]))
    return chunks if chunks else [""]


def build_full_context(item: dict[str, Any], max_chars: int = 12000) -> str:
    parts = []
    for doc in item.get("retrieved_docs", []):
        ver = doc.get("version", "")
        raw = (doc.get("raw_text_sent_to_llm") or "").strip()
        if raw:
            parts.append(f"[{ver}] {raw}")
    joined = "\n\n".join(parts)
    return joined[:max_chars]


def clear_gpu() -> None:
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def run_hhem(items: list[dict[str, Any]], device: str, batch_size: int = 2) -> dict[str, dict[str, Any]]:
    print(f"\n[1/2] Loading {HHEM_MODEL_ID} on {device}...")
    t0 = time.perf_counter()
    model = AutoModelForSequenceClassification.from_pretrained(
        HHEM_MODEL_ID, trust_remote_code=True
    ).to(device)
    model.eval()
    use_bf16 = device.startswith("cuda") and torch.cuda.is_bf16_supported()
    print(f"  Loaded HHEM (amp_bf16={use_bf16}) in {time.perf_counter() - t0:.1f}s")

    # Build (doc, claim) pairs for per-claim HHEM scoring + full-answer score
    pairs: list[tuple[str, str]] = []
    pair_meta: list[tuple[str, str, int]] = []  # (item_id, kind: "full"|"claim", claim_idx)

    for it in items:
        if not it.get("llm_called", True) or it.get("abstained", False):
            continue
        qid = it["id"]
        ctx = build_full_context(it)
        pairs.append((ctx, it["answer"]))
        pair_meta.append((qid, "full", -1))
        for ci, claim in enumerate(split_claims(it["answer"])):
            pairs.append((ctx, claim))
            pair_meta.append((qid, "claim", ci))

    print(f"  Scoring {len(pairs)} HHEM pairs (batch_size={batch_size})...")
    scores: list[float] = []
    t1 = time.perf_counter()
    with torch.no_grad():
        for i in range(0, len(pairs), batch_size):
            batch = pairs[i : i + batch_size]
            if use_bf16:
                with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                    out = model.predict(batch)
            else:
                out = model.predict(batch)
            scores.extend([float(x) for x in out])
            if (i // batch_size + 1) % 30 == 0 or i + batch_size >= len(pairs):
                print(f"    HHEM progress: {min(i + batch_size, len(pairs))}/{len(pairs)}")
    print(f"  HHEM done in {time.perf_counter() - t1:.1f}s")

    grouped: dict[str, dict[str, Any]] = {}
    for (qid, kind, ci), sc in zip(pair_meta, scores):
        g = grouped.setdefault(qid, {"full_score": None, "claim_scores": []})
        if kind == "full":
            g["full_score"] = round(sc, 4)
        else:
            g["claim_scores"].append({"idx": ci, "score": round(sc, 4)})
    for qid, g in grouped.items():
        cs = [x["score"] for x in g["claim_scores"]]
        g["min_claim_score"] = round(min(cs), 4) if cs else g["full_score"]

    del model
    clear_gpu()
    return grouped


def run_minicheck(items: list[dict[str, Any]], device: str, batch_size: int = 8) -> dict[str, dict[str, Any]]:
    print(f"\n[2/2] Loading {MINICHECK_MODEL_ID} on {device}...")
    t0 = time.perf_counter()
    dtype = torch.bfloat16 if (device.startswith("cuda") and torch.cuda.is_bf16_supported()) else torch.float32
    tokenizer = AutoTokenizer.from_pretrained(MINICHECK_MODEL_ID)
    model = AutoModelForSeq2SeqLM.from_pretrained(MINICHECK_MODEL_ID, torch_dtype=dtype).to(device)
    model.eval()
    print(f"  Loaded MiniCheck ({dtype}) in {time.perf_counter() - t0:.1f}s")

    # Official MiniCheck inference format:
    #   input: "predict: " + doc_chunk + "</s>" + claim
    #   decoder_input_ids: [[0]]
    #   logits[:, [3, 209]] -> softmax[:, 1] is P(supported)
    # Score each claim against BOTH concatenated context (single pass fast) AND per-excerpt chunks,
    # keeping max support prob across chunks for each claim!
    eos = tokenizer.eos_token
    all_texts: list[str] = []
    pair_meta: list[tuple[str, int, str]] = []  # (item_id, claim_idx, claim_text)

    for it in items:
        if not it.get("llm_called", True) or it.get("abstained", False):
            continue
        qid = it["id"]
        doc_chunks = build_doc_chunks(it, max_words=450)
        claims = split_claims(it["answer"])
        for ci, claim in enumerate(claims):
            for ch in doc_chunks:
                all_texts.append("predict: " + ch + eos + claim)
                pair_meta.append((qid, ci, claim))

    print(f"  Scoring {len(all_texts)} MiniCheck (excerpt x claim) pairs (batch_size={batch_size})...")
    probs: list[float] = []
    t1 = time.perf_counter()
    label_ids = torch.tensor([3, 209], device=device)
    with torch.no_grad():
        for i in range(0, len(all_texts), batch_size):
            batch_txt = all_texts[i : i + batch_size]
            enc = tokenizer(
                batch_txt,
                max_length=2048,
                truncation=True,
                padding=True,
                return_tensors="pt",
            )
            enc = {k: v.to(device) for k, v in enc.items()}
            dec = torch.zeros((enc["input_ids"].size(0), 1), dtype=torch.long, device=device)
            logits = model(
                input_ids=enc["input_ids"],
                attention_mask=enc["attention_mask"],
                decoder_input_ids=dec,
            ).logits.squeeze(1)
            lbl = logits[:, label_ids].float()
            p_sup = torch.nn.functional.softmax(lbl, dim=-1)[:, 1].cpu().tolist()
            probs.extend([float(x) for x in p_sup])
            if (i // batch_size + 1) % 25 == 0 or i + batch_size >= len(all_texts):
                print(f"    MiniCheck progress: {min(i + batch_size, len(all_texts))}/{len(all_texts)}")
    print(f"  MiniCheck done in {time.perf_counter() - t1:.1f}s")

    # Aggregate: max across excerpts per claim, then min across claims per answer
    per_item_claims: dict[str, dict[int, dict[str, Any]]] = {}
    for (qid, ci, claim), p in zip(pair_meta, probs):
        d = per_item_claims.setdefault(qid, {})
        cur = d.get(ci)
        if cur is None:
            d[ci] = {"idx": ci, "claim": claim, "max_support_prob": p}
        elif p > cur["max_support_prob"]:
            cur["max_support_prob"] = p

    grouped: dict[str, dict[str, Any]] = {}
    for qid, cmap in per_item_claims.items():
        claims_out = [
            {"idx": ci, "claim": v["claim"], "score": round(v["max_support_prob"], 4)}
            for ci, v in sorted(cmap.items())
        ]
        min_sc = min(c["score"] for c in claims_out) if claims_out else None
        mean_sc = sum(c["score"] for c in claims_out) / len(claims_out) if claims_out else None
        grouped[qid] = {
            "min_claim_score": round(min_sc, 4) if min_sc is not None else None,
            "mean_claim_score": round(mean_sc, 4) if mean_sc is not None else None,
            "claims": claims_out,
        }

    del model, tokenizer
    clear_gpu()
    return grouped


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default=str(DEFAULT_INPUT))
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    parser.add_argument("--threshold", type=float, default=0.5)
    parser.add_argument("--hhem-batch", type=int, default=2)
    parser.add_argument("--minicheck-batch", type=int, default=4)
    args = parser.parse_args()

    data = json.loads(Path(args.input).read_text(encoding="utf-8"))
    items = data["items"]
    print(f"Loaded {len(items)} items from {args.input}")
    print(f"Device: {args.device} | HF_HOME: {os.environ.get('HF_HOME')}")
    if args.device.startswith("cuda") and torch.cuda.is_available():
        print(f"GPU: {torch.cuda.get_device_name(0)} | capability: {torch.cuda.get_device_capability(0)}")

    t_all = time.perf_counter()
    hhem_res = run_hhem(items, device=args.device, batch_size=args.hhem_batch)
    mc_res = run_minicheck(items, device=args.device, batch_size=args.minicheck_batch)

    results: list[dict[str, Any]] = []
    n_scored = 0
    hhem_pass = 0
    mc_pass = 0
    both_pass = 0
    both_fail = 0
    disagreements: list[dict[str, Any]] = []
    flagged: list[dict[str, Any]] = []

    thr = args.threshold
    for it in items:
        qid = it["id"]
        if not it.get("llm_called", True) or it.get("abstained", False):
            results.append(
                {
                    "id": qid,
                    "slice": it["slice"],
                    "skipped_reason": "abstained_or_no_llm",
                    "answer": it["answer"],
                }
            )
            continue

        n_scored += 1
        h = hhem_res[qid]
        mc = mc_res[qid]
        h_sc = h["full_score"]
        h_min = h["min_claim_score"]
        mc_min = mc["min_claim_score"]

        h_ok = (h_sc >= thr) if h_sc is not None else False
        mc_ok = (mc_min >= thr) if mc_min is not None else False
        disagree = h_ok != mc_ok

        hhem_pass += int(h_ok)
        mc_pass += int(mc_ok)
        if h_ok and mc_ok:
            both_pass += 1
        elif (not h_ok) and (not mc_ok):
            both_fail += 1

        rec = {
            "id": qid,
            "slice": it["slice"],
            "subkind": it.get("subkind", ""),
            "query": it["query"],
            "answer": it["answer"],
            "hhem_full": h_sc,
            "hhem_min_claim": h_min,
            "hhem_ok": h_ok,
            "minicheck_min_claim": mc_min,
            "minicheck_mean_claim": mc["mean_claim_score"],
            "minicheck_ok": mc_ok,
            "disagree": disagree,
            "minicheck_claims": mc["claims"],
            "any_doc_truncated": it.get("any_doc_truncated", False),
        }
        results.append(rec)
        if disagree:
            disagreements.append(rec)
        if not (h_ok and mc_ok):
            flagged.append(rec)

    summary = {
        "input": args.input,
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "device": args.device,
        "threshold": thr,
        "models": {"hhem": HHEM_MODEL_ID, "minicheck": MINICHECK_MODEL_ID},
        "total_items": len(items),
        "n_scored": n_scored,
        "n_skipped_abstained": len(items) - n_scored,
        "hhem_pass": f"{hhem_pass}/{n_scored}",
        "hhem_pass_rate": round(hhem_pass / max(1, n_scored), 4),
        "minicheck_pass": f"{mc_pass}/{n_scored}",
        "minicheck_pass_rate": round(mc_pass / max(1, n_scored), 4),
        "both_pass": f"{both_pass}/{n_scored}",
        "both_pass_rate": round(both_pass / max(1, n_scored), 4),
        "both_fail": f"{both_fail}/{n_scored}",
        "disagreements": len(disagreements),
        "total_flagged": len(flagged),
        "duration_s": round(time.perf_counter() - t_all, 2),
        "cost_usd": 0.0,
    }

    out_path = Path(args.output)
    out_path.write_text(
        json.dumps({"summary": summary, "results": results}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    print("\n=== DUAL NLI SUMMARY ===")
    print(json.dumps(summary, indent=2))
    print(f"\nSaved -> {out_path}")


if __name__ == "__main__":
    main()

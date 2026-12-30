"""End-to-end grounded Kubernetes documentation QA pipeline.

Pipeline:
  route_query -> K8sRetriever (dbsf default) -> OpenAICompatClient
  -> JSON parse -> QuoteVerifier (raw_git_blob) -> optional 1x retry -> clean JSON output.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any

from src.llm import DEFAULT_BASE_URL, DEFAULT_MODEL, OpenAICompatClient
from src.retriever import K8sRetriever, RetrievedChunk
from src.verifier import QuoteVerification, QuoteVerifier

DEFAULT_FUSION = os.environ.get("FUSION_MODE", "dbsf")
ABSTAIN_MSG = (
    "I cannot answer this from the indexed Kubernetes documentation for the requested version(s)."
)

SYSTEM_PROMPT = """You are a strictly grounded Kubernetes documentation assistant.
Answer the user's question using ONLY the provided raw documentation excerpts.

STRICT RULES:
1. Return ONLY valid JSON matching this exact schema (no markdown fences, no extra keys):
   {"answer": "...", "quotes": [{"version": "v1.38", "file": "content/en/docs/...", "text": "..."}]}
2. Every quote's `text` MUST be an EXACT, unmodified substring copied verbatim from the excerpt's raw text.
   - Never paraphrase, never fix typos, never shorten with `...` or `[...]`.
   - For feature-gate lifecycle facts (stage, defaultValue, fromVersion, toVersion, removed), copy the exact YAML frontmatter lines (e.g. `stage: beta\\ndefaultValue: true\\nfromVersion: "1.37"`).
3. Copy `version` and `file` EXACTLY as shown in the excerpt header. Never mix facts across versions.
4. If the question asks about a feature/flag that is NOT in the provided excerpts for that version, say it is not documented in that version and return `"quotes": []`.
5. If the question contains a false premise (e.g. says a feature was removed when the excerpt shows `stage: stable`), correct it using the excerpt and cite the exact lines.
6. Keep `answer` concise, factual, and direct."""

FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)


@dataclass
class AssistantResult:
    query: str
    answer: str
    quotes: list[dict[str, str]]
    verifications: list[QuoteVerification] = field(default_factory=list)
    raw_quotes_before_filter: list[dict[str, str]] = field(default_factory=list)
    failed_quotes: list[dict[str, Any]] = field(default_factory=list)
    schema_valid: bool = True
    abstained: bool = False
    retried: bool = False
    weak_match: bool = False
    route_mode: str = ""
    target_versions: list[str] = field(default_factory=list)
    fusion: str = DEFAULT_FUSION
    model: str = ""
    retrieval_ms: float = 0.0
    llm_ms: float = 0.0
    total_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    raw_model_text: str = ""

    def to_brief_json(self) -> dict[str, Any]:
        return {
            "answer": self.answer,
            "quotes": self.quotes,
        }


def _format_context(chunks: list[RetrievedChunk], max_chars_per_chunk: int = 1600) -> str:
    parts: list[str] = []
    for idx, c in enumerate(chunks, start=1):
        txt = c.raw_text
        if len(txt) > max_chars_per_chunk:
            txt = txt[:max_chars_per_chunk]
        parts.append(
            f"[EXCERPT {idx}] version={c.version} file={c.file}\n"
            f"<<<RAW\n{txt}\nRAW>>>"
        )
    return "\n\n".join(parts)


def _extract_json_obj(text: str) -> tuple[dict[str, Any] | None, bool]:
    s = FENCE_RE.sub("", text.strip()).strip()
    if not s:
        return None, False
    try:
        obj = json.loads(s)
        if isinstance(obj, dict) and isinstance(obj.get("answer"), str) and isinstance(obj.get("quotes"), list):
            return obj, True
    except json.JSONDecodeError:
        pass
    # Fallback: extract first {...} block if model added brief text around JSON
    start = s.find("{")
    end = s.rfind("}")
    if 0 <= start < end:
        try:
            obj = json.loads(s[start : end + 1])
            if isinstance(obj, dict) and isinstance(obj.get("answer"), str) and isinstance(obj.get("quotes"), list):
                return obj, True
        except json.JSONDecodeError:
            pass
    return None, False


def _clean_quotes(raw_quotes: list[Any]) -> tuple[list[dict[str, str]], bool]:
    cleaned: list[dict[str, str]] = []
    valid = True
    for item in raw_quotes:
        if not isinstance(item, dict):
            valid = False
            continue
        ver = str(item.get("version") or "").strip()
        f = str(item.get("file") or "").strip()
        txt = str(item.get("text") or "")
        if not (ver and f and txt):
            valid = False
            continue
        cleaned.append({"version": ver, "file": f, "text": txt})
    return cleaned, valid


class K8sAssistant:
    def __init__(
        self,
        retriever: K8sRetriever | None = None,
        verifier: QuoteVerifier | None = None,
        llm: OpenAICompatClient | None = None,
        fusion: str = DEFAULT_FUSION,
        top_k: int = 6,
        per_branch_k: int = 2,
        max_ctx_chunks: int = 8,
        abstain_on_weak: bool = True,
        enable_retry: bool = True,
        embed_device: str | None = None,
    ) -> None:
        self.retriever = retriever or K8sRetriever(embed_device=embed_device or os.environ.get("EMBED_DEVICE", "cpu"))
        self.verifier = verifier or QuoteVerifier()
        self.llm = llm or OpenAICompatClient(base_url=DEFAULT_BASE_URL, model=DEFAULT_MODEL)
        self.fusion = fusion
        self.top_k = top_k
        self.per_branch_k = per_branch_k
        self.max_ctx_chunks = max_ctx_chunks
        self.abstain_on_weak = abstain_on_weak
        self.enable_retry = enable_retry

    def ask(self, question: str) -> AssistantResult:
        t_total = time.perf_counter()

        # 1) Retrieve
        t_ret = time.perf_counter()
        ret = self.retriever.search(
            question,
            top_k=self.top_k,
            per_branch_k=self.per_branch_k,
            fusion=self.fusion,
            fetch_linked_gates=True,
            enable_fallback=True,
        )
        ret_ms = (time.perf_counter() - t_ret) * 1000.0

        # 2) Clean abstention on weak match (saves LLM cost & prevents hallucination)
        if self.abstain_on_weak and ret.weak_match and not ret.fallback_used:
            total_ms = (time.perf_counter() - t_total) * 1000.0
            return AssistantResult(
                query=question,
                answer=ABSTAIN_MSG,
                quotes=[],
                schema_valid=True,
                abstained=True,
                weak_match=True,
                route_mode=ret.route.mode,
                target_versions=list(ret.route.versions),
                fusion=self.fusion,
                model=self.llm.model,
                retrieval_ms=round(ret_ms, 2),
                llm_ms=0.0,
                total_ms=round(total_ms, 2),
            )

        ctx_chunks = ret.chunks[: self.max_ctx_chunks]
        context_block = _format_context(ctx_chunks)
        user_msg = (
            f"Question: {question}\n"
            f"Target version(s): {', '.join(ret.route.versions)}\n\n"
            f"Documentation excerpts:\n{context_block}"
        )
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ]

        # 3) First LLM call
        llm_resp = self.llm.chat(messages, temperature=0.0, max_tokens=512, json_mode=True)
        total_llm_ms = llm_resp.latency_ms
        in_tok = llm_resp.input_tokens
        out_tok = llm_resp.output_tokens
        cost = llm_resp.cost_usd
        raw_text = llm_resp.text

        parsed, schema_ok = _extract_json_obj(raw_text)
        raw_quotes: list[dict[str, str]] = []
        verifications: list[QuoteVerification] = []
        failed_quotes: list[dict[str, Any]] = []
        retried = False

        if parsed is not None:
            raw_quotes, q_ok = _clean_quotes(parsed["quotes"])
            schema_ok = schema_ok and q_ok
            verifications = self.verifier.verify_all(raw_quotes)
            failed_quotes = [
                {
                    "quote": rq,
                    "failure_code": v.failure_code,
                    "leaked_from": v.leaked_from_version,
                }
                for rq, v in zip(raw_quotes, verifications)
                if not v.ok
            ]

        # 4) Optional single retry if JSON/schema failed OR any quote failed raw_git_blob check
        if self.enable_retry and (parsed is None or not schema_ok or failed_quotes):
            retried = True
            if parsed is None:
                feedback = (
                    "Your previous output was NOT valid JSON matching "
                    '{"answer": "...", "quotes": [{"version": "...", "file": "...", "text": "..."}]}. '
                    "Return ONLY valid JSON now."
                )
            else:
                reasons = "; ".join(
                    f"{fq['failure_code']} on ({fq['quote']['version']}, {fq['quote']['file']})"
                    for fq in failed_quotes
                )
                feedback = (
                    f"Quote verification failed: {reasons}. "
                    "Copy EVERY quote `text` character-for-character from inside <<<RAW ... RAW>>> "
                    "with the exact matching `version` and `file`. No paraphrasing, no `...`. Return ONLY valid JSON."
                )
            retry_msgs = messages + [
                {"role": "assistant", "content": raw_text},
                {"role": "user", "content": feedback},
            ]
            r2 = self.llm.chat(retry_msgs, temperature=0.0, max_tokens=512, json_mode=True)
            total_llm_ms += r2.latency_ms
            in_tok += r2.input_tokens
            out_tok += r2.output_tokens
            cost += r2.cost_usd
            p2, s2 = _extract_json_obj(r2.text)
            if p2 is not None:
                rq2, qok2 = _clean_quotes(p2["quotes"])
                v2 = self.verifier.verify_all(rq2)
                fq2 = [
                    {
                        "quote": rq,
                        "failure_code": v.failure_code,
                        "leaked_from": v.leaked_from_version,
                    }
                    for rq, v in zip(rq2, v2)
                    if not v.ok
                ]
                # Keep retry if it improved validity or parsed where first failed
                if parsed is None or len(fq2) <= len(failed_quotes):
                    parsed, schema_ok = p2, (s2 and qok2)
                    raw_quotes, verifications, failed_quotes = rq2, v2, fq2
                    raw_text = r2.text

        # 5) Keep only verified quotes in final output
        if parsed is None:
            answer = raw_text.strip() or ABSTAIN_MSG
            verified_quotes: list[dict[str, str]] = []
            schema_ok = False
        else:
            answer = parsed["answer"].strip()
            verified_quotes = [rq for rq, v in zip(raw_quotes, verifications) if v.ok]

        ans_low = answer.lower()
        abstained = (
            (not verified_quotes and not raw_quotes)
            or "cannot answer" in ans_low
            or "not documented in" in ans_low
            or "does not exist" in ans_low
            or "no documentation" in ans_low
        )

        total_ms = (time.perf_counter() - t_total) * 1000.0
        return AssistantResult(
            query=question,
            answer=answer,
            quotes=verified_quotes,
            verifications=verifications,
            raw_quotes_before_filter=raw_quotes,
            failed_quotes=failed_quotes,
            schema_valid=schema_ok,
            abstained=abstained,
            retried=retried,
            weak_match=ret.weak_match,
            route_mode=ret.route.mode,
            target_versions=list(ret.route.versions),
            fusion=self.fusion,
            model=llm_resp.model,
            retrieval_ms=round(ret_ms, 2),
            llm_ms=round(total_llm_ms, 2),
            total_ms=round(total_ms, 2),
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=round(cost, 8),
            raw_model_text=raw_text,
        )

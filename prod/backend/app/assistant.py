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
from typing import Any, Iterator

from app.llm import DEFAULT_BASE_URL, DEFAULT_MODEL, OpenAICompatClient
from app.retriever import K8sRetriever, RetrievedChunk
from app.verifier import QuoteVerification, QuoteVerifier

DEFAULT_FUSION = os.environ.get("FUSION_MODE", "dbsf")
DEFAULT_MODE = os.environ.get("ASSISTANT_MODE", "auto_json")  # auto_json | llm_json
DEFAULT_MAX_TOKENS = int(os.environ.get("LLM_MAX_TOKENS", "1024"))
ABSTAIN_MSG = (
    "I cannot answer this from the indexed Kubernetes documentation for the requested version(s)."
)

PLAIN_SYSTEM_PROMPT = """You are a strictly grounded Kubernetes documentation assistant.
Answer the user's question in 1-3 short, factual plain-text sentences using ONLY the provided documentation excerpts.

RULES:
- Do NOT output JSON, markdown code blocks, or file paths — just the plain answer.
- For feature gates, state the exact stage (alpha/beta/stable/deprecated/removed), defaultValue (true/false), and version from the excerpt's YAML frontmatter for each requested version.
- If a feature gate excerpt contains `removed: true`, its current status for that version is REMOVED — say clearly that it was removed and do NOT report older `alpha`/`beta`/`stable` entries as its current state.
- Never mix facts across Kubernetes versions.
- If the question asks about a feature/flag NOT present in the excerpts for that version, reply: "Not documented in the requested version(s)."
- If the question contains a false premise (e.g. asks "Why was X removed?" when X is `stable` and does NOT have `removed: true`, or calls a removed gate `alpha`), firmly say the premise is false and state the actual status from the excerpt."""

STOP_WORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "what", "when", "where", "which", "who", "how", "does", "did", "can", "not",
    "its", "has", "have", "had", "been", "being", "about", "into", "over", "under",
    "between", "across", "kubernetes", "feature", "gate", "version", "value",
    "default", "stage", "check", "state", "confirm", "describe", "explain", "tell",
    "you", "your", "our", "their", "they", "them", "will", "would", "should",
}
WORD_RE = re.compile(r"[a-zA-Z0-9_.:/-]{2,}")
FLAG_TOKEN_RE = re.compile(r"--[a-zA-Z0-9_-]+")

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


def _window_around_query(
    text: str,
    max_chars: int,
    query: str = "",
    identifiers: list[str] | None = None,
) -> str:
    """Slice `text` to `max_chars`, centering on the first matched identifier/flag when present.

    For CLI flags (whose description follows the flag name), keep ~25% context before the
    match and ~75% after it so the full definition stays intact with zero extra tokens.
    """
    if len(text) <= max_chars:
        return text
    txt_low = text.lower()
    targets: list[str] = []
    if identifiers:
        targets.extend(identifiers)
    if query:
        targets.extend(FLAG_TOKEN_RE.findall(query))
        for tok in sorted(_content_tokens(query), key=len, reverse=True):
            if len(tok) >= 5 and tok not in targets:
                targets.append(tok)

    # Prioritize exact flags/identifiers first, then longest content tokens
    match_pos = -1
    for t in targets:
        tl = t.lower()
        if not tl:
            continue
        pos = txt_low.find(tl)
        if pos >= 0:
            match_pos = pos
            break

    if match_pos < 0:
        return text[:max_chars]

    # Put ~25% before match and ~75% after so flag/field descriptions stay complete
    lead = max_chars // 4
    start = max(0, match_pos - lead)
    end = start + max_chars
    if end > len(text):
        end = len(text)
        start = max(0, end - max_chars)
    return text[start:end]


def _format_context(
    chunks: list[RetrievedChunk],
    max_chars_per_chunk: int = 1600,
    query: str = "",
    identifiers: list[str] | None = None,
) -> str:
    parts: list[str] = []
    for idx, c in enumerate(chunks, start=1):
        txt = _window_around_query(c.raw_text, max_chars_per_chunk, query=query, identifiers=identifiers)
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


ABSTENTION_PATTERNS = (
    "cannot answer",
    "not documented in",
    "does not document",
    "doesn't document",
    "isn't documented",
    "is not documented",
    "aren't documented",
    "are not documented",
    "does not exist",
    "no documentation",
    "not mentioned in",
)


def _is_abstention_text(answer: str) -> bool:
    low = answer.lower()
    return any(pat in low for pat in ABSTENTION_PATTERNS)


def _content_tokens(text: str) -> set[str]:
    return {
        t.lower().strip(".,:;()[]\"'`")
        for t in WORD_RE.findall(text)
        if t.lower().strip(".,:;()[]\"'`") not in STOP_WORDS and len(t) >= 2
    }


def _select_raw_snippet(raw_text: str, query: str, answer: str, doc_kind: str) -> str:
    """Deterministically slice the tightest exact verbatim line(s) from chunk.raw_text."""
    lines = raw_text.splitlines()
    if not lines:
        return ""

    # 1) Feature-gate YAML frontmatter: extract exact lifecycle stage/default/version/removed lines
    if doc_kind == "feature_gate" or ("stages:" in raw_text and "defaultValue:" in raw_text):
        key_idxs = [
            i for i, ln in enumerate(lines)
            if re.search(r"^\s*-?\s*(stage|defaultValue|fromVersion|toVersion|removed):", ln)
        ]
        if key_idxs:
            # Take the latest stage block (or removed: true) so it's tight and exact
            removed_idx = next((i for i, ln in enumerate(lines) if re.match(r"^\s*removed:\s*true\b", ln)), None)
            if removed_idx is not None:
                start = max(0, removed_idx)
                end = min(len(lines), removed_idx + 1)
                # Expand slightly if snippet is <12 non-ws chars
                if len(re.sub(r"\s+", "", "\n".join(lines[start:end]))) < 12 and start > 0:
                    start = max(0, start - 1)
                return "\n".join(lines[start:end])
            last_stage_idx = max(
                (i for i in key_idxs if "stage:" in lines[i]),
                default=key_idxs[0],
            )
            end = min(len(lines), last_stage_idx + 1)
            while end < len(lines) and re.match(r"^\s*(defaultValue|fromVersion|toVersion|lockToDefault):", lines[end]):
                end += 1
            snippet = "\n".join(lines[last_stage_idx:end]).strip("\n")
            if len(re.sub(r"\s+", "", snippet)) >= 12:
                return snippet

    # 2) General docs: pick best 1-3 contiguous raw lines matching answer + query tokens
    q_toks = _content_tokens(query)
    a_toks = _content_tokens(answer)
    flags = {f.lower() for f in FLAG_TOKEN_RE.findall(query + " " + answer)}
    best_score = -1.0
    best_span = (0, min(len(lines), 3))
    for i in range(len(lines)):
        for width in (1, 2, 3):
            j = i + width
            if j > len(lines):
                continue
            cand = "\n".join(lines[i:j]).strip("\n")
            non_ws = len(re.sub(r"\s+", "", cand))
            if non_ws < 12 or cand.strip() in ("---", "```"):
                continue
            if "..." in cand or "…" in cand:
                continue
            ctoks = _content_tokens(cand)
            c_low = cand.lower()
            score = (
                2.5 * len(ctoks & a_toks)
                + 1.5 * len(ctoks & q_toks)
                + 6.0 * sum(1 for fl in flags if fl in c_low)
                - 0.15 * width  # prefer tighter quotes on ties
            )
            if score > best_score:
                best_score = score
                best_span = (i, j)
    return "\n".join(lines[best_span[0] : best_span[1]]).strip("\n")


def _auto_select_quotes(
    chunks: list[RetrievedChunk],
    query: str,
    answer: str,
    target_versions: list[str],
    is_diff: bool,
) -> list[dict[str, str]]:
    """Deterministically pick grounded verbatim quotes from retrieved chunks."""
    if not chunks:
        return []
    q_toks = _content_tokens(query)
    a_toks = _content_tokens(answer)
    flags = {f.lower() for f in FLAG_TOKEN_RE.findall(query + " " + answer)}

    def chunk_score(rank: int, c: RetrievedChunk) -> float:
        ctoks = _content_tokens(c.raw_text)
        c_low = c.raw_text.lower()
        q_low = query.lower()
        lifecycle_q = any(
            kw in q_low
            for kw in ("feature gate", "stage", "default", "defaultvalue", "removed", "deprecated", "graduat", "alpha", "beta", "stable")
        )
        fg_boost = 15.0 if (lifecycle_q and c.doc_kind == "feature_gate") else 0.0
        # Penalize noisy giant HTML API tables on lifecycle questions
        api_penalty = -6.0 if (lifecycle_q and c.doc_kind == "api_ref" and "<td" in c_low) else 0.0
        return (
            2.0 * len(ctoks & a_toks)
            + 1.5 * len(ctoks & q_toks)
            + 8.0 * sum(1 for fl in flags if fl in c_low)
            + (2.5 if c.source in ("exact_ident", "cli_ref_boost", "linked_gate") else 0.0)
            + fg_boost
            + api_penalty
            + max(0.0, 1.5 - 0.15 * rank)
        )

    selected_chunks: list[RetrievedChunk] = []
    if is_diff and len(target_versions) >= 2:
        # Pick the 1 best chunk per target version so diffs cite every requested branch
        for ver in target_versions:
            cands = [(idx, c) for idx, c in enumerate(chunks) if c.version == ver]
            if cands:
                _, best_c = max(cands, key=lambda pair: chunk_score(pair[0], pair[1]))
                selected_chunks.append(best_c)
    else:
        ranked = sorted(enumerate(chunks), key=lambda pair: chunk_score(pair[0], pair[1]), reverse=True)
        seen_files: set[tuple[str, str]] = set()
        for _, c in ranked:
            key = (c.version, c.file)
            if key in seen_files:
                continue
            seen_files.add(key)
            selected_chunks.append(c)
            if len(selected_chunks) >= 2:
                break

    quotes: list[dict[str, str]] = []
    for c in selected_chunks:
        text = _select_raw_snippet(c.raw_text, query, answer, c.doc_kind)
        if text:
            quotes.append({"version": c.version, "file": c.file, "text": text})
    return quotes


class K8sAssistant:
    def __init__(
        self,
        retriever: K8sRetriever | None = None,
        verifier: QuoteVerifier | None = None,
        llm: OpenAICompatClient | None = None,
        fusion: str = DEFAULT_FUSION,
        mode: str = DEFAULT_MODE,
        top_k: int = 6,
        per_branch_k: int = 2,
        max_ctx_chunks: int = 8,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        abstain_on_weak: bool = True,
        enable_retry: bool = True,
        embed_device: str | None = None,
    ) -> None:
        self.retriever = retriever or K8sRetriever(embed_device=embed_device or os.environ.get("EMBED_DEVICE", "cpu"))
        self.verifier = verifier or QuoteVerifier()
        self.llm = llm or OpenAICompatClient(base_url=DEFAULT_BASE_URL, model=DEFAULT_MODEL)
        self.fusion = fusion
        self.mode = mode
        self.top_k = top_k
        self.per_branch_k = per_branch_k
        self.max_ctx_chunks = max_ctx_chunks
        self.max_tokens = max_tokens
        self.abstain_on_weak = abstain_on_weak
        self.enable_retry = enable_retry

    def ask_stream(self, question: str) -> Iterator[tuple[str, Any]]:
        """Stream answer tokens live, then yield final verified AssistantResult.

        Yields:
          ("token", str_delta)
          ("done", AssistantResult)
        """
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

        # 2) Clean abstention on weak match (0 LLM calls)
        if self.abstain_on_weak and ret.weak_match and not ret.fallback_used:
            total_ms = (time.perf_counter() - t_total) * 1000.0
            yield ("token", ABSTAIN_MSG)
            yield (
                "done",
                AssistantResult(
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
                ),
            )
            return

        # Put exact_ident/feature_gate chunks first on lifecycle queries
        q_low = question.lower()
        if any(kw in q_low for kw in ("feature gate", "stage", "default", "defaultvalue", "removed")):
            ordered_chunks = sorted(
                ret.chunks,
                key=lambda c: (
                    0 if c.doc_kind == "feature_gate" else 1,
                    0 if c.source in ("exact_ident", "linked_gate") else 1,
                ),
            )
            ctx_chunks = ordered_chunks[: self.max_ctx_chunks]
        else:
            ctx_chunks = ret.chunks[: self.max_ctx_chunks]

        context_block = _format_context(
            ctx_chunks,
            query=question,
            identifiers=ret.route.identifiers,
        )
        user_msg = (
            f"Question: {question}\n"
            f"Target version(s): {', '.join(ret.route.versions)}\n\n"
            f"Documentation excerpts:\n{context_block}"
        )
        messages = [
            {"role": "system", "content": PLAIN_SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ]

        t_llm = time.perf_counter()
        parts: list[str] = []
        used_model = self.llm.model
        for delta, active_model in self.llm.chat_stream(
            messages,
            temperature=0.0,
            max_tokens=self.max_tokens,
        ):
            used_model = active_model
            parts.append(delta)
            yield ("token", delta)
        llm_ms = (time.perf_counter() - t_llm) * 1000.0

        answer = "".join(parts).strip() or ABSTAIN_MSG
        if not parts:
            yield ("token", answer)

        is_abst = _is_abstention_text(answer)
        raw_quotes = (
            []
            if is_abst
            else _auto_select_quotes(
                ctx_chunks, question, answer, ret.route.versions, ret.route.is_diff
            )
        )
        fallback_texts: dict[tuple[str, str], list[str]] = {}
        for ch in ctx_chunks:
            fallback_texts.setdefault((ch.version, ch.file), []).append(ch.raw_text)
        verifications = self.verifier.verify_all(raw_quotes, fallback_texts=fallback_texts)
        failed_quotes = [
            {
                "quote": rq,
                "failure_code": v.failure_code,
                "leaked_from": v.leaked_from_version,
            }
            for rq, v in zip(raw_quotes, verifications)
            if not v.ok
        ]
        verified_quotes = [rq for rq, v in zip(raw_quotes, verifications) if v.ok]
        total_ms = (time.perf_counter() - t_total) * 1000.0
        yield (
            "done",
            AssistantResult(
                query=question,
                answer=answer,
                quotes=verified_quotes,
                verifications=verifications,
                raw_quotes_before_filter=raw_quotes,
                failed_quotes=failed_quotes,
                schema_valid=True,
                abstained=is_abst,
                retried=False,
                weak_match=ret.weak_match,
                route_mode=ret.route.mode,
                target_versions=list(ret.route.versions),
                fusion=self.fusion,
                model=used_model,
                retrieval_ms=round(ret_ms, 2),
                llm_ms=round(llm_ms, 2),
                total_ms=round(total_ms, 2),
                raw_model_text=answer,
            ),
        )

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

        # Put exact_ident/feature_gate chunks first on lifecycle queries so small models see YAML frontmatter first
        q_low = question.lower()
        if any(kw in q_low for kw in ("feature gate", "stage", "default", "defaultvalue", "removed")):
            ordered_chunks = sorted(
                ret.chunks,
                key=lambda c: (
                    0 if c.doc_kind == "feature_gate" else 1,
                    0 if c.source in ("exact_ident", "linked_gate") else 1,
                ),
            )
            ctx_chunks = ordered_chunks[: self.max_ctx_chunks]
        else:
            ctx_chunks = ret.chunks[: self.max_ctx_chunks]
        context_block = _format_context(
            ctx_chunks,
            query=question,
            identifiers=ret.route.identifiers,
        )
        user_msg = (
            f"Question: {question}\n"
            f"Target version(s): {', '.join(ret.route.versions)}\n\n"
            f"Documentation excerpts:\n{context_block}"
        )

        # ---- MODE: auto_json (LLM writes plain text ONLY; Python builds JSON + exact quotes) ----
        if self.mode == "auto_json":
            messages = [
                {"role": "system", "content": PLAIN_SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ]
            llm_resp = self.llm.chat(messages, temperature=0.0, max_tokens=self.max_tokens, json_mode=False)
            answer = llm_resp.text.strip() or ABSTAIN_MSG
            is_abst = _is_abstention_text(answer)
            raw_quotes = (
                []
                if is_abst
                else _auto_select_quotes(
                    ctx_chunks, question, answer, ret.route.versions, ret.route.is_diff
                )
            )
            fallback_texts: dict[tuple[str, str], list[str]] = {}
            for ch in ctx_chunks:
                fallback_texts.setdefault((ch.version, ch.file), []).append(ch.raw_text)
            verifications = self.verifier.verify_all(raw_quotes, fallback_texts=fallback_texts)
            failed_quotes = [
                {
                    "quote": rq,
                    "failure_code": v.failure_code,
                    "leaked_from": v.leaked_from_version,
                }
                for rq, v in zip(raw_quotes, verifications)
                if not v.ok
            ]
            verified_quotes = [rq for rq, v in zip(raw_quotes, verifications) if v.ok]
            total_ms = (time.perf_counter() - t_total) * 1000.0
            return AssistantResult(
                query=question,
                answer=answer,
                quotes=verified_quotes,
                verifications=verifications,
                raw_quotes_before_filter=raw_quotes,
                failed_quotes=failed_quotes,
                schema_valid=True,
                abstained=is_abst,
                retried=False,
                weak_match=ret.weak_match,
                route_mode=ret.route.mode,
                target_versions=list(ret.route.versions),
                fusion=self.fusion,
                model=llm_resp.model,
                retrieval_ms=round(ret_ms, 2),
                llm_ms=round(llm_resp.latency_ms, 2),
                total_ms=round(total_ms, 2),
                input_tokens=llm_resp.input_tokens,
                output_tokens=llm_resp.output_tokens,
                cost_usd=round(llm_resp.cost_usd, 8),
                raw_model_text=llm_resp.text,
            )

        # ---- MODE: llm_json (LLM writes full JSON + quotes, verified + 1x retry) ----
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ]

        # 3) First LLM call
        llm_resp = self.llm.chat(messages, temperature=0.0, max_tokens=self.max_tokens, json_mode=True)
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
            fallback_texts: dict[tuple[str, str], list[str]] = {}
            for ch in ctx_chunks:
                fallback_texts.setdefault((ch.version, ch.file), []).append(ch.raw_text)
            verifications = self.verifier.verify_all(raw_quotes, fallback_texts=fallback_texts)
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
            r2 = self.llm.chat(retry_msgs, temperature=0.0, max_tokens=self.max_tokens, json_mode=True)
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

        abstained = (not verified_quotes and not raw_quotes) or _is_abstention_text(answer)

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

"""Deterministic raw_git_blob quote verifier for Kubernetes documentation answers.

Strict contract:
- Checks every emitted quote against the ACTUAL raw file on disk (`data/raw/k8s-website/<branch>/<file>`),
  never against `indexed_text` or LLM memory.
- NO fuzzy pass! Only exact raw match or lossless whitespace/Unicode normalization.
- Diagnoses failures with exact waterfall codes + semantic-invariant flip reporting.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from app.router import BranchInfo, load_branches, normalize_version

ROOT = Path(__file__).resolve().parent.parent
RAW_BASE = ROOT / "data" / "raw" / "k8s-website"

ELLIPSIS_RE = re.compile(r"(?:\[\s*\.\.\.\s*\]|\.{3}|…)")
WS_RE = re.compile(r"\s+")
TOKEN_RE = re.compile(r"[A-Za-z0-9_./:-]+")

# Hard semantic-invariant token patterns (must never change silently!)
INVARIANT_NUM_RE = re.compile(r"\b\d+(?:\.\d+)*\b")
INVARIANT_VER_RE = re.compile(r"\bv?1\.\d+(?:\.\d+)?\b", re.I)
INVARIANT_BOOL_RE = re.compile(r"\b(?:true|false)\b", re.I)
INVARIANT_NEG_RE = re.compile(r"\b(?:not|never|no|none|cannot|can't|won't|don't|disabled)\b", re.I)
INVARIANT_MODAL_RE = re.compile(r"\b(?:must|should|may|might|required|optional|beta|alpha|stable|deprecated|removed)\b", re.I)
INVARIANT_FLAG_RE = re.compile(r"(?<![\w-])--[a-zA-Z][a-zA-Z0-9_-]*")


@dataclass
class QuoteVerification:
    ok: bool
    match_tier: str  # EXACT_RAW | EXACT_NORM | FAIL
    failure_code: str  # NONE | TOO_SHORT | ELLIPSIS_SPLICE | FILE_NOT_FOUND | CROSS_BRANCH_LEAK | PARAPHRASED_DRIFT | FABRICATED
    version: str
    file: str
    line_start: int | None = None
    line_end: int | None = None
    leaked_from_version: str | None = None
    similarity: float | None = None
    semantic_flips: list[str] = field(default_factory=list)


def _normalize_lossless(text: str) -> str:
    """Lossless-only normalization: NFC + CRLF->LF + collapse whitespace runs.

    Strictly preserves case, punctuation, `--` double hyphens, backticks, numbers,
    versions, booleans, and negations.
    """
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    return WS_RE.sub(" ", text).strip()


def _is_flag_or_kv(text: str) -> bool:
    t = text.strip()
    return bool(INVARIANT_FLAG_RE.search(t)) or (":" in t and len(t) >= 6)


def _find_line_span(haystack: str, needle: str) -> tuple[int, int] | None:
    idx = haystack.find(needle)
    if idx < 0:
        return None
    start_line = haystack[:idx].count("\n") + 1
    end_line = start_line + needle.count("\n")
    return start_line, end_line


def _find_norm_match_span(raw_text: str, norm_needle: str) -> tuple[int, int] | None:
    """Locate approximate 1-indexed line span of a lossless-normalized match inside raw_text."""
    norm_raw = _normalize_lossless(raw_text)
    if norm_needle not in norm_raw:
        return None
    # Map normalized match back to line numbers by scanning sliding line windows
    lines = raw_text.splitlines()
    target_len = len(norm_needle)
    for i in range(len(lines)):
        acc = ""
        for j in range(i, min(len(lines), i + 80)):
            acc = _normalize_lossless(acc + " " + lines[j]) if acc else _normalize_lossless(lines[j])
            if norm_needle in acc:
                return i + 1, j + 1
            if len(acc) > target_len + 400:
                break
    return 1, len(lines)


def _extract_invariants(text: str) -> dict[str, set[str]]:
    return {
        "versions": {m.lower() for m in INVARIANT_VER_RE.findall(text)},
        "numbers": set(INVARIANT_NUM_RE.findall(text)),
        "booleans": {m.lower() for m in INVARIANT_BOOL_RE.findall(text)},
        "negations": {m.lower() for m in INVARIANT_NEG_RE.findall(text)},
        "modals": {m.lower() for m in INVARIANT_MODAL_RE.findall(text)},
        "flags": set(INVARIANT_FLAG_RE.findall(text)),
    }


def _detect_semantic_flips(quote_text: str, window_text: str) -> list[str]:
    q_inv = _extract_invariants(quote_text)
    w_inv = _extract_invariants(window_text)
    flips: list[str] = []
    for k in ("versions", "booleans", "negations", "modals", "flags", "numbers"):
        added = sorted(q_inv[k] - w_inv[k])
        dropped = sorted(w_inv[k] - q_inv[k])
        if added or dropped:
            flips.append(f"{k}: quote_only={added} source_only={dropped}")
    return flips


def _best_window_similarity(raw_text: str, quote_text: str) -> tuple[float, str]:
    """Strictly diagnostic (NEVER used to pass a quote!): find closest line window in raw_text."""
    norm_q = _normalize_lossless(quote_text)
    q_tokens = set(t.lower() for t in TOKEN_RE.findall(norm_q))
    if not q_tokens:
        return 0.0, ""
    lines = raw_text.splitlines()
    q_lines = max(1, len(quote_text.splitlines()))
    win_size = min(len(lines), max(3, q_lines + 2))
    best_sim = 0.0
    best_win = ""
    step = 1 if len(lines) <= 400 else 2
    for i in range(0, max(1, len(lines) - win_size + 1), step):
        win = "\n".join(lines[i : i + win_size])
        norm_w = _normalize_lossless(win)
        w_tokens = set(t.lower() for t in TOKEN_RE.findall(norm_w))
        if not w_tokens:
            continue
        jacc = len(q_tokens & w_tokens) / len(q_tokens | w_tokens)
        if jacc > best_sim:
            best_sim = jacc
            best_win = win
    if best_win:
        seq = difflib.SequenceMatcher(None, norm_q.lower(), _normalize_lossless(best_win).lower()).ratio()
        return max(best_sim, seq), best_win
    return best_sim, best_win


class QuoteVerifier:
    def __init__(self, raw_base: Path = RAW_BASE, min_non_ws_chars: int = 12) -> None:
        self.raw_base = raw_base
        self.min_non_ws_chars = min_non_ws_chars
        self.branches: dict[str, BranchInfo] = load_branches()
        self._file_cache: dict[tuple[str, str], str | None] = {}

    def _read_raw_file(self, version: str, rel_file: str) -> str | None:
        key = (version, rel_file)
        if key in self._file_cache:
            return self._file_cache[key]

        bi = self.branches.get(version)
        if bi is None:
            self._file_cache[key] = None
            return None

        clean_rel = rel_file.lstrip("/")
        if not (clean_rel.startswith("content/en/docs/") or clean_rel.startswith("content/en/examples/")):
            self._file_cache[key] = None
            return None

        branch_root = (self.raw_base / bi.branch).resolve()
        candidate = (branch_root / clean_rel).resolve()
        try:
            candidate.relative_to(branch_root)
        except ValueError:
            self._file_cache[key] = None
            return None

        if not candidate.is_file():
            self._file_cache[key] = None
            return None

        text = candidate.read_text(encoding="utf-8", errors="replace")
        self._file_cache[key] = text
        return text

    def _match_in_text(self, raw_file: str, quote_text: str) -> tuple[str, tuple[int, int] | None]:
        # 1) Exact raw UTF-8 substring match
        span = _find_line_span(raw_file, quote_text)
        if span is not None:
            return "EXACT_RAW", span
        # 2) Lossless whitespace + NFC + CRLF normalization (outside semantic changes)
        # Skip collapsing if quote contains multi-line YAML indentation markers to be extra strict
        norm_q = _normalize_lossless(quote_text)
        if norm_q and "\n" not in quote_text:
            span = _find_norm_match_span(raw_file, norm_q)
            if span is not None:
                return "EXACT_NORM", span
        # Allow prose-wrap collapse only if both source and quote preserve exact invariant tokens
        if norm_q and ":" not in quote_text[:40]:
            span = _find_norm_match_span(raw_file, norm_q)
            if span is not None:
                lines = raw_file.splitlines()
                win = "\n".join(lines[span[0] - 1 : span[1]])
                if not _detect_semantic_flips(quote_text, win):
                    return "EXACT_NORM", span
        return "FAIL", None

    def verify_quote(self, version: str, file: str, text: str) -> QuoteVerification:
        ver = normalize_version(version)
        clean_file = file.strip().lstrip("/")
        qtext = text

        non_ws = len(WS_RE.sub("", qtext))
        if non_ws == 0 or (non_ws < self.min_non_ws_chars and not _is_flag_or_kv(qtext)):
            return QuoteVerification(
                ok=False,
                match_tier="FAIL",
                failure_code="TOO_SHORT",
                version=ver,
                file=clean_file,
            )

        if ELLIPSIS_RE.search(qtext):
            return QuoteVerification(
                ok=False,
                match_tier="FAIL",
                failure_code="ELLIPSIS_SPLICE",
                version=ver,
                file=clean_file,
            )

        raw_file = self._read_raw_file(ver, clean_file)
        if raw_file is None:
            return QuoteVerification(
                ok=False,
                match_tier="FAIL",
                failure_code="FILE_NOT_FOUND",
                version=ver,
                file=clean_file,
            )

        tier, span = self._match_in_text(raw_file, qtext)
        if tier in ("EXACT_RAW", "EXACT_NORM") and span is not None:
            return QuoteVerification(
                ok=True,
                match_tier=tier,
                failure_code="NONE",
                version=ver,
                file=clean_file,
                line_start=span[0],
                line_end=span[1],
            )

        # Check cross-branch leak across peer branches
        for other_ver in self.branches:
            if other_ver == ver:
                continue
            other_raw = self._read_raw_file(other_ver, clean_file)
            if other_raw is None:
                continue
            o_tier, o_span = self._match_in_text(other_raw, qtext)
            if o_tier in ("EXACT_RAW", "EXACT_NORM") and o_span is not None:
                return QuoteVerification(
                    ok=False,
                    match_tier="FAIL",
                    failure_code="CROSS_BRANCH_LEAK",
                    version=ver,
                    file=clean_file,
                    leaked_from_version=other_ver,
                    line_start=o_span[0],
                    line_end=o_span[1],
                )

        # Diagnostic similarity + semantic-invariant flips (NEVER passes!)
        sim, best_win = _best_window_similarity(raw_file, qtext)
        flips = _detect_semantic_flips(qtext, best_win) if best_win else []
        if sim >= 0.45:
            return QuoteVerification(
                ok=False,
                match_tier="FAIL",
                failure_code="PARAPHRASED_DRIFT",
                version=ver,
                file=clean_file,
                similarity=round(sim, 3),
                semantic_flips=flips,
            )

        return QuoteVerification(
            ok=False,
            match_tier="FAIL",
            failure_code="FABRICATED",
            version=ver,
            file=clean_file,
            similarity=round(sim, 3),
            semantic_flips=flips,
        )

    def verify_all(
        self,
        quotes: list[dict[str, str]],
        fallback_texts: dict[tuple[str, str], list[str]] | None = None,
    ) -> list[QuoteVerification]:
        """Verify quotes against raw git blobs when present, or untouched Qdrant payload raw_text.

        On Railway (no 106 MB git clone inside the container), `fallback_texts` maps
        `(version, file) -> [chunk.raw_text, ...]` so exact substring verification still runs.
        """
        results: list[QuoteVerification] = []
        for q in quotes:
            ver_s = str(q.get("version", ""))
            file_s = str(q.get("file", ""))
            txt_s = str(q.get("text", ""))
            v = self.verify_quote(version=ver_s, file=file_s, text=txt_s)
            if not v.ok and v.failure_code == "FILE_NOT_FOUND" and fallback_texts:
                key = (normalize_version(ver_s), file_s.strip().lstrip("/"))
                for raw_chunk in fallback_texts.get(key, []):
                    tier, span = self._match_in_text(raw_chunk, txt_s)
                    if tier in ("EXACT_RAW", "EXACT_NORM") and span is not None:
                        v = QuoteVerification(
                            ok=True,
                            match_tier=tier,
                            failure_code="NONE",
                            version=key[0],
                            file=key[1],
                            line_start=span[0],
                            line_end=span[1],
                        )
                        break
            results.append(v)
        return results

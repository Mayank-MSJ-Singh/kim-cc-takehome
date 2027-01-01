"""Deterministic pre-generative version router for multi-version Kubernetes docs.

Never relies on the LLM to pick Kubernetes versions:
- 1 explicit version  -> hard-route to that collection only (zero cross-branch leakage)
- 2+ explicit versions -> multi-branch diff route with per-branch quota
- History/diff cue     -> all 4 supported versions with per-branch quota
- Unversioned          -> default to latest (v1.38) with fallback list for weak matches
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "data" / "manifest.json"

VERSION_RE = re.compile(r"(?<![.\d])v?(1\.3[5-8])(?![\d]|\.\d)", re.I)
RELEASE_BRANCH_RE = re.compile(r"\brelease-(1\.3[5-8])\b", re.I)

DIFF_CUES_RE = re.compile(
    r"\b("
    r"vs\.?|versus|compare[sd]?|comparison|diff(?:erence[s]?)?|"
    r"chang(?:e[sd]?|ing)|between|across\s+versions?|"
    r"which\s+versions?|what\s+version|when\s+(?:was|did)|"
    r"since\s+(?:kubernetes\s+)?v?1\.3\d|"
    r"introduc(?:e[sd]?|tion)|graduat(?:e[sd]?|ion)|"
    r"deprecat(?:e[sd]?|ion)|remov(?:e[sd]?|al)|"
    r"flip(?:ped)?|default\s+change[sd]?|rename[sd]?"
    r")\b",
    re.I,
)

FLAG_RE = re.compile(r"(?<![\w-])--[a-zA-Z][a-zA-Z0-9_-]*")
API_GV_RE = re.compile(r"\b[a-z0-9.-]+\.k8s\.io/v[0-9]+(?:alpha[0-9]+|beta[0-9]+)?\b")
API_VER_RE = re.compile(r"\bv[0-9]+(?:alpha[0-9]+|beta[0-9]+)\b")
# Match PascalCase AND acronym-prefixed K8s names (e.g. NFTablesProxyMode, DRAConsumableCapacity, HPAScaleToZero)
CAMEL_IDENT_RE = re.compile(r"\b(?:[A-Z]{2,}[a-z0-9]+|[A-Z][a-z0-9]+)(?:[A-Z]+[a-z0-9]*|[A-Z][a-z0-9]+)+\b")

# Always keep real K8s API/gate CamelCase names; only exclude generic non-identifier words if ever matched.
STOP_CAMEL = {"DoesNot", "HowTo", "WhatIs", "InKubernetes", "ForKubernetes"}


@dataclass(frozen=True)
class BranchInfo:
    branch: str
    version: str  # e.g. "v1.38"
    collection: str  # e.g. "k8s_v1_38"
    commit_sha: str


@dataclass(frozen=True)
class RouteDecision:
    query: str
    mode: str  # explicit_single | explicit_multi | diff_all | default_latest
    versions: list[str]  # ordered target versions, e.g. ["v1.36"] or ["v1.38", "v1.37", ...]
    is_diff: bool
    identifiers: list[str]  # extracted --flags, *.k8s.io/v*, v1beta1, CamelCase
    fallback_versions: list[str] = field(default_factory=list)
    reason: str = ""


def load_branches(manifest_path: Path = MANIFEST_PATH) -> dict[str, BranchInfo]:
    """Return mapping of normalized version ('v1.38') -> BranchInfo, newest first."""
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    items: list[BranchInfo] = []
    for branch, meta in raw["branches"].items():
        items.append(
            BranchInfo(
                branch=branch,
                version=meta["version"],
                collection=meta["collection"],
                commit_sha=meta.get("commit_sha", ""),
            )
        )
    items.sort(key=lambda b: tuple(int(x) for x in b.version.lstrip("v").split(".")), reverse=True)
    return {b.version: b for b in items}


def normalize_version(v: str) -> str:
    v = v.strip().lower()
    if v.startswith("release-"):
        v = v[len("release-") :]
    if not v.startswith("v"):
        v = "v" + v
    return v


def extract_query_identifiers(query: str) -> list[str]:
    """Extract exact Kubernetes technical tokens from a user query."""
    found: list[str] = []
    seen: set[str] = set()
    for pat in (FLAG_RE, API_GV_RE, API_VER_RE, CAMEL_IDENT_RE):
        for m in pat.findall(query):
            if m in STOP_CAMEL or len(m) < 2:
                continue
            if m not in seen:
                seen.add(m)
                found.append(m)
    return found


def route_query(query: str, branches: dict[str, BranchInfo] | None = None) -> RouteDecision:
    """Deterministically route a query to target Kubernetes version collection(s)."""
    if branches is None:
        branches = load_branches()

    all_versions = list(branches.keys())  # newest -> oldest: [v1.38, v1.37, v1.36, v1.35]
    latest = all_versions[0]

    mentioned_set: set[str] = set()
    for m in RELEASE_BRANCH_RE.findall(query):
        mentioned_set.add(normalize_version(m))
    for m in VERSION_RE.findall(query):
        mentioned_set.add(normalize_version(m))

    mentioned = [v for v in all_versions if v in mentioned_set]
    has_diff_cue = bool(DIFF_CUES_RE.search(query))
    identifiers = extract_query_identifiers(query)

    if len(mentioned) >= 2:
        return RouteDecision(
            query=query,
            mode="explicit_multi",
            versions=mentioned,
            is_diff=True,
            identifiers=identifiers,
            reason=f"Explicit multi-version query targeting {', '.join(mentioned)}",
        )

    if len(mentioned) == 1:
        v = mentioned[0]
        # Handle "what changed since Kubernetes 1.35?" or "when did X change in 1.36?"
        if re.search(r"\b(since|after|before|between|from)\s+(?:kubernetes\s+|k8s\s+)?v?1\.3[5-8](?![\d]|\.\d)", query, re.I):
            idx = all_versions.index(v)
            if re.search(r"\b(since|after|from)\s+(?:kubernetes\s+|k8s\s+)?v?1\.3[5-8](?![\d]|\.\d)", query, re.I):
                targets = all_versions[: idx + 1]
            else:
                targets = all_versions[idx:]
            if len(targets) >= 2:
                return RouteDecision(
                    query=query,
                    mode="explicit_multi",
                    versions=targets,
                    is_diff=True,
                    identifiers=identifiers,
                    reason=f"Range/lifecycle cue anchored at {v} -> {', '.join(targets)}",
                )
        return RouteDecision(
            query=query,
            mode="explicit_single",
            versions=[v],
            is_diff=False,
            identifiers=identifiers,
            reason=f"Explicit single-version hard route to {v}",
        )

    if has_diff_cue:
        return RouteDecision(
            query=query,
            mode="diff_all",
            versions=all_versions,
            is_diff=True,
            identifiers=identifiers,
            reason="Unversioned lifecycle/diff cue -> per-branch quota across all 4 versions",
        )

    return RouteDecision(
        query=query,
        mode="default_latest",
        versions=[latest],
        is_diff=False,
        identifiers=identifiers,
        fallback_versions=all_versions[1:],
        reason=f"Unversioned query -> default to {latest} (fallback enabled on weak match)",
    )

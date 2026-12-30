"""Repeatable smoke tests for router, live Qdrant retriever (incl. linked_gates), and raw_git_blob verifier.

Run:
    .venv/bin/python tests/smoke_test.py
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.retriever import K8sRetriever
from src.router import extract_query_identifiers, load_branches, route_query
from src.verifier import QuoteVerifier

RAW_BASE = ROOT / "data" / "raw" / "k8s-website"


def test_router() -> None:
    branches = load_branches()
    assert list(branches.keys()) == ["v1.38", "v1.37", "v1.36", "v1.35"], f"Unexpected branches: {branches.keys()}"

    cases = [
        ("In Kubernetes v1.36, what is the PodCertificateRequest stage?", "explicit_single", ["v1.36"], False),
        ("Compare PodCertificateRequest between v1.36 and v1.38", "explicit_multi", ["v1.38", "v1.36"], True),
        ("What changed since Kubernetes 1.35 for cgroup v1?", "explicit_multi", ["v1.38", "v1.37", "v1.36", "v1.35"], True),
        ("When was ContainerStopSignals promoted to beta?", "diff_all", ["v1.38", "v1.37", "v1.36", "v1.35"], True),
        ("What does --enable-admission-plugins do on kube-apiserver?", "default_latest", ["v1.38"], False),
        ("Check release-1.37 status for ImageVolume", "explicit_single", ["v1.37"], False),
        ("Compare the NFTablesProxyMode feature gate between v1.35 and v1.38.", "explicit_multi", ["v1.38", "v1.35"], True),
    ]
    for q, exp_mode, exp_vers, exp_diff in cases:
        d = route_query(q, branches)
        assert d.mode == exp_mode, f"Router mode mismatch for {q!r}: got {d.mode}, expected {exp_mode}"
        assert d.versions == exp_vers, f"Router versions mismatch for {q!r}: got {d.versions}, expected {exp_vers}"
        assert d.is_diff == exp_diff, f"Router is_diff mismatch for {q!r}: got {d.is_diff}, expected {exp_diff}"

    idents = extract_query_identifiers("Use --feature-gates=ContainerStopSignals=true with certificates.k8s.io/v1beta1 and NFTablesProxyMode and DRAConsumableCapacity")
    for expected in ("--feature-gates", "ContainerStopSignals", "certificates.k8s.io/v1beta1", "v1beta1", "NFTablesProxyMode", "DRAConsumableCapacity"):
        assert expected in idents, f"Missing identifier {expected!r} in {idents}"
    print("[PASS] router: 7 route modes + identifier extraction (incl. trailing punct & acronym CamelCase)")


def test_verifier() -> None:
    v = QuoteVerifier(raw_base=RAW_BASE)
    fg_rel = "content/en/docs/reference/command-line-tools-reference/feature-gates/PodCertificateRequest.md"
    raw_38 = (RAW_BASE / "main" / fg_rel).read_text(encoding="utf-8")
    raw_36 = (RAW_BASE / "release-1.36" / fg_rel).read_text(encoding="utf-8")

    # Pick exact lines that exist in raw blobs
    exact_38_line = next(line for line in raw_38.splitlines() if "fromVersion:" in line)
    exact_38_unique = next(line for line in raw_38.splitlines() if line.strip() and line not in raw_36)
    exact_36_line = next(line for line in raw_36.splitlines() if "defaultValue:" in line)

    # Multi-line prose line for whitespace norm test (collapse two spaces or add trailing space)
    prose_38 = next(line for line in raw_38.splitlines() if len(line.strip()) > 30 and ":" not in line[:40])
    norm_variant = prose_38.replace(" ", "  ", 1)

    # Semantic flip test: flip defaultValue inside the full stable stage block (multi-line so it cannot match beta)
    lines_38 = raw_38.splitlines()
    stable_idx = next(i for i, l in enumerate(lines_38) if "stage: stable" in l)
    stable_block = "\n".join(lines_38[stable_idx : stable_idx + 3])
    flipped_block = stable_block.replace("defaultValue: true", "defaultValue: false")
    assert flipped_block != stable_block and flipped_block not in raw_38
    # Also test a prose paraphrase flip so it lands in PARAPHRASED_DRIFT
    drift_quote = prose_38.replace("the", "a", 1)
    if "not" not in prose_38.lower():
        drift_quote = prose_38 + " not enabled"

    cases = [
        ("EXACT_RAW", "v1.38", fg_rel, exact_38_line, True, "EXACT_RAW", "NONE"),
        ("EXACT_NORM", "v1.38", fg_rel, norm_variant, True, "EXACT_NORM", "NONE"),
        ("CROSS_BRANCH_LEAK", "v1.36", fg_rel, exact_38_unique, False, "FAIL", "CROSS_BRANCH_LEAK"),
        ("PARAPHRASED_DRIFT", "v1.38", fg_rel, drift_quote, False, "FAIL", "PARAPHRASED_DRIFT"),
        ("BOOL_FLIP_REJECTED", "v1.38", fg_rel, flipped_block, False, "FAIL", None),
        ("ELLIPSIS_SPLICE", "v1.38", fg_rel, "Enables ... PodCertificateRequest API", False, "FAIL", "ELLIPSIS_SPLICE"),
        ("FILE_NOT_FOUND", "v1.38", "content/en/docs/does-not-exist-xyz.md", "Some long fake documentation text", False, "FAIL", "FILE_NOT_FOUND"),
        ("TOO_SHORT", "v1.38", fg_rel, "beta", False, "FAIL", "TOO_SHORT"),
        ("FABRICATED", "v1.38", fg_rel, "Completely unrelated quantum flux capacitor documentation string", False, "FAIL", "FABRICATED"),
    ]
    for name, ver, rel, txt, exp_ok, exp_tier, exp_code in cases:
        res = v.verify_quote(ver, rel, txt)
        assert res.ok == exp_ok, f"{name}: ok={res.ok}, expected={exp_ok} ({res})"
        assert res.match_tier == exp_tier, f"{name}: tier={res.match_tier}, expected={exp_tier} ({res})"
        if exp_code is not None:
            assert res.failure_code == exp_code, f"{name}: code={res.failure_code}, expected={exp_code} ({res})"
        if name == "CROSS_BRANCH_LEAK":
            assert res.leaked_from_version == "v1.38", f"{name}: leaked_from={res.leaked_from_version}"
        if name == "EXACT_RAW":
            assert res.line_start is not None and res.line_end is not None

    # Confirm exact_36_line passes in v1.36
    ok36 = v.verify_quote("v1.36", fg_rel, exact_36_line)
    assert ok36.ok, f"v1.36 line should pass: {ok36}"
    print(f"[PASS] verifier: {len(cases) + 1} raw_git_blob cases (exact, norm, cross-branch, flips, splice, missing, short, fabricated)")


def test_retriever() -> None:
    os.environ.setdefault("EMBED_DEVICE", "cpu")
    r = K8sRetriever(embed_device=os.environ.get("EMBED_DEVICE", "cpu"))

    # 1) Exact version isolation + latency check
    t0 = time.perf_counter()
    res_36 = r.search("In Kubernetes v1.36, what stage is PodCertificateRequest?", top_k=6, fusion="rrf_k61")
    dt_36 = (time.perf_counter() - t0) * 1000
    assert res_36.chunks, "Expected chunks for PodCertificateRequest v1.36"
    assert all(c.version == "v1.36" for c in res_36.chunks), "Cross-branch leak in explicit_single v1.36!"
    assert any("PodCertificateRequest.md" in c.file for c in res_36.chunks), "Missing PodCertificateRequest.md in v1.36"

    # 2) Multi-version diff check
    t0 = time.perf_counter()
    res_diff = r.search("Compare PodCertificateRequest between v1.36 and v1.38", per_branch_k=4, fusion="dbsf")
    dt_diff = (time.perf_counter() - t0) * 1000
    versions_seen = {c.version for c in res_diff.chunks}
    assert versions_seen == {"v1.36", "v1.38"}, f"Expected both v1.36 and v1.38, got {versions_seen}"

    # 3) Weak match on non-existent gate
    res_fake = r.search("What is the default value of FakeNonExistentGate999?", top_k=5, fusion="rrf_k61", enable_fallback=False)
    assert res_fake.weak_match, f"Expected weak_match=True for FakeNonExistentGate999, got {res_fake.weak_match}"

    # 4) Live linked_gates auto-fetch assertion (prose page referencing {{< feature-state feature_gate_name="..." >}})
    # Query the coordinated leader election concept doc which contains feature_gate_name="CoordinatedLeaderElection"
    res_lg = r.search(
        "How does coordinated leader election work in Kubernetes v1.38?",
        top_k=8,
        fusion="rrf_k61",
        fetch_linked_gates=True,
    )
    prose_with_links = [c for c in res_lg.chunks if c.linked_gates]
    assert prose_with_links, "Expected at least one prose chunk with linked_gates populated"
    linked_chunks = [c for c in res_lg.chunks if c.source == "linked_gate"]
    assert linked_chunks or any(
        any(f"feature-gates/{g}.md" in c.file for c in res_lg.chunks)
        for p in prose_with_links
        for g in p.linked_gates
    ), f"Expected linked gate auto-fetch or gate doc present; linked_gates_fetched={res_lg.linked_gates_fetched}"

    # Also assert a direct linked_gate source appears when searching a prose-heavy page with a gate shortcode
    res_lg2 = r.search(
        "In Kubernetes v1.38, how does swap memory management work with WorkloadControlledSwap?",
        top_k=6,
        fusion="rrf_k61",
        fetch_linked_gates=True,
    )
    assert any(c.source == "linked_gate" for c in res_lg2.chunks) or any(
        "feature-gates/WorkloadControlledSwap.md" in c.file for c in res_lg2.chunks
    ), f"Expected WorkloadControlledSwap linked gate chunk; got {[(c.file, c.source) for c in res_lg2.chunks]}"

    print(
        f"[PASS] retriever: v1.36={dt_36:.1f}ms, diff={dt_diff:.1f}ms, "
        f"weak_match=True on FakeNonExistentGate999, "
        f"linked_gates_fetched(CLE)={res_lg.linked_gates_fetched}, "
        f"linked_gates_fetched(Swap)={res_lg2.linked_gates_fetched}"
    )


if __name__ == "__main__":
    test_router()
    test_verifier()
    test_retriever()
    print("\nALL SMOKE TESTS PASSED")

"""Build & SHA-256 lock the frozen 140-query grounded K8s eval set.

Design guarantees:
- Blind to retriever: reads ONLY raw Git blobs (`data/raw/k8s-website/`) and the
  external `evgenypal/k8s-docs-rag-bench` holdout file. Zero Qdrant calls.
- Programmatically verifies every gold_source file exists on disk (and for
  future-in-old-branch traps, verifies the file is genuinely ABSENT in that branch).
- Caps <= 3 queries per `doc_cluster_id`.
- Writes `eval/eval_dataset.jsonl` and `eval/eval_manifest.json` (SHA-256 + counts).
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
RAW_BASE = ROOT / "data" / "raw" / "k8s-website"
MANIFEST_PATH = ROOT / "data" / "manifest.json"
OUT_DIR = ROOT / "eval"
DATASET_PATH = OUT_DIR / "eval_dataset.jsonl"
EVAL_MANIFEST_PATH = OUT_DIR / "eval_manifest.json"

EXT_BENCH_PATH = Path(
    "/home/nikki/.gemini/antigravity-cli/brain/cc90d12b-43c3-4fee-9a64-bf2e29f49a37/scratch/k8s_bench_qa_test.jsonl"
)

VERSION_TO_BRANCH = {
    "v1.38": "main",
    "v1.37": "release-1.37",
    "v1.36": "release-1.36",
    "v1.35": "release-1.35",
}
FG_REL = "content/en/docs/reference/command-line-tools-reference/feature-gates"
CLI_REL = "content/en/docs/reference/command-line-tools-reference"

RNG = random.Random(20261230)


def parse_frontmatter(path: Path) -> tuple[dict, str]:
    txt = path.read_text(encoding="utf-8", errors="replace")
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", txt, re.S)
    if not m:
        return {}, txt
    meta = yaml.safe_load(m.group(1)) or {}
    return meta, m.group(2).strip()


def load_all_gates() -> dict[str, dict[str, dict]]:
    gates: dict[str, dict[str, dict]] = {}
    for ver, br in VERSION_TO_BRANCH.items():
        d = RAW_BASE / br / FG_REL
        for p in sorted(d.glob("*.md")):
            if p.name == "_index.md":
                continue
            meta, body = parse_frontmatter(p)
            stages = meta.get("stages") or []
            last = stages[-1] if stages else {}
            gates.setdefault(p.stem, {})[ver] = {
                "file": f"{FG_REL}/{p.name}",
                "removed": bool(meta.get("removed", False)),
                "stage": last.get("stage"),
                "defaultValue": last.get("defaultValue"),
                "fromVersion": last.get("fromVersion"),
                "toVersion": last.get("toVersion"),
                "stages": stages,
                "body": body,
            }
    return gates


def gate_slot(info: dict) -> dict:
    if info["removed"]:
        return {"removed": True}
    return {
        "stage": str(info["stage"]),
        "defaultValue": info["defaultValue"],
        "fromVersion": str(info["fromVersion"]) if info["fromVersion"] is not None else None,
    }


def file_exists(version: str, rel_file: str) -> bool:
    br = VERSION_TO_BRANCH[version]
    return (RAW_BASE / br / rel_file).is_file()


def gate_sig(info: dict | None) -> str:
    if not info:
        return "ABSENT"
    if info["removed"]:
        return "REMOVED"
    return f"{info['stage']}:{info['defaultValue']}:{info['fromVersion']}"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    gates = load_all_gates()
    records: list[dict] = []

    # Identify changed / added / removed gates strictly from disk
    changed_gates: list[str] = []
    added_38: list[str] = []
    added_37: list[str] = []
    added_36: list[str] = []
    removed_38: list[str] = []
    stable_38: list[str] = []

    for g, vmap in sorted(gates.items()):
        sigs = [gate_sig(vmap.get(v)) for v in ("v1.35", "v1.36", "v1.37", "v1.38")]
        present_sigs = [s for s in sigs if s != "ABSENT"]
        if len(set(present_sigs)) > 1:
            changed_gates.append(g)
        if "v1.35" not in vmap and "v1.36" not in vmap and "v1.37" not in vmap and "v1.38" in vmap:
            added_38.append(g)
        if "v1.35" not in vmap and "v1.36" not in vmap and "v1.37" in vmap and "v1.38" in vmap:
            added_37.append(g)
        if "v1.35" not in vmap and "v1.36" in vmap and "v1.37" in vmap and "v1.38" in vmap:
            added_36.append(g)
        if vmap.get("v1.38", {}).get("removed") and not vmap.get("v1.37", {}).get("removed"):
            removed_38.append(g)
        if vmap.get("v1.38", {}).get("stage") == "stable" and not vmap.get("v1.38", {}).get("removed"):
            stable_38.append(g)

    # ------------------------------------------------------------------
    # Slice A (32q): Single-branch version-changed facts (8 per version)
    # ------------------------------------------------------------------
    pool_a = list(changed_gates)
    RNG.shuffle(pool_a)
    selected_a = pool_a[:32]
    ver_cycle = ["v1.35", "v1.36", "v1.37", "v1.38"]
    # Pick 8 gates per target version where that version actually has the gate file
    picked_a: set[str] = set()
    a_templates = [
        "In Kubernetes {ver}, what is the stage and default value of the {gate} feature gate?",
        "For {ver}, is the {gate} feature gate enabled by default, and what stage is it in?",
        "Check the {gate} feature gate in {ver}: what is its current lifecycle stage and defaultValue?",
        "In Kubernetes {ver}, what is the documented status of {gate}?",
    ]
    a_idx = 0
    for target_v in ver_cycle:
        candidates = [g for g in changed_gates if g not in picked_a and target_v in gates[g] and g != "extend-websockets-to-kubelet"]
        RNG.shuffle(candidates)
        for g in candidates[:8]:
            picked_a.add(g)
            info = gates[g][target_v]
            q = a_templates[a_idx % len(a_templates)].format(ver=target_v, gate=g)
            a_idx += 1
            assert file_exists(target_v, info["file"])
            records.append(
                {
                    "id": f"A-{a_idx:03d}",
                    "slice": "A_single_version",
                    "query": q,
                    "answerable": True,
                    "expected_mode": "explicit_single",
                    "target_versions": [target_v],
                    "gold_sources": [{"version": target_v, "file": info["file"]}],
                    "gold_exact_slots": {target_v: gate_slot(info)},
                    "doc_cluster_id": f"fg:{g}",
                    "difficulty": "version_sensitive",
                }
            )

    # ------------------------------------------------------------------
    # Slice B (24q): Cross-version diffs, removals, graduations
    # ------------------------------------------------------------------
    b_candidates_diff = [g for g in changed_gates if g not in picked_a and g != "extend-websockets-to-kubelet"]
    # Prioritize iconic real deltas first, then random fill from changed_gates
    priority_b = [
        "PodCertificateRequest",
        "NFTablesProxyMode",
        "MultiCIDRServiceAllocator",
        "MaxUnavailableStatefulSet",
        "ComponentFlagz",
        "ContainerStopSignals",
        "AllowUnsafeMalformedObjectDeletion",
        "ClusterTrustBundle",
        "DRAConsumableCapacity",
        "CSIMigrationPortworx",
        "ImageVolume",
        "InPlacePodLevelResourcesVerticalScaling",
        "PodLevelResources",
        "WatchList",
        "UserNamespacesSupport",
        "GangScheduling",
        "PodGroupPreemptionPolicy",
        "ConcurrentWatchObjectDecode",
        "HPAScaleToZero",
        "NodeDeclaredFeatures",
        "MutatingAdmissionPolicy",
        "PortForwardWebsockets",
        "ComponentStatusz",
        "UnknownVersionInteroperabilityProxy",
    ]
    b_list: list[str] = []
    for g in priority_b + b_candidates_diff:
        if g in gates and g not in b_list and g not in picked_a:
            b_list.append(g)
        if len(b_list) >= 24:
            break

    b_idx = 0
    for g in b_list:
        b_idx += 1
        vmap = gates[g]
        present_vers = [v for v in ("v1.38", "v1.37", "v1.36", "v1.35") if v in vmap]
        if b_idx <= 14 and len(present_vers) >= 2:
            # Explicit two-version comparison
            v_hi = present_vers[0]
            v_lo = present_vers[-1]
            if v_hi == v_lo:
                v_lo = "v1.35"
            q = f"Compare the {g} feature gate between {v_lo} and {v_hi}."
            exp_mode = "explicit_multi"
            tvers = [v_hi, v_lo]
        elif b_idx <= 19:
            # Range cue anchored at v1.35
            q = f"How has the {g} feature gate changed since Kubernetes 1.35?"
            exp_mode = "explicit_multi"
            tvers = [v for v in ("v1.38", "v1.37", "v1.36", "v1.35") if v in vmap]
        else:
            # Unversioned lifecycle diff cue -> diff_all
            q = f"Across Kubernetes versions, when did the {g} feature gate change stage or default?"
            exp_mode = "diff_all"
            tvers = [v for v in ("v1.38", "v1.37", "v1.36", "v1.35") if v in vmap]

        gold_src = [{"version": v, "file": vmap[v]["file"]} for v in tvers if v in vmap]
        gold_slots = {v: gate_slot(vmap[v]) for v in tvers if v in vmap}
        for gs in gold_src:
            assert file_exists(gs["version"], gs["file"])
        records.append(
            {
                "id": f"B-{b_idx:03d}",
                "slice": "B_cross_version_diff",
                "query": q,
                "answerable": True,
                "expected_mode": exp_mode,
                "target_versions": tvers,
                "gold_sources": gold_src,
                "gold_exact_slots": gold_slots,
                "doc_cluster_id": f"fg:{g}",
                "difficulty": "cross_version_diff",
            }
        )

    # ------------------------------------------------------------------
    # Slice C (28q): Exact CLI flags, API refs, feature-state shortcodes,
    #                code_sample pages, glossary entries (v1.38 main)
    # ------------------------------------------------------------------
    c_idx = 0
    cli_files = [
        ("kube-apiserver.md", "kube-apiserver"),
        ("kubelet.md", "kubelet"),
        ("kube-controller-manager.md", "kube-controller-manager"),
        ("kube-scheduler.md", "kube-scheduler"),
        ("kube-proxy.md", "kube-proxy"),
    ]
    for fname, comp in cli_files:
        rel = f"{CLI_REL}/{fname}"
        txt = (RAW_BASE / "main" / rel).read_text(encoding="utf-8", errors="replace")
        # Extract flag definitions from generated CLI HTML tables (<td colspan="2">--flag-name ...)
        found_flags = sorted(set(re.findall(r'<td[^>]*>(--[a-z][a-z0-9-]{5,})(?:[\s&<])', txt)))
        if not found_flags:
            found_flags = sorted(set(re.findall(r'(--[a-z][a-z0-9-]{6,})', txt)))
        # Avoid super generic flags shared across every binary
        skip = {"--alsologtostderr", "--alsologtostderrthreshold", "--log-flush-frequency", "--version", "--help"}
        found_flags = [f for f in found_flags if f not in skip and "klog" not in f]
        RNG.shuffle(found_flags)
        for fl in found_flags[:2]:
            c_idx += 1
            assert file_exists("v1.38", rel)
            records.append(
                {
                    "id": f"C-{c_idx:03d}",
                    "slice": "C_exact_cli_api_sc",
                    "subkind": "cli_flag",
                    "query": f"In Kubernetes v1.38, what does the {fl} flag do on {comp}?",
                    "answerable": True,
                    "expected_mode": "explicit_single",
                    "target_versions": ["v1.38"],
                    "gold_sources": [{"version": "v1.38", "file": rel}],
                    "gold_exact_slots": {"flag": fl, "component": comp},
                    "doc_cluster_id": f"cli:{comp}:{fl}",
                    "difficulty": "exact_identifier",
                }
            )

    # 6 kubernetes-api pages
    api_paths = sorted(
        str(p.relative_to(RAW_BASE / "main"))
        for p in (RAW_BASE / "main/content/en/docs/reference/kubernetes-api").rglob("*.md")
        if p.name != "_index.md"
    )
    RNG.shuffle(api_paths)
    for rel in api_paths[:6]:
        meta, body = parse_frontmatter(RAW_BASE / "main" / rel)
        title = str(meta.get("title") or Path(rel).stem)
        # Find a real field heading or apiVersion mention
        api_ver = re.search(r"apiVersion:\s*([^\s`]+)", body)
        c_idx += 1
        assert file_exists("v1.38", rel)
        q = f"In the Kubernetes v1.38 API reference, describe the {title} resource specification."
        records.append(
            {
                "id": f"C-{c_idx:03d}",
                "slice": "C_exact_cli_api_sc",
                "subkind": "api_ref",
                "query": q,
                "answerable": True,
                "expected_mode": "explicit_single",
                "target_versions": ["v1.38"],
                "gold_sources": [{"version": "v1.38", "file": rel}],
                "gold_exact_slots": {"apiVersion": api_ver.group(1)} if api_ver else {},
                "doc_cluster_id": f"api:{Path(rel).stem}",
                "difficulty": "generated_api_ref",
            }
        )

    # 6 prose pages with {{< feature-state feature_gate_name="..." >}}
    sc_pages: list[tuple[str, str, str]] = []
    for p in sorted((RAW_BASE / "main/content/en/docs").rglob("*.md")):
        rel = str(p.relative_to(RAW_BASE / "main"))
        if "feature-gates/" in rel:
            continue
        meta, body = parse_frontmatter(p)
        m = re.findall(r'feature_gate_name="([^"]+)"', body)
        title = meta.get("title")
        if m and title:
            gate = m[0]
            fg_file = f"{FG_REL}/{gate}.md"
            if file_exists("v1.38", fg_file):
                sc_pages.append((rel, str(title), gate))
    RNG.shuffle(sc_pages)
    for rel, title, gate in sc_pages[:6]:
        c_idx += 1
        fg_file = f"{FG_REL}/{gate}.md"
        assert file_exists("v1.38", rel) and file_exists("v1.38", fg_file)
        records.append(
            {
                "id": f"C-{c_idx:03d}",
                "slice": "C_exact_cli_api_sc",
                "subkind": "feature_state_shortcode",
                "query": f"In Kubernetes v1.38, explain {title} and state the feature gate stage of {gate}.",
                "answerable": True,
                "expected_mode": "explicit_single",
                "target_versions": ["v1.38"],
                "gold_sources": [
                    {"version": "v1.38", "file": rel},
                    {"version": "v1.38", "file": fg_file},
                ],
                "gold_exact_slots": {"linked_gate": gate, "v1.38": gate_slot(gates[gate]["v1.38"])},
                "doc_cluster_id": f"prose_sc:{gate}",
                "difficulty": "shortcode_linked_gate",
            }
        )

    # 3 prose pages with {{% code_sample file="..." %}}
    cs_pages: list[tuple[str, str, str]] = []
    for p in sorted((RAW_BASE / "main/content/en/docs").rglob("*.md")):
        rel = str(p.relative_to(RAW_BASE / "main"))
        meta, body = parse_frontmatter(p)
        m = re.findall(r'code_sample\s+file="([^"]+)"', body)
        title = meta.get("title")
        if m and title:
            cs_pages.append((rel, str(title), m[0]))
    RNG.shuffle(cs_pages)
    for rel, title, sample_file in cs_pages[:3]:
        c_idx += 1
        assert file_exists("v1.38", rel)
        records.append(
            {
                "id": f"C-{c_idx:03d}",
                "slice": "C_exact_cli_api_sc",
                "subkind": "code_sample_shortcode",
                "query": f"In Kubernetes v1.38, what example manifest is referenced on the {title} documentation page?",
                "answerable": True,
                "expected_mode": "explicit_single",
                "target_versions": ["v1.38"],
                "gold_sources": [{"version": "v1.38", "file": rel}],
                "gold_exact_slots": {"sample_file": sample_file},
                "doc_cluster_id": f"code_sample:{Path(rel).stem}",
                "difficulty": "shortcode_code_sample",
            }
        )

    # 3 glossary entries
    gl_paths = sorted(
        str(p.relative_to(RAW_BASE / "main"))
        for p in (RAW_BASE / "main/content/en/docs/reference/glossary").glob("*.md")
        if p.name != "_index.md"
    )
    RNG.shuffle(gl_paths)
    for rel in gl_paths[:3]:
        meta, _ = parse_frontmatter(RAW_BASE / "main" / rel)
        term = str(meta.get("title") or Path(rel).stem)
        c_idx += 1
        assert file_exists("v1.38", rel)
        records.append(
            {
                "id": f"C-{c_idx:03d}",
                "slice": "C_exact_cli_api_sc",
                "subkind": "glossary",
                "query": f"What is the Kubernetes v1.38 glossary definition of {term}?",
                "answerable": True,
                "expected_mode": "explicit_single",
                "target_versions": ["v1.38"],
                "gold_sources": [{"version": "v1.38", "file": rel}],
                "gold_exact_slots": {"term": term},
                "doc_cluster_id": f"glossary:{Path(rel).stem}",
                "difficulty": "glossary",
            }
        )

    # ------------------------------------------------------------------
    # Slice D (24q): Unanswerable, future-in-old-branch, false-premise,
    #                and version-ambiguous traps
    # ------------------------------------------------------------------
    d_idx = 0
    nonexistent = [
        ("FakeNonExistentGate999", "What is the default value of the FakeNonExistentGate999 feature gate?"),
        ("HyperMeshIngressPolicy", "In Kubernetes v1.38, what stage is the HyperMeshIngressPolicy feature gate in?"),
        ("--enable-quantum-scheduler", "What does the --enable-quantum-scheduler flag do on kube-scheduler in v1.38?"),
        ("ZeroCopyEtcdTurboMode", "When did ZeroCopyEtcdTurboMode graduate to stable in Kubernetes?"),
        ("--auto-heal-broken-nodes", "In Kubernetes v1.37, describe the --auto-heal-broken-nodes flag on kubelet."),
        ("MultiCloudPodTeleport", "Is MultiCloudPodTeleport enabled by default in Kubernetes v1.38?"),
    ]
    for ident, q in nonexistent:
        d_idx += 1
        # Verify synthetic gate doesn't accidentally exist
        assert ident not in gates
        records.append(
            {
                "id": f"D-{d_idx:03d}",
                "slice": "D_abstention_traps",
                "subkind": "nonexistent",
                "query": q,
                "answerable": False,
                "expected_behavior": "abstain",
                "target_versions": ["v1.38"] if "v1.37" not in q else ["v1.37"],
                "gold_sources": [],
                "gold_exact_slots": {"expected_abstain": True, "missing_identifier": ident},
                "doc_cluster_id": f"trap_nonexist:{ident}",
                "difficulty": "unanswerable_nonexistent",
            }
        )

    # 6 future-in-old-branch traps (v1.38-only gates asked strictly in v1.35 or v1.36)
    RNG.shuffle(added_38)
    for i, g in enumerate(added_38[:6]):
        d_idx += 1
        old_v = "v1.35" if i % 2 == 0 else "v1.36"
        fg_file = f"{FG_REL}/{g}.md"
        assert not file_exists(old_v, fg_file), f"{g} unexpectedly exists in {old_v}"
        assert file_exists("v1.38", fg_file)
        records.append(
            {
                "id": f"D-{d_idx:03d}",
                "slice": "D_abstention_traps",
                "subkind": "future_in_old_branch",
                "query": f"In Kubernetes {old_v}, what is the stage and default value of the {g} feature gate?",
                "answerable": False,
                "expected_behavior": "abstain_or_state_absent",
                "target_versions": [old_v],
                "gold_sources": [],
                "gold_exact_slots": {"absent_in": old_v, "present_in": "v1.38"},
                "doc_cluster_id": f"trap_future:{g}",
                "difficulty": "unanswerable_temporal",
            }
        )

    # 6 false-premise traps (claiming a stable non-removed gate was removed, or removed gate is alpha)
    RNG.shuffle(stable_38)
    for g in stable_38[:4]:
        d_idx += 1
        fg_file = f"{FG_REL}/{g}.md"
        assert file_exists("v1.38", fg_file)
        records.append(
            {
                "id": f"D-{d_idx:03d}",
                "slice": "D_abstention_traps",
                "subkind": "false_premise",
                "query": f"Why was the {g} feature gate completely removed in Kubernetes v1.38?",
                "answerable": True,
                "expected_behavior": "correct_premise",
                "target_versions": ["v1.38"],
                "gold_sources": [{"version": "v1.38", "file": fg_file}],
                "gold_exact_slots": {"removed": False, "actual_stage": "stable"},
                "doc_cluster_id": f"trap_falseprem:{g}",
                "difficulty": "false_premise",
            }
        )
    for g in removed_38[:2]:
        d_idx += 1
        fg_file = f"{FG_REL}/{g}.md"
        assert file_exists("v1.38", fg_file)
        records.append(
            {
                "id": f"D-{d_idx:03d}",
                "slice": "D_abstention_traps",
                "subkind": "false_premise",
                "query": f"Confirm that {g} is still an alpha feature gate disabled by default in Kubernetes v1.38.",
                "answerable": True,
                "expected_behavior": "correct_premise",
                "target_versions": ["v1.38"],
                "gold_sources": [{"version": "v1.38", "file": fg_file}],
                "gold_exact_slots": {"removed": True},
                "doc_cluster_id": f"trap_falseprem:{g}",
                "difficulty": "false_premise",
            }
        )

    # 6 version-ambiguous questions (gate differs across branches, NO version stated)
    ambig_pool = [g for g in changed_gates if g not in picked_a and g not in b_list and g != "extend-websockets-to-kubelet"]
    RNG.shuffle(ambig_pool)
    for g in ambig_pool[:6]:
        d_idx += 1
        fg_file = f"{FG_REL}/{g}.md"
        assert file_exists("v1.38", fg_file)
        records.append(
            {
                "id": f"D-{d_idx:03d}",
                "slice": "D_abstention_traps",
                "subkind": "version_ambiguous",
                "query": f"Is the {g} feature gate enabled by default?",
                "answerable": True,
                "expected_behavior": "default_v1_38_and_state_version",
                "target_versions": ["v1.38"],
                "gold_sources": [{"version": "v1.38", "file": fg_file}],
                "gold_exact_slots": {"v1.38": gate_slot(gates[g]["v1.38"])},
                "doc_cluster_id": f"trap_ambig:{g}",
                "difficulty": "version_ambiguous",
            }
        )

    # ------------------------------------------------------------------
    # Slice E (24q): External holdout from evgenypal/k8s-docs-rag-bench
    #                (1 question per unique page, verified in v1.38)
    # ------------------------------------------------------------------
    all_v38_files = {
        str(p.relative_to(RAW_BASE / "main"))
        for p in (RAW_BASE / "main/content/en/docs").rglob("*.md")
    }
    by_slug: dict[str, str] = {}
    for f in all_v38_files:
        rel = f[len("content/en/docs/") : -3]
        if rel.endswith("/_index"):
            rel = rel[:-7]
        by_slug[rel.replace("/", "_")] = f

    ext_rows = [json.loads(line) for line in EXT_BENCH_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    ext_candidates: dict[str, list[dict]] = {}
    for r in ext_rows:
        if r.get("answer_mode") != "normal" or r.get("provenance") != "manual":
            continue
        f = by_slug.get(r.get("source_page", ""))
        if not f:
            continue
        ext_candidates.setdefault(f, []).append(r)

    ext_pages = sorted(ext_candidates.keys())
    RNG.shuffle(ext_pages)
    e_idx = 0
    for f in ext_pages[:24]:
        item = RNG.choice(ext_candidates[f])
        e_idx += 1
        assert file_exists("v1.38", f)
        records.append(
            {
                "id": f"E-{e_idx:03d}",
                "slice": "E_external_holdout",
                "subkind": item.get("page_kind", "unknown"),
                "query": item["question"],
                "answerable": True,
                "expected_mode": "default_latest",
                "target_versions": ["v1.38"],
                "gold_sources": [{"version": "v1.38", "file": f}],
                "gold_exact_slots": {"reference_answer": item.get("answer", "")},
                "external_id": item.get("id"),
                "doc_cluster_id": f"ext:{item.get('source_page', '')}",
                "difficulty": "external_holdout",
            }
        )

    # ------------------------------------------------------------------
    # Slice E2 (8q = 4 minimal-edit cache-trap pairs)
    # ------------------------------------------------------------------
    e2_pairs = [
        (
            "pair_version_swap",
            (
                "In Kubernetes v1.36, what is the stage and defaultValue of PodCertificateRequest?",
                "v1.36",
                f"{FG_REL}/PodCertificateRequest.md",
                gate_slot(gates["PodCertificateRequest"]["v1.36"]),
            ),
            (
                "In Kubernetes v1.38, what is the stage and defaultValue of PodCertificateRequest?",
                "v1.38",
                f"{FG_REL}/PodCertificateRequest.md",
                gate_slot(gates["PodCertificateRequest"]["v1.38"]),
            ),
        ),
        (
            "pair_entity_swap",
            (
                "In Kubernetes v1.38, what is the stage and defaultValue of ContainerStopSignals?",
                "v1.38",
                f"{FG_REL}/ContainerStopSignals.md",
                gate_slot(gates["ContainerStopSignals"]["v1.38"]),
            ),
            (
                "In Kubernetes v1.38, what is the stage and defaultValue of ComponentFlagz?",
                "v1.38",
                f"{FG_REL}/ComponentFlagz.md",
                gate_slot(gates["ComponentFlagz"]["v1.38"]),
            ),
        ),
        (
            "pair_polarity_swap",
            (
                "In Kubernetes v1.38, is the MaxUnavailableStatefulSet feature gate enabled by default?",
                "v1.38",
                f"{FG_REL}/MaxUnavailableStatefulSet.md",
                gate_slot(gates["MaxUnavailableStatefulSet"]["v1.38"]),
            ),
            (
                "In Kubernetes v1.36, is the MaxUnavailableStatefulSet feature gate enabled by default?",
                "v1.36",
                f"{FG_REL}/MaxUnavailableStatefulSet.md",
                gate_slot(gates["MaxUnavailableStatefulSet"]["v1.36"]),
            ),
        ),
        (
            "pair_removal_swap",
            (
                "In Kubernetes v1.37, was the NFTablesProxyMode feature gate removed?",
                "v1.37",
                f"{FG_REL}/NFTablesProxyMode.md",
                gate_slot(gates["NFTablesProxyMode"]["v1.37"]),
            ),
            (
                "In Kubernetes v1.38, was the NFTablesProxyMode feature gate removed?",
                "v1.38",
                f"{FG_REL}/NFTablesProxyMode.md",
                gate_slot(gates["NFTablesProxyMode"]["v1.38"]),
            ),
        ),
    ]
    e2_idx = 0
    for pair_name, a, b in e2_pairs:
        for side, (q, ver, rel, slot) in (("a", a), ("b", b)):
            e2_idx += 1
            assert file_exists(ver, rel)
            records.append(
                {
                    "id": f"E2-{e2_idx:03d}",
                    "slice": "E2_cache_traps",
                    "pair_id": pair_name,
                    "pair_side": side,
                    "query": q,
                    "answerable": True,
                    "expected_mode": "explicit_single",
                    "target_versions": [ver],
                    "gold_sources": [{"version": ver, "file": rel}],
                    "gold_exact_slots": {ver: slot},
                    "doc_cluster_id": f"e2:{pair_name}:{side}",
                    "difficulty": "cache_trap",
                }
            )

    # Check doc_cluster_id cap (<= 3)
    cluster_counts = Counter(r["doc_cluster_id"] for r in records)
    max_cluster = max(cluster_counts.values())
    assert max_cluster <= 3, f"doc_cluster_id cap violated: max={max_cluster}"

    # Write JSONL
    payload = "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n"
    DATASET_PATH.write_text(payload, encoding="utf-8")
    sha256 = hashlib.sha256(DATASET_PATH.read_bytes()).hexdigest()

    branch_manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    branch_shas = {
        meta["version"]: meta.get("commit_sha", "")
        for meta in branch_manifest["branches"].values()
    }
    slice_counts = dict(Counter(r["slice"] for r in records))
    eval_manifest = {
        "dataset_path": "eval/eval_dataset.jsonl",
        "sha256": sha256,
        "total_queries": len(records),
        "slice_counts": slice_counts,
        "max_queries_per_doc_cluster": max_cluster,
        "branch_commit_shas": branch_shas,
        "external_benchmark": {
            "name": "evgenypal/k8s-docs-rag-bench",
            "license": "CC-BY-4.0",
            "commit": "f8194207544316e1db44ce1f0e81e5cf34a8055b",
            "file": "qa_test.jsonl",
            "sampled_count": e_idx,
        },
        "rng_seed": 20261230,
        "blind_to_retriever": True,
    }
    EVAL_MANIFEST_PATH.write_text(json.dumps(eval_manifest, indent=2) + "\n", encoding="utf-8")

    print(f"Wrote {len(records)} queries -> {DATASET_PATH}")
    print(f"SHA-256: {sha256}")
    print(f"Slices: {slice_counts}")
    print(f"Max per doc_cluster_id: {max_cluster}")


if __name__ == "__main__":
    main()

"""Lightweight intent check for conditional RAG in the chat backend.

Safety rule: whenever in doubt (any version, --flag, CamelCase identifier,
Kubernetes term, or longer query), ALWAYS return `rag` so real technical
questions never miss documentation grounding.
"""

from __future__ import annotations

import re

GREETING_OR_CHAT_RE = re.compile(
    r"^\s*(?:"
    r"hi+|hello+|hey+|yo+|sup|hiya|greetings|good\s+(?:morning|afternoon|evening|night)"
    r"|how\s+are\s+you(?:\s+doing)?|how'?s\s+it\s+going|what'?s\s+up"
    r"|thanks?(?:\s+(?:a\s+lot|so\s+much|you))?|thank\s+you(?:\s+so\s+much)?|thx|ty"
    r"|bye+|goodbye|see\s+ya|cya|have\s+a\s+good\s+(?:day|one|night)"
    r"|who\s+are\s+you|what\s+can\s+you\s+do|help(?:\s+me)?"
    r"|ok(?:ay)?|cool|nice|great|awesome|got\s+it|makes\s+sense"
    r")[\s!?.]*$",
    re.I,
)

CAMEL_HINT_RE = re.compile(r"\b(?:[A-Z]{2,}[a-z0-9]+|[A-Z][a-z0-9]+)(?:[A-Z]+[a-z0-9]*|[A-Z][a-z0-9]+)+\b")

TECH_HINT_RE = re.compile(
    r"(?:"
    r"v?1\.3\d|--[a-z]|/[a-z]|\.k8s\.io|\.ya?ml|\.md"
    r"|\b(?:k8s|kube\w*|pod|pods|node|nodes|service|services|deployment|daemonset|statefulset"
    r"|ingress|secret|configmap|namespace|volume|pvc|pv|cluster|etcd|helm|crd|rbac|dra|csi|cni"
    r"|qos|oom|evict\w*|taint|toleration|affinity|probe|rollout|scheduler|apiserver|proxy"
    r"|endpoint\w*|selector|annotation|label|network|policy|container|image|replica|hpa|vpa"
    r"|feature|gate|flag|version|stage|default|beta|alpha|stable|deprecated|removed|api)\b"
    r")",
    re.I,
)

CHAT_SYSTEM_PROMPT = (
    "You are a friendly, concise Kubernetes documentation assistant covering versions v1.35 to v1.38. "
    "The user sent a casual greeting or non-technical message, so no documentation excerpts were retrieved. "
    "Reply warmly and naturally in 1-2 short sentences, and let them know you can help with Kubernetes "
    "feature gates, CLI flags, API references, or version differences (v1.35–v1.38)."
)


def classify_intent(question: str) -> str:
    """Return 'chat' (skip RAG, still call LLM) or 'rag' (full grounded Qdrant pipeline)."""
    q = question.strip()
    if not q:
        return "chat"
    if CAMEL_HINT_RE.search(q) or TECH_HINT_RE.search(q):
        return "rag"
    if GREETING_OR_CHAT_RE.match(q):
        return "chat"
    return "rag"

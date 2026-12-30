"""CLI entry point for `./ask "question"` (prints exact brief JSON to stdout)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.assistant import DEFAULT_FUSION, DEFAULT_MODE, K8sAssistant
from src.llm import DEFAULT_BASE_URL, DEFAULT_MODEL, OpenAICompatClient


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask the grounded Kubernetes docs assistant.")
    parser.add_argument("question", help="Question to answer")
    parser.add_argument("--fusion", default=DEFAULT_FUSION, help="Fusion mode (default: dbsf)")
    parser.add_argument("--mode", default=DEFAULT_MODE, choices=["auto_json", "llm_json"], help="auto_json (code builds JSON+quotes) or llm_json")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="LLM model name")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="OpenAI-compatible base URL")
    parser.add_argument("--top-k", type=int, default=6, help="Chunks for single-branch queries")
    parser.add_argument("--no-retry", action="store_true", help="Disable 1x verifier retry")
    parser.add_argument("--debug", action="store_true", help="Print diagnostics to stderr")
    args = parser.parse_args()

    llm = OpenAICompatClient(base_url=args.base_url, model=args.model)
    assistant = K8sAssistant(
        llm=llm,
        fusion=args.fusion,
        mode=args.mode,
        top_k=args.top_k,
        enable_retry=not args.no_retry,
    )
    res = assistant.ask(args.question)
    if args.debug:
        print(
            json.dumps(
                {
                    "route_mode": res.route_mode,
                    "versions": res.target_versions,
                    "fusion": res.fusion,
                    "model": res.model,
                    "weak_match": res.weak_match,
                    "abstained": res.abstained,
                    "retried": res.retried,
                    "schema_valid": res.schema_valid,
                    "failed_quotes": res.failed_quotes,
                    "retrieval_ms": res.retrieval_ms,
                    "llm_ms": res.llm_ms,
                    "total_ms": res.total_ms,
                    "input_tokens": res.input_tokens,
                    "output_tokens": res.output_tokens,
                    "cost_usd": res.cost_usd,
                },
                indent=2,
            ),
            file=sys.stderr,
        )
    print(json.dumps(res.to_brief_json(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

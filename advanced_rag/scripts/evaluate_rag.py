"""
CLI runner for the RAG evaluation harness.

Usage:
    python -m scripts.evaluate_rag eval/golden_set.jsonl
    python -m scripts.evaluate_rag eval/golden_set.jsonl --no-judge --out report.json

Requires the app to be importable (same env as the server) and documents already
ingested so retrieval has something to find.
"""

import argparse
import asyncio
import json

from app.eval.rag_eval import RagEvaluator, load_golden_set


async def _main(path: str, use_judge: bool, out: str | None) -> None:
    golden = load_golden_set(path)
    report = await RagEvaluator(use_llm_judge=use_judge).evaluate(golden)

    print(json.dumps(report["aggregate"], indent=2))
    if out:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
        print(f"\nFull report written to {out}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Evaluate the RAG pipeline against a golden set.")
    ap.add_argument("golden", help="Path to a JSONL golden set.")
    ap.add_argument("--no-judge", action="store_true", help="Skip the LLM-judge metrics.")
    ap.add_argument("--out", default=None, help="Write the full per-item report to this JSON file.")
    args = ap.parse_args()
    asyncio.run(_main(args.golden, not args.no_judge, args.out))


if __name__ == "__main__":
    main()

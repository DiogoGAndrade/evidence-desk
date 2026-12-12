"""Compare chunking strategies and retrieval modes on one benchmark split."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict

from evidence_desk.config import INDEX_DIR, MODEL_DIR, ROOT, load_settings
from evidence_desk.eval.benchmark import load, matches, verify_frozen
from evidence_desk.eval.metrics import mean, percentile, recall_at_k, reciprocal_rank
from evidence_desk.index import VersionIndex
from evidence_desk.models import OnnxEmbedder, OnnxReranker
from evidence_desk.retrieval import MODES, Retriever

KS = (1, 3, 5, 10)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=["dev", "test"])
    parser.add_argument("--strategies", nargs="+", default=["section", "window"])
    args = parser.parse_args()
    verify_frozen()
    settings = load_settings()["retrieval"]
    questions = [q for q in load(args.split) if q["answerable"]]
    versions = sorted({q["version"] for q in load("dev") + load("test")})
    embedder = OnnxEmbedder(MODEL_DIR / "bge-small-en-v1.5")
    reranker = OnnxReranker(MODEL_DIR / "ms-marco-MiniLM-L6-v2")
    results = {}
    for strategy in args.strategies:
        indexes = {v: VersionIndex.load(INDEX_DIR / strategy / v, v) for v in versions}
        retriever = Retriever(
            indexes,
            embedder,
            reranker,
            candidates=settings["candidates"],
            rerank_candidates=settings["rerank_candidates"],
            rrf_k=settings["rrf_k"],
        )
        retriever.search("warm up", versions[0], "hybrid_rerank", 5)
        for mode in MODES:
            rows = []
            for q in questions:
                run = retriever.search(q["question"], q["version"], mode, max(KS))
                relevance = [
                    {g for g, gold in enumerate(q["gold"]) if matches(h.chunk, gold, q["version"])}
                    for h in run.hits
                ]
                rows.append(
                    {
                        "id": q["id"],
                        "category": q["category"],
                        "seconds": run.seconds,
                        "mrr": reciprocal_rank(relevance),
                        **{f"recall@{k}": recall_at_k(relevance, len(q["gold"]), k) for k in KS},
                        "top": [f"{h.chunk.document_id}#{h.chunk.anchor}" for h in run.hits[:3]],
                    }
                )
            metrics = ("mrr", *(f"recall@{k}" for k in KS))
            categories = defaultdict(list)
            for row in rows:
                categories[row["category"]].append(row)
            results[f"{strategy}/{mode}"] = {
                "questions": len(rows),
                **{m: round(mean([r[m] for r in rows]), 4) for m in metrics},
                "latency_ms_mean": round(1000 * mean([r["seconds"] for r in rows]), 1),
                "latency_ms_p95": round(1000 * percentile([r["seconds"] for r in rows], 95), 1),
                "by_category": {
                    name: {
                        "n": len(group),
                        "recall@5": round(mean([r["recall@5"] for r in group]), 4),
                        "mrr": round(mean([r["mrr"] for r in group]), 4),
                    }
                    for name, group in sorted(categories.items())
                },
                "failures_at_5": [
                    {"id": r["id"], "recall@5": r["recall@5"], "top": r["top"]}
                    for r in rows
                    if r["recall@5"] < 1
                ],
            }
            summary = results[f"{strategy}/{mode}"]
            print(
                f"{strategy}/{mode:14s} "
                + " ".join(f"{m}={summary[m]:.3f}" for m in metrics)
                + f" p95={summary['latency_ms_p95']}ms",
                flush=True,
            )
        for index in indexes.values():
            index.close()
    out = ROOT / "reports" / f"retrieval_{args.split}.json"
    out.write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

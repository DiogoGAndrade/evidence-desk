"""Ingest the pinned corpus and (re)build every version index."""

from __future__ import annotations

import argparse
import json
import sys
import time

import numpy as np

from evidence_desk.config import INDEX_DIR, MODEL_DIR, RAW_DIR, load_corpus_config
from evidence_desk.index import build
from evidence_desk.ingest import ingest
from evidence_desk.models import OnnxEmbedder


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strategies", nargs="+", default=["section", "window"])
    args = parser.parse_args()
    corpus = load_corpus_config()
    embedder = OnnxEmbedder(MODEL_DIR / "bge-small-en-v1.5")
    cache_path = INDEX_DIR / "embedding_cache.npz"
    cache = {}
    if cache_path.exists():
        with np.load(cache_path, allow_pickle=False) as stored:
            cache = {k: stored[k] for k in stored.files}
    summary = {}
    for strategy in args.strategies:
        for version in corpus["versions"]:
            started = time.perf_counter()
            result = ingest(RAW_DIR, version, corpus["documents"], strategy)
            meta = build(result, INDEX_DIR / strategy / version, embedder, cache=cache)
            meta["total_seconds"] = round(time.perf_counter() - started, 2)
            summary[f"{strategy}/{version}"] = meta
            print(strategy, version, json.dumps(meta), flush=True)
            np.savez(cache_path, **cache)
    reports = INDEX_DIR.parents[1] / "reports"
    reports.mkdir(exist_ok=True)
    (reports / "index_build.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

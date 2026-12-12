"""Lexical, dense and hybrid retrieval with inspectable ranks and scores."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from evidence_desk.chunking import Chunk
from evidence_desk.index import VersionIndex, embed_text
from evidence_desk.models import Embedder, OnnxReranker

MODES = ("lexical", "dense", "hybrid", "hybrid_rerank")


@dataclass
class Hit:
    chunk: Chunk
    rank: int
    score: float
    lexical_rank: int | None = None
    lexical_score: float | None = None
    dense_rank: int | None = None
    dense_score: float | None = None
    rerank_score: float | None = None


@dataclass
class Retrieval:
    mode: str
    hits: list[Hit]
    seconds: float
    max_dense: float | None = None
    timings: dict[str, float] = field(default_factory=dict)


def rrf(rankings: list[list[int]], k: int = 60) -> list[tuple[int, float]]:
    """Reciprocal rank fusion: sum of 1 / (k + rank) over the input rankings."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, 1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))


class Retriever:
    def __init__(
        self,
        indexes: dict[str, VersionIndex],
        embedder: Embedder | None,
        reranker: OnnxReranker | None = None,
        *,
        candidates: int = 50,
        rerank_candidates: int = 20,
        rrf_k: int = 60,
    ) -> None:
        self.indexes = indexes
        self.embedder = embedder
        self.reranker = reranker
        self.candidates = candidates
        self.rerank_candidates = rerank_candidates
        self.rrf_k = rrf_k

    @property
    def versions(self) -> list[str]:
        return sorted(self.indexes)

    @property
    def available_modes(self) -> list[str]:
        """Modes that can run with the models that are loaded. Lexical search needs none."""
        modes = ["lexical"]
        if self.embedder is not None:
            modes += ["dense", "hybrid"]
            if self.reranker is not None:
                modes.append("hybrid_rerank")
        return [m for m in MODES if m in modes]

    def search(self, query: str, version: str, mode: str = "hybrid", top_k: int = 5) -> Retrieval:
        if mode not in MODES:
            raise ValueError(f"unknown retrieval mode: {mode}")
        if mode != "lexical" and self.embedder is None:
            raise ValueError(f"{mode} retrieval needs the embedding model, which is not loaded")
        if version not in self.indexes:
            raise ValueError(f"version {version} is not indexed; available: {self.versions}")
        if mode == "hybrid_rerank" and self.reranker is None:
            raise ValueError("reranker is not loaded")
        index = self.indexes[version]
        started = time.perf_counter()
        timings: dict[str, float] = {}

        lexical: list[tuple[int, float]] = []
        if mode != "dense":
            lexical = index.lexical(query, self.candidates)
            timings["lexical"] = time.perf_counter() - started
        dense: list[tuple[int, float]] = []
        if mode != "lexical":
            mark = time.perf_counter()
            dense = index.dense(self.embedder.embed_query(query), self.candidates)
            timings["dense"] = time.perf_counter() - mark

        if mode == "lexical":
            fused = lexical
        elif mode == "dense":
            fused = dense
        else:
            fused = rrf([[i for i, _ in lexical], [i for i, _ in dense]], self.rrf_k)

        lex = {i: (r, s) for r, (i, s) in enumerate(lexical, 1)}
        den = {i: (r, s) for r, (i, s) in enumerate(dense, 1)}
        reranked: dict[int, float] = {}
        if mode == "hybrid_rerank" and fused:
            mark = time.perf_counter()
            head = [i for i, _ in fused[: self.rerank_candidates]]
            scores = self.reranker.score(query, [embed_text(index.chunks[i]) for i in head])
            reranked = dict(zip(head, scores, strict=True))
            fused = sorted(reranked.items(), key=lambda kv: (-kv[1], kv[0]))
            timings["rerank"] = time.perf_counter() - mark

        hits = [
            Hit(
                chunk=index.chunks[i],
                rank=rank,
                score=score,
                lexical_rank=lex[i][0] if i in lex else None,
                lexical_score=lex[i][1] if i in lex else None,
                dense_rank=den[i][0] if i in den else None,
                dense_score=den[i][1] if i in den else None,
                rerank_score=reranked.get(i),
            )
            for rank, (i, score) in enumerate(fused[:top_k], 1)
        ]
        return Retrieval(
            mode=mode,
            hits=hits,
            seconds=time.perf_counter() - started,
            max_dense=dense[0][1] if dense else None,
            timings=timings,
        )

"""Build and load the per-version lexical (SQLite FTS5) and dense (NumPy) indexes."""

from __future__ import annotations

import json
import shutil
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from evidence_desk.chunking import Chunk, sha256
from evidence_desk.ingest import IngestResult, diff_chunks
from evidence_desk.models import Embedder
from evidence_desk.text import STOPWORDS, tokens


def embed_text(chunk: Chunk) -> str:
    return f"{chunk.title}\n{chunk.content}"


def load_chunks(path: Path) -> list[Chunk]:
    with path.open(encoding="utf-8") as handle:
        return [Chunk.from_dict(json.loads(line)) for line in handle]


def _write_lexical(path: Path, chunks: list[Chunk]) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "CREATE VIRTUAL TABLE fts USING fts5(title, body, parts, "
            "tokenize=\"unicode61 tokenchars '_'\")"
        )
        connection.executemany(
            "INSERT INTO fts(rowid, title, body, parts) VALUES (?, ?, ?, ?)",
            [
                (
                    row,
                    c.title,
                    c.content,
                    " ".join(
                        p
                        for t in tokens(c.content + " " + c.title)
                        if "_" in t
                        for p in t.split("_")
                        if p
                    ),
                )
                for row, c in enumerate(chunks)
            ],
        )
        connection.commit()
    finally:
        connection.close()


def build(
    result: IngestResult,
    directory: Path,
    embedder: Embedder,
    *,
    cache: dict[str, np.ndarray] | None = None,
) -> dict:
    """Rebuild an index from scratch and swap it into place."""
    cache = {} if cache is None else cache
    chunks = result.chunks
    previous = load_chunks(directory / "chunks.jsonl") if directory.exists() else []
    staging = directory.with_name(directory.name + ".building")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)

    with (staging / "chunks.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for chunk in chunks:
            handle.write(json.dumps(chunk.to_dict(), ensure_ascii=False) + "\n")

    started = time.perf_counter()
    _write_lexical(staging / "lexical.sqlite", chunks)
    lexical_seconds = time.perf_counter() - started

    started = time.perf_counter()
    keys = [sha256(embedder.name + "\x1f" + embed_text(c)) for c in chunks]
    todo = [i for i, key in enumerate(keys) if key not in cache]
    if todo:
        for i, vector in zip(
            todo, embedder.embed([embed_text(chunks[i]) for i in todo]), strict=True
        ):
            cache[keys[i]] = vector
    matrix = np.stack([cache[k] for k in keys]).astype(np.float32)
    np.save(staging / "vectors.npy", matrix)
    dense_seconds = time.perf_counter() - started

    meta = {
        "chunks": len(chunks),
        "documents": result.documents,
        "duplicates_removed": len(result.duplicates),
        "embedding_model": embedder.name,
        "embedded": len(todo),
        "corpus_fingerprint": sha256("".join(c.chunk_id for c in chunks))[:16],
        "lexical_build_seconds": round(lexical_seconds, 3),
        "dense_build_seconds": round(dense_seconds, 3),
        "lexical_bytes": (staging / "lexical.sqlite").stat().st_size,
        "vector_bytes": (staging / "vectors.npy").stat().st_size,
        "chunk_bytes": (staging / "chunks.jsonl").stat().st_size,
        "change": diff_chunks(previous, chunks),
    }
    (staging / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    shutil.rmtree(directory, ignore_errors=True)
    staging.rename(directory)
    return meta


@dataclass
class VersionIndex:
    version: str
    chunks: list[Chunk]
    vectors: np.ndarray
    connection: sqlite3.Connection
    meta: dict

    @classmethod
    def load(cls, directory: Path, version: str) -> VersionIndex:
        if not (directory / "meta.json").is_file():
            raise FileNotFoundError(
                f"no index for version {version} at {directory}; run scripts/build_index.py"
            )
        chunks = load_chunks(directory / "chunks.jsonl")
        vectors = np.load(directory / "vectors.npy", allow_pickle=False)
        meta = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
        if len(chunks) != len(vectors) or any(c.version != version for c in chunks):
            raise ValueError(f"index at {directory} is inconsistent; rebuild it")
        uri = (directory / "lexical.sqlite").resolve().as_uri() + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True, check_same_thread=False)
        return cls(version, chunks, vectors, connection, meta)

    def close(self) -> None:
        self.connection.close()

    def lexical(self, query: str, limit: int) -> list[tuple[int, float]]:
        terms = list(dict.fromkeys(t for t in tokens(query) if t not in STOPWORDS))
        if not terms:
            return []
        # Terms are [a-z0-9_] only and quoted, so FTS5 query syntax cannot be injected.
        expression = " OR ".join(f'"{t}"' for t in terms[:64])
        rows = self.connection.execute(
            "SELECT rowid, bm25(fts, 3.0, 1.0, 0.5) FROM fts WHERE fts MATCH ? "
            "ORDER BY 2, rowid LIMIT ?",
            (expression, limit),
        ).fetchall()
        return [(row, -score) for row, score in rows]

    def dense(self, query_vector: np.ndarray, limit: int) -> list[tuple[int, float]]:
        scores = self.vectors @ query_vector
        order = np.argsort(-scores, kind="stable")[:limit]
        return [(int(i), float(scores[i])) for i in order]

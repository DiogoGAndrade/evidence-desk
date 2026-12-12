"""Read pinned sources and produce the chunk records for one documentation version."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from evidence_desk import rst
from evidence_desk.chunking import Chunk, chunk_document


class CorpusError(RuntimeError):
    """A configured source is missing or unreadable."""


@dataclass
class IngestResult:
    chunks: list[Chunk]
    documents: int
    duplicates: dict[str, str] = field(default_factory=dict)  # dropped id -> kept id


def ingest(
    raw_dir: Path, version: str, documents: list[str], strategy: str = "section"
) -> IngestResult:
    chunks: list[Chunk] = []
    seen: dict[str, str] = {}
    duplicates: dict[str, str] = {}
    unique_documents = list(dict.fromkeys(documents))
    for document_id in unique_documents:
        path = raw_dir / version / "Doc" / f"{document_id}.rst"
        if not path.is_file():
            raise CorpusError(f"missing source for {document_id} ({version}): {path}")
        sections = rst.parse(path.read_text(encoding="utf-8"), document_id)
        for chunk in chunk_document(
            sections, version=version, document_id=document_id, strategy=strategy
        ):
            # Deduplicate only inside one version: versions must stay independent.
            if chunk.content_hash in seen:
                duplicates[chunk.chunk_id] = seen[chunk.content_hash]
                continue
            seen[chunk.content_hash] = chunk.chunk_id
            chunks.append(chunk)
    return IngestResult(chunks=chunks, documents=len(unique_documents), duplicates=duplicates)


def diff_chunks(previous: list[Chunk], current: list[Chunk]) -> dict[str, int]:
    before, after = {c.chunk_id for c in previous}, {c.chunk_id for c in current}
    return {
        "added": len(after - before),
        "removed": len(before - after),
        "unchanged": len(before & after),
    }

"""Turn parsed sections into traceable chunks with deterministic identifiers."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from dataclasses import asdict, dataclass

from evidence_desk.rst import Block, Section

TARGET_CHARS = 1200
MAX_CHARS = 1800
MIN_CHARS = 80
WINDOW_CHARS = 1200
WINDOW_OVERLAP = 200


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    version: str
    document_id: str
    section: tuple[str, ...]
    anchor: str
    source_url: str
    content: str
    content_hash: str
    strategy: str

    @property
    def title(self) -> str:
        return " > ".join(self.section)

    def to_dict(self) -> dict:
        return {**asdict(self), "section": list(self.section)}

    @classmethod
    def from_dict(cls, data: dict) -> Chunk:
        return cls(**{**data, "section": tuple(data["section"])})


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def source_url(version: str, document_id: str, anchor: str) -> str:
    base = f"https://docs.python.org/{version}/{document_id}.html"
    return f"{base}#{anchor}" if anchor else base


def render(block: Block) -> str:
    return f"```\n{block.text}\n```" if block.kind in ("code", "table") else block.text


def _split_lines(text: str, limit: int) -> Iterator[str]:
    """Split on line boundaries; a single enormous line is cut at ``limit``."""
    buffer = ""
    for line in text.split("\n"):
        while len(line) > limit:
            if buffer:
                yield buffer
                buffer = ""
            cut = line.rfind(" ", 0, limit)
            cut = cut if cut > limit // 2 else limit
            yield line[:cut]
            line = line[cut:].lstrip()
        if buffer and len(buffer) + len(line) + 1 > limit:
            yield buffer
            buffer = line
        else:
            buffer = f"{buffer}\n{line}" if buffer else line
    if buffer.strip():
        yield buffer


def _pieces(section: Section) -> Iterator[str]:
    for block in section.blocks:
        if len(block.text) <= MAX_CHARS:
            yield render(block)
        else:
            for part in _split_lines(block.text, MAX_CHARS - 10):
                yield render(Block(block.kind, part))


def _by_section(sections: list[Section]) -> Iterator[tuple[Section, str]]:
    pending: list[tuple[Section, str]] = []
    for section in sections:
        buffer = ""
        for piece in _pieces(section):
            if buffer and len(buffer) + len(piece) + 2 > TARGET_CHARS:
                pending.append((section, buffer))
                buffer = piece
            else:
                buffer = f"{buffer}\n\n{piece}" if buffer else piece
        if buffer:
            pending.append((section, buffer))
    # Fragments too small to be evidence on their own join the preceding chunk.
    merged: list[tuple[Section, str]] = []
    for section, text in pending:
        if merged and len(text) < MIN_CHARS and len(merged[-1][1]) + len(text) < MAX_CHARS:
            merged[-1] = (merged[-1][0], f"{merged[-1][1]}\n\n{text}")
        else:
            merged.append((section, text))
    yield from merged


def _by_window(sections: list[Section]) -> Iterator[tuple[Section, str]]:
    """Fixed-size windows over the flattened page, ignoring section boundaries."""
    spans: list[tuple[int, Section]] = []
    text = ""
    for section in sections:
        spans.append((len(text), section))
        body = "\n\n".join(render(b) for b in section.blocks)
        text += f"{section.path[-1]}\n\n{body}\n\n"
    start = 0
    while start < len(text):
        end = min(start + WINDOW_CHARS, len(text))
        if end < len(text):
            newline = text.rfind("\n", start + WINDOW_CHARS // 2, end)
            end = newline if newline > 0 else end
        piece = text[start:end].strip()
        if piece:
            midpoint = (start + end) // 2
            section = [s for offset, s in spans if offset <= midpoint][-1]
            yield section, piece
        if end >= len(text):
            break
        step = max(end - WINDOW_OVERLAP, start + 1)
        newline = text.find("\n", step, end)
        start = newline + 1 if newline > 0 else step


STRATEGIES = {"section": _by_section, "window": _by_window}


def chunk_document(
    sections: list[Section], *, version: str, document_id: str, strategy: str = "section"
) -> list[Chunk]:
    chunks = []
    ordinals: dict[tuple[str, ...], int] = {}
    for section, content in STRATEGIES[strategy](sections):
        path = tuple(section.path)
        ordinal = ordinals[path] = ordinals.get(path, 0) + 1
        digest = sha256(content)
        identity = "\x1f".join([strategy, version, document_id, *path, str(ordinal), digest])
        chunks.append(
            Chunk(
                chunk_id=sha256(identity)[:16],
                version=version,
                document_id=document_id,
                section=path,
                anchor=section.anchor,
                source_url=source_url(version, document_id, section.anchor),
                content=content,
                content_hash=digest,
                strategy=strategy,
            )
        )
    return chunks

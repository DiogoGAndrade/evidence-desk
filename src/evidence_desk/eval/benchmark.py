"""Benchmark loading, gold matching and freeze verification."""

from __future__ import annotations

import hashlib
import json
import re

from evidence_desk.chunking import Chunk
from evidence_desk.config import ROOT


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


SPLITS = ("dev", "test", "dev_refusals", "final2", "dev_premises", "final3")


def load(split: str) -> list[dict]:
    path = ROOT / "benchmarks" / f"{split}.jsonl"
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


def verify_frozen() -> None:
    record = json.loads((ROOT / "benchmarks" / "FROZEN.json").read_text(encoding="utf-8"))
    for name, digest in record.items():
        actual = hashlib.sha256((ROOT / "benchmarks" / name).read_bytes()).hexdigest()
        if actual != digest:
            raise RuntimeError(f"benchmarks/{name} changed after it was frozen")


def matches(chunk: Chunk, gold: dict, version: str) -> bool:
    """A chunk is relevant when it is the gold document, version and passage."""
    return (
        chunk.version == version
        and chunk.document_id == gold["doc"]
        and normalise(gold["quote"]) in normalise(chunk.content)
    )


def validate(items: list[dict], chunks: list[Chunk], versions) -> list[str]:
    errors = []
    seen_ids: set[str] = set()
    seen_questions: dict[str, str] = {}
    documents: dict[str, set[str]] = {}
    for item in items:
        key = f"{item['version']}:{normalise(item['question'])}"
        if item["id"] in seen_ids:
            errors.append(f"{item['id']}: duplicate id")
        if key in seen_questions:
            errors.append(f"{item['id']}: duplicates {seen_questions[key]}")
        seen_ids.add(item["id"])
        seen_questions[key] = item["id"]
        if item["version"] not in versions:
            errors.append(f"{item['id']}: unknown version")
        if item["answerable"] and not (item["gold"] and item["facts"]):
            errors.append(f"{item['id']}: answerable without gold or facts")
        for gold in item["gold"]:
            documents.setdefault(item["split"], set()).add(gold["doc"])
            if not any(matches(c, gold, item["version"]) for c in chunks):
                errors.append(f"{item['id']}: quote not found in {gold['doc']}: {gold['quote']}")
        for requirement in item["facts"]:
            for pattern in requirement:
                re.compile(pattern)
    # Each tuning split and the split that reports on it must not share gold documents.
    for tuning, reporting in (
        ("dev", "test"),
        ("dev_refusals", "final2"),
        ("dev_premises", "final3"),
    ):
        shared = documents.get(tuning, set()) & documents.get(reporting, set())
        if shared:
            errors.append(f"documents shared by {tuning} and {reporting}: {sorted(shared)}")
    return errors

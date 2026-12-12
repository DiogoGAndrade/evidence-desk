"""Decide, before any generation, whether the retrieved evidence is sufficient."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from evidence_desk.retrieval import Hit
from evidence_desk.text import content_terms, stem, tokens

# Dotted names, snake_case names and calls are treated as exact identifiers.
IDENTIFIER = re.compile(
    r"(?<![\w.])("
    r"[A-Za-z_]\w+(?:\.[A-Za-z_]\w+)+"
    r"|[A-Za-z]+_\w+"
    r"|_\w{2,}"
    r"|[A-Za-z_]\w+(?=\(\))"
    r")"
)
MENTIONED_VERSION = re.compile(r"(?<![\w.])(?:python\s*)?([23]\.\d{1,2})(?:\.\d+)?(?![\w])", re.I)


def identifiers(question: str) -> list[str]:
    return list(dict.fromkeys(IDENTIFIER.findall(question)))


def mentioned_versions(question: str) -> list[str]:
    return list(dict.fromkeys(MENTIONED_VERSION.findall(question)))


def _is_known(name: str, corpus_text: str, pages: dict[str, str]) -> bool:
    """Whole name in the text, or a signature of its last part on that module's own page.

    Reference pages show `heapify(x)` under the heapq heading, so `heapq.heapify` never
    appears as written.
    """
    if re.search(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9_])", corpus_text, re.I):
        return True
    first, _, rest = name.partition(".")
    page, last = pages.get(first.lower()), rest.rpartition(".")[2] or rest
    if not page or not last:
        return False
    signature = (
        rf"(?m)^[ \t]*(?:(?:class|classmethod|staticmethod|async|exception)[ \t]+)*"
        rf"(?:[\w.]+\.)?{re.escape(last)}\("
    )
    return re.search(signature, page) is not None


def unknown_identifiers(
    question: str, corpus_text: str, pages: dict[str, str] | None = None
) -> list[str]:
    """Identifiers in the question that appear nowhere in this version's corpus.

    `pages` maps a module name to the text of its page.
    """
    return [name for name in identifiers(question) if not _is_known(name, corpus_text, pages or {})]


# "the P parameter of F", "F's P option" and "P=value ... in F": claims that F takes a parameter P.
_NAME = r"[`'\"]?(?P<p>[A-Za-z_]\w*)[`'\"]?"
_FUNCTION = r"(?:the\s+)?[`'\"]?(?P<f>[A-Za-z_][\w.]*[A-Za-z_\d])"
_KIND = r"(?:parameter|argument|option|keyword(?:\s+argument)?|kwarg|flag)"
PARAMETER_CLAIMS = [
    re.compile(rf"(?:the\s+)?{_NAME}\s+{_KIND}\s+(?:of|for|to|in|on)\s+{_FUNCTION}", re.I),
    re.compile(rf"{_FUNCTION}'s\s+{_NAME}\s+{_KIND}", re.I),
    re.compile(rf"{_KIND}\s+{_NAME}\s+(?:of|for|to|in|on)\s+{_FUNCTION}", re.I),
    re.compile(
        rf"\b(?P<p>[A-Za-z_]\w*)=\w+\s+(?:do|does|mean|means|change|changes)\b.*?"
        rf"\b(?:with|in|for|of|on)\s+{_FUNCTION}",
        re.I,
    ),
]
# Words that describe a parameter rather than name it ("the first argument of re.sub").
NOT_NAMES = frozenset(
    [
        "a",
        "an",
        "the",
        "this",
        "that",
        "first",
        "second",
        "third",
        "fourth",
        "last",
        "next",
        "previous",
        "only",
        "same",
        "other",
        "optional",
        "required",
        "positional",
        "mandatory",
        "default",
        "extra",
        "additional",
        "following",
        "given",
        "main",
        "new",
        "old",
        "boolean",
        "keyword",
        "command",
        "line",
        "which",
        "what",
        "each",
        "every",
        "any",
        "another",
        "one",
        "two",
    ]
)
ENVIRONMENT_VARIABLE = re.compile(r"environment\s+variables?", re.I)


def claimed_parameters(question: str) -> list[tuple[str, str]]:
    """(parameter, function) pairs the question takes for granted."""
    found: list[tuple[str, str]] = []
    for pattern in PARAMETER_CLAIMS:
        for match in pattern.finditer(question):
            name, function = match["p"], match["f"].strip(".")
            if (
                name.lower() in NOT_NAMES
                or not function.replace("_", "").replace(".", "").isalnum()
            ):
                continue
            if (name, function) not in found:
                found.append((name, function))
    return found


def mentions_name(text: str, name: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.I) is not None


def coverage(question: str, passages: Iterable[str]) -> float:
    """Fraction of the question's content words that occur in the passages."""
    wanted = {stem(t) for t in content_terms(question) if not t.isdigit()}
    if not wanted:
        return 1.0
    present = {stem(t) for passage in passages for t in tokens(passage)}
    return len(wanted & present) / len(wanted)


@dataclass(frozen=True)
class Thresholds:
    min_dense: float = 0.0
    min_coverage: float = 0.0
    min_rerank: float = -100.0


def evidence_signals(
    question: str, hits: list[Hit], max_dense: float | None, rerank_scores: list[float]
) -> dict[str, float | None]:
    texts = (f"{h.chunk.title} {h.chunk.content}" for h in hits)
    return {
        "max_dense": max_dense,
        "coverage": round(coverage(question, texts), 4),
        "max_rerank": max(rerank_scores) if rerank_scores else None,
    }


def weak_evidence(signals: dict, thresholds: Thresholds) -> list[str]:
    reasons = []
    if signals["max_dense"] is not None and signals["max_dense"] < thresholds.min_dense:
        reasons.append("low semantic similarity")
    if signals["coverage"] < thresholds.min_coverage:
        reasons.append("few of the question's terms appear in the passages")
    if signals["max_rerank"] is not None and signals["max_rerank"] < thresholds.min_rerank:
        reasons.append("no passage was judged to address the question")
    return reasons

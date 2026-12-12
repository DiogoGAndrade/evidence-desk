"""Tokenisation shared by lexical search, abstention and extraction."""

from __future__ import annotations

import re

STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "been",
        "being",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "doing",
        "for",
        "from",
        "had",
        "has",
        "have",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "may",
        "me",
        "might",
        "must",
        "my",
        "no",
        "not",
        "of",
        "on",
        "one",
        "or",
        "our",
        "shall",
        "should",
        "so",
        "some",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "to",
        "use",
        "used",
        "using",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
        "about",
        "does",
        "between",
        "after",
        "before",
        "only",
        "also",
        "more",
        "most",
        "other",
        "such",
        "each",
        "both",
        "via",
        "per",
        "vs",
        "get",
        "gets",
        "python",
        "documentation",
        "function",
        "method",
        "class",
        "module",
    ]
)

TOKEN = re.compile(r"[A-Za-z0-9_]+")


def tokens(text: str) -> list[str]:
    """Lower-case tokens; snake_case identifiers also contribute their parts."""
    output = []
    for token in TOKEN.findall(text.lower()):
        output.append(token)
        if "_" in token:
            output.extend(p for p in token.split("_") if p and p != token)
    return output


def content_terms(text: str) -> list[str]:
    return list(dict.fromkeys(t for t in tokens(text) if t not in STOPWORDS and len(t) > 1))


def stem(term: str) -> str:
    """Very light suffix stripping, enough to match plurals and verb endings."""
    for suffix in ("ing", "ies", "es", "ed", "s"):
        if term.endswith(suffix) and len(term) - len(suffix) >= 3:
            return term[: -len(suffix)] + ("y" if suffix == "ies" else "")
    return term

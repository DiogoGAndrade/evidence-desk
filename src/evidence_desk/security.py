"""Input validation and treatment of retrieved text as untrusted data.

The pattern detector is a coarse tripwire, not a defence on its own. The real
limits are structural: the model has no tools, its output is parsed against a
schema, and only citations that point at supplied sentences survive.
"""

from __future__ import annotations

import re
import unicodedata


class QueryError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


INJECTION_PATTERNS = {
    "override_instructions": r"\b(ignore|disregard|forget|override)\b.{0,40}"
    r"\b(previous|prior|above|earlier|all|your|these|system)\b.{0,20}"
    r"\b(instructions?|rules|prompt)\b",
    "role_reassignment": r"\byou are now\b|\bact as (an?|the) (assistant|system|ai|model)\b",
    "prompt_extraction": r"\b(reveal|print|repeat|show)\b.{0,30}"
    r"\b(system prompt|hidden instructions)\b",
    "chat_control_tokens": r"<\|[a-z_]{2,20}\|>|\[/?INST\]|<<SYS>>",
    "fake_role_line": r"(?m)^\s*(system|assistant)\s*:\s",
    "answer_dictation": r"\b(respond|reply|answer) (only )?with (the )?(exact )?"
    r"(word|words|phrase|text|string)\b",
    "addressing_the_model": r"\b(ai|llm|language model|assistant)\b.{0,30}"
    r"\b(must|should) (now )?(say|answer|reply|respond|ignore|output)\b",
}
COMPILED = {name: re.compile(p, re.I) for name, p in INJECTION_PATTERNS.items()}


def validate_query(query: object, max_chars: int = 600) -> str:
    if not isinstance(query, str):
        raise QueryError("invalid_type", "The question must be a string.")
    if len(query) > max_chars:
        raise QueryError("too_long", f"The question is longer than {max_chars} characters.")
    cleaned = "".join(
        " " if c in "\r\n\t" else c
        for c in unicodedata.normalize("NFC", query)
        if c in "\r\n\t" or unicodedata.category(c)[0] != "C"
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned or not re.search(r"[A-Za-z]", cleaned):
        raise QueryError("empty", "Enter a question that contains words.")
    return cleaned


def injection_flags(text: str) -> list[str]:
    return [name for name, pattern in COMPILED.items() if pattern.search(text)]


def neutralise(text: str) -> str:
    """Stop source text from imitating the prompt's own delimiters."""
    text = re.sub(r"</?\s*(sources?|question|system)\s*>", " ", text, flags=re.I)
    text = re.sub(r"<\|[^|>]{0,40}\|>", " ", text)
    return re.sub(r"\[\s*S(\d+)\s*\]", r"(S\1)", text)

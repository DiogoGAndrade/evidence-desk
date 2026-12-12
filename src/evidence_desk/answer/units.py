"""Split a passage into citable units: prose sentences and whole code blocks."""

from __future__ import annotations

import re
from dataclasses import dataclass

FENCE = re.compile(r"```\n(.*?)\n```", re.S)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z`\"(])")
MAX_UNIT_CHARS = 600


@dataclass(frozen=True)
class Unit:
    kind: str  # "text" | "code"
    text: str  # verbatim substring of the passage


def _sentences(prose: str) -> list[Unit]:
    units = []
    for paragraph in prose.split("\n\n"):
        for sentence in SENTENCE_END.split(paragraph.strip()):
            sentence = sentence.strip()
            if len(sentence) > 15 and not sentence.endswith(":"):
                units.append(Unit("text", sentence[:MAX_UNIT_CHARS]))
    return units


def split_units(content: str) -> list[Unit]:
    units: list[Unit] = []
    position = 0
    for match in FENCE.finditer(content):
        units += _sentences(content[position : match.start()])
        units.append(Unit("code", match.group(1)[:MAX_UNIT_CHARS]))
        position = match.end()
    return units + _sentences(content[position:])

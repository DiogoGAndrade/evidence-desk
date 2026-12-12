"""One JSON line of non-sensitive metadata per request."""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import UTC, datetime
from pathlib import Path

_LOCK = threading.Lock()


class RequestLog:
    def __init__(self, path: Path | None, log_query_text: bool = False) -> None:
        self.path = path
        self.log_query_text = log_query_text

    def write(self, question: str, record: dict) -> None:
        if self.path is None:
            return
        entry = {"timestamp": datetime.now(UTC).isoformat(timespec="seconds"), **record}
        if self.log_query_text:
            entry["question"] = question
        else:
            entry["question_sha256"] = hashlib.sha256(question.encode()).hexdigest()[:16]
            entry["question_chars"] = len(question)
        with _LOCK:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry) + "\n")

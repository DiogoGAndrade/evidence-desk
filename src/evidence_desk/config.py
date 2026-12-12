"""Project paths and settings."""

from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(os.environ.get("EVIDENCE_DESK_ROOT", Path(__file__).resolve().parents[2]))
RAW_DIR = ROOT / "data" / "raw"
INDEX_DIR = ROOT / "artifacts" / "index"
MODEL_DIR = ROOT / "models"


def load_settings(path: Path | None = None) -> dict[str, Any]:
    path = path or ROOT / "configs" / "default.toml"
    return tomllib.loads(path.read_text(encoding="utf-8"))


def load_corpus_config(path: Path | None = None) -> dict[str, Any]:
    path = path or ROOT / "configs" / "corpus.json"
    return json.loads(path.read_text(encoding="utf-8"))

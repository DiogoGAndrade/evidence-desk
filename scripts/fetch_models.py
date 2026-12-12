"""Download the two small ONNX models at pinned revisions and fingerprint them."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import date
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

from huggingface_hub import hf_hub_download  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MODELS = {
    "bge-small-en-v1.5": {
        "repo": "BAAI/bge-small-en-v1.5",
        "revision": "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
        "licence": "MIT",
        "files": ["onnx/model.onnx", "tokenizer.json"],
    },
    "ms-marco-MiniLM-L6-v2": {
        "repo": "cross-encoder/ms-marco-MiniLM-L6-v2",
        "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a",
        "licence": "Apache-2.0",
        "files": ["onnx/model_quint8_avx2.onnx", "tokenizer.json"],
    },
}


def main() -> None:
    manifest = ROOT / "data" / "models_manifest.json"
    records = []
    for name, spec in MODELS.items():
        for filename in spec["files"]:
            path = Path(
                hf_hub_download(
                    spec["repo"],
                    filename,
                    revision=spec["revision"],
                    local_dir=ROOT / "models" / name,
                )
            )
            records.append(
                {
                    "model": spec["repo"],
                    "revision": spec["revision"],
                    "licence": spec["licence"],
                    "file": filename,
                    "bytes": path.stat().st_size,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "retrieved": date.today().isoformat(),
                }
            )
            print(name, filename, path.stat().st_size)
    manifest.write_text(json.dumps(records, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()

"""Check every gold quote against the corpus and (optionally) freeze the benchmark.

No retrieval or generation code is involved: judgments are verified against the
parsed source text only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys

from evidence_desk.config import RAW_DIR, ROOT, load_corpus_config
from evidence_desk.eval.benchmark import SPLITS, load, normalise, validate
from evidence_desk.ingest import ingest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--freeze", action="store_true", help="write benchmarks/FROZEN.json")
    args = parser.parse_args()
    corpus = load_corpus_config()
    items = [item for split in SPLITS for item in load(split)]
    errors = []
    for strategy in ("section", "window"):
        chunks = [
            chunk
            for version in corpus["versions"]
            for chunk in ingest(RAW_DIR, version, corpus["documents"], strategy).chunks
        ]
        errors += [f"[{strategy}] {e}" for e in validate(items, chunks, corpus["versions"])]
    for error in errors:
        print(error)
    print(
        f"{len(items)} questions, {len({normalise(i['question']) + i['version'] for i in items})}"
        f" unique, {len(errors)} errors"
    )
    if errors:
        return 1
    if args.freeze:
        record = {
            name: hashlib.sha256((ROOT / "benchmarks" / name).read_bytes()).hexdigest()
            for name in (f"{split}.jsonl" for split in SPLITS)
        }
        (ROOT / "benchmarks" / "FROZEN.json").write_text(
            json.dumps(record, indent=1) + "\n", encoding="utf-8", newline="\n"
        )
        print("frozen")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Download the pinned documentation sources and record their provenance.

Files come from raw.githubusercontent.com at a fixed commit. Re-running verifies
the existing files against the manifest instead of silently replacing them.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
MANIFEST = ROOT / "data" / "manifest.json"


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "evidence-desk-corpus/0.1"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def main() -> int:
    config = json.loads((ROOT / "configs" / "corpus.json").read_text(encoding="utf-8"))
    old = {}
    if MANIFEST.exists():
        old = {e["path"]: e for e in json.loads(MANIFEST.read_text(encoding="utf-8"))["files"]}
    entries, missing = [], []
    for version, pin in config["versions"].items():
        paths = [f"Doc/{name}.rst" for name in config["documents"]] + config["licence_files"]
        for path in paths:
            relative = f"{version}/{path}"
            target = RAW / relative
            url = f"https://raw.githubusercontent.com/python/cpython/{pin['commit']}/{path}"
            if target.exists():
                data = target.read_bytes()
                retrieved = old.get(relative, {}).get("retrieved", date.today().isoformat())
            else:
                try:
                    data = fetch(url)
                except Exception as exc:  # record, do not guess a substitute
                    missing.append(f"{relative}: {exc}")
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                retrieved = date.today().isoformat()
                time.sleep(0.2)
            digest = hashlib.sha256(data).hexdigest()
            if relative in old and old[relative]["sha256"] != digest:
                print(f"FINGERPRINT MISMATCH: {relative}", file=sys.stderr)
                return 1
            entries.append(
                {
                    "path": relative,
                    "version": version,
                    "tag": pin["tag"],
                    "commit": pin["commit"],
                    "url": url,
                    "sha256": digest,
                    "bytes": len(data),
                    "retrieved": retrieved,
                    "licence": config["licence"],
                }
            )
    MANIFEST.write_text(
        json.dumps({"corpus": config["name"], "files": entries}, indent=1) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"{len(entries)} files recorded, {len(missing)} missing")
    for item in missing:
        print("  missing", item)
    return 0


if __name__ == "__main__":
    sys.exit(main())

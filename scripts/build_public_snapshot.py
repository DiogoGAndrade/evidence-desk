"""Copy an explicit allowlist of files into a clean directory for publication, then audit it.

Nothing is copied unless a pattern below names it. The audit looks for personal paths, contact
details, credentials and oversized files, and exits non-zero on a finding that is not waived.
"""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import stat
import sys
from pathlib import Path

from evidence_desk.config import ROOT

DEST = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist" / "public-snapshot"

ALLOW = [
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "README.md",
    "pyproject.toml",
    "requirements.lock",
    ".gitignore",
    ".gitattributes",
    ".github/workflows/ci.yml",
    "third_party/PYTHON-LICENSE.txt",
    "configs/*.toml",
    "configs/*.json",
    "src/evidence_desk/*.py",
    "src/evidence_desk/answer/*.py",
    "src/evidence_desk/eval/*.py",
    "tests/*.py",
    "scripts/*.py",
    "benchmarks/*.jsonl",
    "benchmarks/FROZEN.json",
    "data/manifest.json",
    "data/models_manifest.json",
    "docs/architecture.md",
    "docs/data_provenance.md",
    "docs/hosting.md",
    "docs/evaluation_protocol.md",
    "docs/security.md",
    "docs/images/*.png",
    "reports/*.md",
    "reports/*.json",
    "reports/answers/*",
    "site/index.html",
    "site/404.html",
    "site/styles.css",
    "site/app.js",
    "site/_headers",
    "site/data/*.json",
]

# Patterns that must not appear in any published file. (name, regex)
FORBIDDEN = [
    ("personal path", re.compile(r"[A-Za-z]:[\\/]+Users[\\/]|/Users/[a-z]|AppData|Desktop[\\/]")),
    # The published demo host name contains the account name by design; only that host is allowed.
    ("user name", re.compile(r"dcsga(?!ndrade\.workers\.dev)", re.I)),
    ("email address", re.compile(r"[\w.+-]+@(?!users\.noreply\.github\.com)[\w-]+\.[\w.-]+")),
    ("GitHub token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}")),
    ("cloud key", re.compile(r"AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|sk-[A-Za-z0-9]{32,}")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("assistant working files", re.compile(r"SESSION_HANDOFF|CLAUDE\.md|\.claude[\\/]")),
]
MAX_BYTES = 1_500_000
# The audit's own patterns would match themselves, so this file is not scanned.
SELF = "scripts/build_public_snapshot.py"
# Example paths quoted from the Python documentation (shutil.make_archive, pathlib.splitroot).
WAIVED = {("site/data/recorded.json", "C:/Users/"), ("site/data/recorded.json", "/Users/t")}


def _writable_then_retry(function, path, _info) -> None:
    """Git stores objects read-only; on Windows that blocks deleting a previous snapshot."""
    os.chmod(path, stat.S_IWRITE)
    function(path)


def listed() -> list:
    files = []
    for path in sorted(p for p in ROOT.rglob("*") if p.is_file()):
        relative = path.relative_to(ROOT).as_posix()
        if relative.startswith(("dist/", ".git/", ".venv/")) or "__pycache__" in relative:
            continue
        if any(fnmatch.fnmatchcase(relative, pattern) for pattern in ALLOW):
            files.append(path)
    return files


def main() -> int:
    if DEST.exists():
        shutil.rmtree(DEST, onerror=_writable_then_retry)  # this script's own output only
    files = listed()
    for path in files:
        target = DEST / path.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    print(f"copied {len(files)} files to {DEST}")

    problems = []
    for path in sorted(DEST.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(DEST).as_posix()
        if path.stat().st_size > MAX_BYTES:
            problems.append(f"{relative}: {path.stat().st_size:,} bytes")
        if path.suffix in {".png"} or relative == SELF:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for name, pattern in FORBIDDEN:
            for match in pattern.finditer(text):
                if (relative, match.group(0)) in WAIVED:
                    continue
                line = text.count("\n", 0, match.start()) + 1
                problems.append(f"{relative}:{line}: {name}: {match.group(0)[:60]!r}")
    for line in problems:
        print("FINDING", line)
    print(f"{len(problems)} findings")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

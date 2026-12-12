"""Regenerate the quoted-answer runs and compare them with the committed results.

Needs the corpus, indexes and the two ONNX retrieval models. It does not need Ollama or any
generative model, so only quoted-answer ("extractive") runs can be reproduced this way.
Local-model runs (`*_llm*`) are historical records and are not reproduced here.
Regenerated files are compared and then removed; the committed results are never replaced.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date

from evidence_desk.config import ROOT

ANSWERS = ROOT / "reports" / "answers"
PY = sys.executable

# committed run -> (split, flags that recreate its configuration)
RUNS = {
    "test_extractive": ("test", ["--previous-gate", "--no-premise-checks"]),
    "final2_extractive_previous_gate": ("final2", ["--previous-gate", "--no-premise-checks"]),
    "final2_extractive": ("final2", ["--no-premise-checks"]),
    "final3_extractive_previous_gate_no_premise_checks": (
        "final3",
        ["--previous-gate", "--no-premise-checks"],
    ),
    "final3_extractive_no_premise_checks": ("final3", ["--no-premise-checks"]),
    "final3_extractive": ("final3", []),
}
KEYS = ("correct_abstention", "incorrect_abstention", "all_facts_over_answerable")


def decisions(path) -> dict[str, tuple[bool, str | None]]:
    with path.open(encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle]
    return {r["id"]: (r["grade"]["abstained"], r["grade"]["code"]) for r in rows}


def main() -> int:
    report = {"date": date.today().isoformat(), "runs": {}}
    for name, (split, flags) in RUNS.items():
        # The tag the script appends for these flags is part of the committed names, so use a
        # distinct tag and compare by content.
        command = [PY, str(ROOT / "scripts" / "eval_answers.py"), split, "extractive", *flags]
        command += ["--tag", "_repro"]
        subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
        suffix = "".join(
            part
            for flag, part in (
                ("--previous-gate", "_previous_gate"),
                ("--no-premise-checks", "_no_premise_checks"),
            )
            if flag in flags
        )
        stem = f"{split}_extractive_repro{suffix}"
        new_summary = json.loads((ANSWERS / f"{stem}_summary.json").read_text(encoding="utf-8"))
        old_summary = json.loads((ANSWERS / f"{name}_summary.json").read_text(encoding="utf-8"))
        new, old = decisions(ANSWERS / f"{stem}.jsonl"), decisions(ANSWERS / f"{name}.jsonl")
        differing = sorted(i for i in old if old[i] != new.get(i))
        report["runs"][name] = {
            "counts_match": all(new_summary[k]["n"] == old_summary[k]["n"] for k in KEYS),
            "questions": len(old),
            "decisions_that_differ": differing,
        }
        for path in ANSWERS.glob(f"{stem}*"):
            path.unlink()
        print(name, report["runs"][name], flush=True)
    out = ROOT / "reports" / "reproduction_quoted.json"
    out.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0 if all(r["counts_match"] for r in report["runs"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())

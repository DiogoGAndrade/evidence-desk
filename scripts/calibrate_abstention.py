"""Choose the evidence gate on the tuning questions only (dev and dev_refusals).

Selection rule, fixed before the candidates were compared:

1. Score every candidate by leave-one-out balanced accuracy, refitting it without the
   held-out question, so a candidate is never judged on a question it was fitted to.
2. Take the highest score. Candidates within 0.02 of it count as tied, and the one with
   the fewest fitted parameters wins.

Neither test.jsonl nor final2.jsonl is read here.
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys

import numpy as np

from evidence_desk.answer.abstain import coverage
from evidence_desk.config import ROOT, load_settings
from evidence_desk.eval.benchmark import load, verify_frozen
from evidence_desk.service import Service

TUNING = ("dev", "dev_refusals")
GRID = {
    "dense": [0.0, 0.55, 0.6, 0.65, 0.7, 0.75],
    "coverage": [0.0, 0.2, 0.34, 0.5, 0.6, 0.67],
    "rerank": [-100.0, -8, -6, -5, -4, -3, -2, -1, 0, 1, 2, 3, 4],
}
PREVIOUS = {"dense": 0.7, "coverage": 0.6, "rerank": -100.0}
PENALTY = 1.0  # L2 weight of the logistic candidates, fixed rather than searched
TIE = 0.02


def collect() -> list[dict]:
    """Retrieval signals for each tuning question, with the gate itself switched off."""
    settings = load_settings()
    settings["abstention"] = {"min_dense": 0.0, "min_coverage": 0.0, "min_rerank": -100.0}
    settings["logging"]["enabled"] = False
    service = Service.from_disk(settings, with_llm=False)
    rows = []
    for split in TUNING:
        for q in load(split):
            response = service.answer(q["question"], q["version"], generation_mode="extractive")
            code = response["abstention"]["code"] if response["abstention"] else None
            row = {"id": q["id"], "answerable": q["answerable"], "category": q["category"]}
            # Unknown identifiers and versions are rule-based and need no fitting.
            if code in {"unknown_identifier", "unsupported_version"}:
                row["decided_by_rule"] = code
            else:
                version = response["versions"][0]
                result = service.retriever.search(
                    q["question"], version, settings["retrieval"]["mode"], 5
                )
                passages = [f"{h.chunk.title} {h.chunk.content}" for h in result.hits]
                row["dense"] = round(result.max_dense, 4)
                row["coverage"] = round(coverage(q["question"], passages), 4)
                row["rerank"] = round(max(h.rerank_score for h in result.hits), 4)
            rows.append(row)
    return rows


def balanced_accuracy(rows: list[dict], refused: list[bool]) -> tuple[float, int, int]:
    answered = sum(r["answerable"] and not no for r, no in zip(rows, refused, strict=True))
    rejected = sum((not r["answerable"]) and no for r, no in zip(rows, refused, strict=True))
    positives = sum(r["answerable"] for r in rows)
    score = (answered / positives + rejected / (len(rows) - positives)) / 2
    return score, answered, rejected


def fit_thresholds(names: tuple[str, ...]):
    """Candidate that refuses when any named signal is under its threshold."""

    def fit(rows: list[dict]):
        values = np.array([[r[n] for n in names] for r in rows])
        labels = np.array([r["answerable"] for r in rows])
        best = None
        for thresholds in itertools.product(*(GRID[n] for n in names)):
            refused = (values < np.array(thresholds)).any(axis=1)
            score = (np.mean(~refused[labels]) + np.mean(refused[~labels])) / 2
            # Ties go to the most permissive thresholds.
            key = (-round(float(score), 6), thresholds)
            if best is None or key < best:
                best = key
        chosen = dict(zip(names, best[1], strict=True))
        return chosen, lambda row: any(row[n] < t for n, t in chosen.items())

    return fit


def fit_logistic(names: tuple[str, ...]):
    """Candidate that weighs the signals together, with the two classes balanced."""

    def fit(rows: list[dict]):
        values = np.array([[r[n] for n in names] for r in rows], dtype=float)
        labels = np.array([r["answerable"] for r in rows], dtype=float)
        mean, scale = values.mean(axis=0), values.std(axis=0) + 1e-9
        design = np.hstack([np.ones((len(rows), 1)), (values - mean) / scale])
        sample = np.where(labels == 1, 0.5 / labels.sum(), 0.5 / (1 - labels).sum()) * len(rows)
        penalty = np.diag([0.0] + [PENALTY] * len(names))
        weights = np.zeros(design.shape[1])
        for _ in range(50):  # Newton's method; the problem is small and convex
            p = 1 / (1 + np.exp(-design @ weights))
            gradient = design.T @ (sample * (p - labels)) + penalty @ weights
            hessian = (design * (sample * p * (1 - p))[:, None]).T @ design + penalty
            weights -= np.linalg.solve(hessian + 1e-9 * np.eye(len(weights)), gradient)
        raw = weights[1:] / scale
        model = {
            "bias": round(float(weights[0] - raw @ mean), 4),
            "weights": {n: round(float(w), 4) for n, w in zip(names, raw, strict=True)},
        }

        def refuses(row: dict) -> bool:
            return model["bias"] + sum(w * row[n] for n, w in model["weights"].items()) < 0

        return model, refuses

    return fit


def previous_gate(rows: list[dict]):
    return PREVIOUS, lambda row: any(row[n] < t for n, t in PREVIOUS.items())


CANDIDATES = {  # name: (fitted parameters, fit)
    "previous_thresholds": (0, previous_gate),
    "rerank_threshold": (1, fit_thresholds(("rerank",))),
    "three_thresholds": (3, fit_thresholds(("dense", "coverage", "rerank"))),
    "logistic_three_signals": (4, fit_logistic(("dense", "coverage", "rerank"))),
}


def evaluate(rows: list[dict], fit) -> dict:
    gated = [r for r in rows if "decided_by_rule" not in r]
    held_out = []
    for row in rows:
        if "decided_by_rule" in row:
            held_out.append(True)
            continue
        _, refuses = fit([r for r in gated if r is not row])
        held_out.append(refuses(row))
    score, answered, rejected = balanced_accuracy(rows, held_out)
    model, _ = fit(gated)
    positives = sum(r["answerable"] for r in rows)
    return {
        "leave_one_out_balanced_accuracy": round(score, 4),
        "answerable_answered": f"{answered}/{positives}",
        "unanswerable_refused": f"{rejected}/{len(rows) - positives}",
        "fitted_on_all_tuning": model,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    verify_frozen()
    rows = collect()
    results = {
        name: {"parameters": parameters, **evaluate(rows, fit)}
        for name, (parameters, fit) in CANDIDATES.items()
    }
    top = max(r["leave_one_out_balanced_accuracy"] for r in results.values())
    tied = [n for n, r in results.items() if r["leave_one_out_balanced_accuracy"] >= top - TIE]
    chosen = min(
        tied,
        key=lambda n: (results[n]["parameters"], -results[n]["leave_one_out_balanced_accuracy"]),
    )
    record = {
        "splits": list(TUNING),
        "retrieval": load_settings()["retrieval"],
        "selection_rule": "highest leave-one-out balanced accuracy; within 0.02, fewest parameters",
        "chosen": chosen,
        "candidates": results,
        "signals": rows,
    }
    out = ROOT / "reports" / "abstention_calibration.json"
    out.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: v for k, v in record.items() if k != "signals"}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

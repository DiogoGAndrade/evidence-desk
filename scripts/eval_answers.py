"""Answer a benchmark split end to end and grade the answers mechanically.

Grading is deterministic: required-fact patterns, gold-passage citation, citation
integrity and abstention. None of it proves that a generated sentence is entailed
by its source. Per-question outputs are saved for manual review, and a run can be
resumed after an interruption.
"""

from __future__ import annotations

import argparse
import json
import re
import sys

import psutil

from evidence_desk.config import ROOT, load_settings
from evidence_desk.eval.benchmark import SPLITS, load, matches, verify_frozen
from evidence_desk.eval.metrics import mean, percentile, wilson_interval
from evidence_desk.service import Service

ATTEMPTS = 3
# The gate shipped with milestone 1, kept so before and after can be measured on one split.
PREVIOUS_GATE = {"min_dense": 0.7, "min_coverage": 0.6, "min_rerank": -100.0}


def grade(item: dict, response: dict, chunks: dict) -> dict:
    answer = " ".join(s["text"] for s in response["statements"])
    passages = {p["chunk_id"]: p["content"] for p in response["passages"]}
    citations = {c["number"]: c for c in response["citations"]}
    row = {
        "id": item["id"],
        "category": item["category"],
        "answerable": item["answerable"],
        "abstained": response["abstained"],
        "code": response["abstention"]["code"] if response["abstention"] else None,
        "seconds": response["timings"]["total"],
        "statements": len(response["statements"]),
        "statements_with_valid_citation": sum(
            bool(s["citations"])
            and all(
                n in citations
                and citations[n]["quote"] in passages.get(citations[n]["chunk_id"], "")
                for n in s["citations"]
            )
            for s in response["statements"]
        ),
        "statements_flagged": sum(bool(s["unsupported_terms"]) for s in response["statements"]),
        "wrong_version_citations": sum(
            c["version"] != item["version"] for c in response["citations"]
        ),
        "citations": len(response["citations"]),
    }
    if item["answerable"] and not response["abstained"]:
        met = [any(re.search(p, answer, re.I) for p in group) for group in item["facts"]]
        row["fact_coverage"] = sum(met) / len(met)
        cited = [chunks[c["chunk_id"]] for c in response["citations"]]
        row["gold_cited"] = any(
            matches(chunk, gold, item["version"]) for chunk in cited for gold in item["gold"]
        )
        row["gold_retrieved"] = any(
            matches(chunks[p], gold, item["version"]) for p in passages for gold in item["gold"]
        )
    return row


def rate(successes: int, total: int) -> dict:
    low, high = wilson_interval(successes, total)
    return {
        "n": successes,
        "of": total,
        "rate": round(successes / total, 4) if total else None,
        "ci95": [round(low, 3), round(high, 3)],
    }


def summarise(rows: list[dict]) -> dict:
    answerable = [r for r in rows if r["answerable"]]
    unanswerable = [r for r in rows if not r["answerable"]]
    answered = [r for r in answerable if not r["abstained"]]
    statements = sum(r["statements"] for r in rows)
    by_category = {}
    for name in sorted({r["category"] for r in rows}):
        group = [r for r in rows if r["category"] == name]
        by_category[name] = {
            "n": len(group),
            "abstained": sum(r["abstained"] for r in group),
            "all_facts": sum(r.get("fact_coverage") == 1 for r in group),
        }
    return {
        "questions": len(rows),
        "answerable": len(answerable),
        "unanswerable": len(unanswerable),
        "incorrect_abstention": rate(len(answerable) - len(answered), len(answerable)),
        "correct_abstention": rate(sum(r["abstained"] for r in unanswerable), len(unanswerable)),
        "fact_coverage_mean_when_answered": round(mean([r["fact_coverage"] for r in answered]), 4),
        "all_facts_over_answerable": rate(
            sum(r.get("fact_coverage") == 1 for r in answerable), len(answerable)
        ),
        "gold_passage_cited_when_answered": rate(
            sum(r["gold_cited"] for r in answered), len(answered)
        ),
        "statements": statements,
        "statements_with_valid_citation": sum(r["statements_with_valid_citation"] for r in rows),
        "statements_flagged_unsupported_terms": sum(r["statements_flagged"] for r in rows),
        "citations": sum(r["citations"] for r in rows),
        "wrong_version_citations": sum(r["wrong_version_citations"] for r in rows),
        "latency_s_mean": round(mean([r["seconds"] for r in rows]), 3),
        "latency_s_p95": round(percentile([r["seconds"] for r in rows], 95), 3),
        "by_category": by_category,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=SPLITS)
    parser.add_argument("mode", choices=["extractive", "llm"])
    parser.add_argument("--limit", type=int, help="only the first N questions (smoke runs)")
    parser.add_argument("--tag", default="", help="suffix for the output files")
    parser.add_argument("--previous-gate", action="store_true", help="use the milestone 1 gate")
    parser.add_argument("--no-premise-checks", action="store_true", help="skip premise checks")
    args = parser.parse_args()
    verify_frozen()
    settings = load_settings()
    if args.previous_gate:
        settings["abstention"] = dict(PREVIOUS_GATE)
        args.tag += "_previous_gate"
    if args.no_premise_checks:
        settings["checks"] = {"premises": False}
        args.tag += "_no_premise_checks"
    service = Service.from_disk(settings, with_llm=args.mode == "llm")
    chunks = {c.chunk_id: c for i in service.retriever.indexes.values() for c in i.chunks}
    directory = ROOT / "reports" / "answers"
    directory.mkdir(parents=True, exist_ok=True)
    name = f"{args.split}_{args.mode}{args.tag}"
    path = directory / f"{name}.jsonl"
    done = {}
    if args.mode == "llm" and path.exists():
        with path.open(encoding="utf-8") as handle:
            done = {
                r["id"]: r
                for r in map(json.loads, handle)
                # Resume only answers produced under the same gate and checks.
                if r.get("gate") == settings["abstention"]
                and r.get("checks") == settings.get("checks")
            }
    process = psutil.Process()
    items = load(args.split)[: args.limit]
    records = []
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for item in items:
            record = done.get(item["id"])
            if record is None:
                # A stalled local model is retried, and every retry is counted in the report.
                for attempt in range(1, ATTEMPTS + 1):
                    response = service.answer(
                        item["question"], item["version"], generation_mode=args.mode
                    )
                    if not (args.mode == "llm" and response["errors"]):
                        break
                    print(f"{item['id']} attempt {attempt} failed", flush=True)
                else:
                    raise RuntimeError(f"model failed on {item['id']}: {response['errors']}")
                passages = response.pop("passages")
                record = {
                    "id": item["id"],
                    "gate": settings["abstention"],
                    "checks": settings.get("checks"),
                    "attempts": attempt,
                    "grade": grade(item, {**response, "passages": passages}, chunks),
                    "retrieved": [p["chunk_id"] for p in passages],
                    "response": response,
                }
            records.append(record)
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            handle.flush()
            row = record["grade"]
            print(
                f"{row['id']} abstained={row['abstained']} facts={row.get('fact_coverage')} "
                f"{row['seconds']}s",
                flush=True,
            )
    summary = summarise([r["grade"] for r in records])
    summary["python_rss_mb_at_end"] = round(process.memory_info().rss / 1e6)
    summary["retrieval"] = settings["retrieval"]
    summary["abstention"] = settings["abstention"]
    if args.mode == "llm":
        models = [r["response"]["model"] for r in records if r["response"]["model"]]
        summary["model"] = models[0] if models else None
        tokens = [t for r in records for t in r["response"]["tokens"]]
        summary["prompt_tokens_total"] = sum(t["prompt_tokens"] or 0 for t in tokens)
        summary["output_tokens_total"] = sum(t["output_tokens"] or 0 for t in tokens)
        summary["model_retries"] = sum(r["attempts"] - 1 for r in records)
        checks = [r["response"]["citation_checks"] for r in records]
        for key in ("claims", "invalid_ids", "dropped_uncited"):
            summary[f"model_{key}"] = sum(c[key] for c in checks if c)
    (directory / f"{name}_summary.json").write_text(
        json.dumps(summary, indent=1) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

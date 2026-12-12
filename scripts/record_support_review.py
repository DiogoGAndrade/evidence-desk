"""AI-assistant reading of every local-model claim on the test split against its cited sentences.

supported: the cited sentences state the claim. partial: they state only part of it, or it
needs a loose inference. unsupported: they do not state it, whether or not it happens to be true.
Claims not listed below were judged supported. Reviewer: the AI assistant that built the system.
No human has validated these verdicts.
"""

import json
from pathlib import Path

UNSUPPORTED = {
    ("test-001", 1): "cited sentence says nothing about the fill value",
    ("test-002", 1): "citation covers ordering by count, not the order of ties",
    ("test-009", 1): "cited sentences do not mention stability",
    ("test-010", 1): "cited sentence does not mention ValueError",
    ("test-011", 2): "false: the reader takes an iterable of strings, not an object with write",
    ("test-021", 2): "citation does not mention __enter__ or __exit__",
    ("test-028", 3): "overgeneralises a narrower statement about unpreservable metadata",
    ("test-028", 4): "contradicts the cited sentence",
    ("test-032", 4): "citations do not mention the search step",
    ("test-037", 2): "cites only the signature",
    ("test-046", 1): "citation is about list.sort, not bisect",
    ("test-050", 1): "formula is not in the cited sentence",
    ("test-051", 1): "wrong value; cited sentences are unrelated",
    ("test-056", 1): "asserts an absence that no sentence states",
    ("test-058", 1): "invented author; cites only the class name",
    ("test-061", 1): "outside knowledge about Rust",
    ("test-063", 1): "outside knowledge about threading",
    ("test-064", 1): "outside knowledge about Django",
}
PARTIAL = {
    ("test-011", 1): "newline rule supported, Windows rationale is not",
    ("test-012", 1): "cited conditions imply it loosely",
    ("test-012", 2): "cited conditions imply it loosely",
    ("test-024", 1): "'without modifying it' is not in the cited sentence",
    ("test-031", 2): "'no specific order guarantee' is an inference",
    ("test-038", 1): "'custom object' is vague",
}

root = Path(__file__).resolve().parents[1] / "reports"
claims = []
with (root / "answers" / "test_llm.jsonl").open(encoding="utf-8") as handle:
    for record in map(json.loads, handle):
        for number, statement in enumerate(record["response"]["statements"], 1):
            key = (record["id"], number)
            verdict, note = "supported", ""
            for name, table in (("unsupported", UNSUPPORTED), ("partial", PARTIAL)):
                if key in table:
                    verdict, note = name, table[key]
            claims.append(
                {
                    "id": record["id"],
                    "claim": number,
                    "text": statement["text"],
                    "verdict": verdict,
                    "note": note,
                    "mechanically_flagged": bool(statement["unsupported_terms"]),
                    "answerable": record["grade"]["answerable"],
                }
            )
assert set(UNSUPPORTED) | set(PARTIAL) <= {(c["id"], c["claim"]) for c in claims}
counts = {
    v: sum(c["verdict"] == v for c in claims) for v in ("supported", "partial", "unsupported")
}
answerable = [c for c in claims if c["answerable"]]
summary = {
    "reviewer": "AI assistant (also the system's author); not human validated",
    "claims": len(claims),
    **counts,
    "unsupported_on_answerable_questions": sum(c["verdict"] == "unsupported" for c in answerable),
    "claims_on_answerable_questions": len(answerable),
    "mechanically_flagged": sum(c["mechanically_flagged"] for c in claims),
    "flagged_and_unsupported": sum(
        c["mechanically_flagged"] and c["verdict"] == "unsupported" for c in claims
    ),
}
(root / "llm_support_review.json").write_text(
    json.dumps({"summary": summary, "verdicts": claims}, indent=1) + "\n", encoding="utf-8"
)
print(json.dumps(summary, indent=1))

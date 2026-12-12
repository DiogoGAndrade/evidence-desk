"""The figures quoted in README.md and reports/EVALUATION.md match the committed summaries.

These read committed result files only. They do not run retrieval or any model.
"""

import json
from pathlib import Path

import pytest

ANSWERS = Path(__file__).resolve().parents[1] / "reports" / "answers"

# run -> (questions, correct refusals, answerable, incorrect refusals, all-facts answerable)
CLAIMED = {
    # Milestone 1 gate, split `test` (65 questions: 51 answerable, 14 unanswerable).
    "test_extractive": (65, 7, 51, 5, 40),
    "test_llm": (65, 8, 51, 5, 36),
    # Round 2, split `final2` (64 questions: 32 answerable, 32 unanswerable).
    "final2_extractive_previous_gate": (64, 19, 32, 5, 24),
    "final2_extractive": (64, 27, 32, 7, 22),
    "final2_llm_previous_gate": (64, 24, 32, 6, 21),
    "final2_llm": (64, 30, 32, 8, 19),
    # Round 3, split `final3` (53 questions: 23 answerable, 30 unanswerable). Quoted answers only.
    "final3_extractive_previous_gate_no_premise_checks": (53, 13, 23, 0, 22),
    "final3_extractive_no_premise_checks": (53, 21, 23, 2, 20),
    "final3_extractive": (53, 28, 23, 2, 20),
}


@pytest.mark.parametrize("run", sorted(CLAIMED))
def test_summary_matches_the_reported_figures(run):
    questions, refused, answerable, wrongly_refused, facts = CLAIMED[run]
    summary = json.loads((ANSWERS / f"{run}_summary.json").read_text(encoding="utf-8"))
    assert summary["questions"] == questions
    assert summary["correct_abstention"]["n"] == refused
    assert summary["incorrect_abstention"]["n"] == wrongly_refused
    assert summary["incorrect_abstention"]["of"] == summary["answerable"] == answerable
    assert summary["correct_abstention"]["of"] == summary["unanswerable"] == questions - answerable
    assert summary["all_facts_over_answerable"]["n"] == facts


def test_final3_was_never_run_with_the_local_model():
    assert not list(ANSWERS.glob("final3_llm*"))


def test_every_statement_has_a_valid_citation_and_none_cites_the_wrong_version():
    for path in ANSWERS.glob("*_summary.json"):
        summary = json.loads(path.read_text(encoding="utf-8"))
        assert summary["statements_with_valid_citation"] == summary["statements"], path.name
        assert summary["wrong_version_citations"] == 0, path.name


def test_the_readme_tables_use_the_committed_figures():
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    for run in CLAIMED:
        summary = json.loads((ANSWERS / f"{run}_summary.json").read_text(encoding="utf-8"))
        for key in ("correct_abstention", "incorrect_abstention"):
            figure = f"{summary[key]['n']}/{summary[key]['of']}"
            assert figure in readme, (run, key, figure)
        facts = f"{summary['all_facts_over_answerable']['n']}/{summary['answerable']}"
        assert facts in readme, (run, facts)


def test_frozen_benchmark_files_match_their_recorded_hashes():
    import hashlib

    benchmarks = Path(__file__).resolve().parents[1] / "benchmarks"
    frozen = json.loads((benchmarks / "FROZEN.json").read_text(encoding="utf-8"))
    assert len(frozen) == 6
    for name, digest in frozen.items():
        data = (benchmarks / name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(data).hexdigest() == digest, name

import json

import pytest

from conftest import make_service, write_corpus
from evidence_desk.answer.abstain import (
    Thresholds,
    identifiers,
    mentioned_versions,
    unknown_identifiers,
)
from evidence_desk.config import load_settings
from evidence_desk.eval.metrics import recall_at_k, reciprocal_rank, wilson_interval
from evidence_desk.retrieval import rrf


def test_rrf_rewards_agreement_between_rankings():
    assert [i for i, _ in rrf([[1, 2, 3], [2, 3, 4]])][:2] == [2, 3]


def test_metrics_count_each_gold_group_once():
    relevance = [set(), {0}, {0}, {1}]
    assert recall_at_k(relevance, 2, 3) == 0.5
    assert recall_at_k(relevance, 2, 4) == 1.0
    assert reciprocal_rank(relevance) == 0.5
    low, high = wilson_interval(10, 10)
    assert 0.7 < low < high <= 1.0


@pytest.mark.parametrize("mode", ["lexical", "dense", "hybrid"])
def test_every_mode_finds_the_passage_and_stays_in_its_version(service, mode):
    for version in ("3.11", "3.13"):
        run = service.retriever.search("paint the widget a colour", version, mode, 3)
        assert run.hits[0].chunk.anchor == "widgets.paint"
        assert {h.chunk.version for h in run.hits} == {version}


def test_lexical_query_syntax_cannot_be_injected(service):
    run = service.retriever.search('widget" OR NEAR( * ^ :', "3.13", "lexical", 3)
    assert run.hits


def test_extractive_answer_cites_verbatim_source_text(service):
    response = service.answer("What is the default speed of a widget?", "3.13")
    assert not response["abstained"]
    passages = {p["chunk_id"]: p["content"] for p in response["passages"]}
    for statement in response["statements"]:
        assert statement["origin"] == "source_quote"
        citation = response["citations"][statement["citations"][0] - 1]
        assert statement["text"] in passages[citation["chunk_id"]]
        assert citation["version"] == "3.13"
    assert any("9 turns per second" in s["text"] for s in response["statements"])


def test_repeated_sentences_are_quoted_once(tmp_path):
    page = "Echo\n====\n\nThe echo widget repeats every sound it hears.\n"
    twice = f"{page}\nSecond\n------\n\nThe echo widget repeats every sound it hears.\n"
    twice += "\nIt is quiet at night.\n"
    write_corpus(tmp_path / "raw", {"echo": twice})
    svc = make_service(tmp_path, documents=["library/echo"])
    response = svc.answer("What does the echo widget repeat?", "3.13")
    texts = [s["text"] for s in response["statements"]]
    assert len(texts) == len(set(texts))


def test_version_named_in_question_overrides_selection_visibly(service):
    response = service.answer("In Python 3.11, what is the default speed of a widget?", "3.13")
    assert response["versions"] == ["3.11"]
    assert response["notices"]
    assert any("5 turns per second" in s["text"] for s in response["statements"])


def test_conflicting_versions_are_reported(service):
    response = service.answer("What is the default speed of a widget?", "3.13")
    difference = response["version_differences"][0]
    assert difference["other_version"] == "3.11"
    assert any("5" in sentence for sentence in difference["only_there"])


def test_comparison_question_searches_both_versions(service):
    response = service.answer(
        "Compare the default widget speed in Python 3.11 and Python 3.13", "3.13"
    )
    assert response["versions"] == ["3.11", "3.13"]
    assert {c["version"] for c in response["citations"]} == {"3.11", "3.13"}


@pytest.mark.parametrize(
    ("question", "code"),
    [
        ("What is the default speed in Python 3.8?", "unsupported_version"),
        ("How do I call widgets.teleport on a widget?", "unknown_identifier"),
        ("Recommend a tomato soup recipe for dinner", "insufficient_evidence"),
    ],
)
def test_abstention_is_explained(service, question, code):
    response = service.answer(question, "3.13")
    assert response["abstained"]
    assert response["abstention"]["code"] == code
    assert response["abstention"]["explanation"]
    assert response["statements"] == []


def test_identifier_and_version_extraction():
    assert identifiers("Does functools.lru_cache beat spin() e.g. today?") == [
        "functools.lru_cache",
        "spin",
    ]
    assert mentioned_versions("Python 3.13.2 versus 3.11") == ["3.13", "3.11"]


def test_request_log_omits_question_text(service, tmp_path):
    from evidence_desk.observability import RequestLog

    service.log = RequestLog(tmp_path / "log.jsonl")
    service.answer("What is the default speed of a widget?", "3.13")
    entry = json.loads((tmp_path / "log.jsonl").read_text(encoding="utf-8"))
    assert "default speed" not in json.dumps(entry)
    assert entry["chunk_ids"] and entry["timings"]["total"] >= 0


class FixedReranker:
    def __init__(self, score: float) -> None:
        self.value = score

    def score(self, query, passages):
        return [self.value] * len(passages)


@pytest.mark.parametrize(("score", "refused"), [(2.9, True), (3.1, False)])
def test_shipped_gate_follows_the_reranker_score(service, score, refused):
    """On-topic passages are not enough: the reranker has to rate one of them highly."""
    service.retriever.reranker = FixedReranker(score)
    service.thresholds = Thresholds(**load_settings()["abstention"])
    response = service.answer("How do I spin a widget?", "3.13")
    assert response["abstained"] is refused
    if refused:
        assert "no passage was judged" in response["abstention"]["explanation"]


@pytest.mark.parametrize(
    ("question", "code"),
    [
        ("What does the volume parameter of widgets.spin do?", "unknown_parameter"),
        ("What does the colour option of widgets.spin do?", "unknown_parameter"),
        ("What is the speed argument of widgets.spin?", None),
        ("What is the first argument of widgets.spin?", None),
        ("What does the speed parameter of widgets.paint do?", "unknown_parameter"),
        ("Which environment variable sets the widget speed?", "no_environment_variable"),
    ],
)
def test_false_premises_about_parameters_are_refused(service, question, code):
    service.thresholds = Thresholds(0.0, 0.0, -100.0)
    response = service.answer(question, "3.13")
    refusal = response["abstention"]["code"] if response["abstention"] else None
    assert refusal == code


def test_a_named_parameter_is_looked_up_in_that_functions_entry_only(service):
    """`colour` is documented for paint but not for spin."""
    service.thresholds = Thresholds(0.0, 0.0, -100.0)
    assert not service.answer("What does the colour parameter of widgets.paint do?", "3.13")[
        "abstained"
    ]


def test_a_module_qualified_name_is_known_when_the_docs_show_it_unqualified():
    """`heapq.heapify` is documented as `heapify(x)` inside the heapq page."""
    page = "```\nheapify(x)\n```\n\nTransform list x into a heap."
    corpus = f"heapq module\n{page}\njson module"
    pages = {"heapq": page, "json": "```\ndumps(obj)\n```"}
    assert unknown_identifiers("What does heapq.heapify do?", corpus, pages) == []
    assert unknown_identifiers("What does heapq.heapspin do?", corpus, pages) == ["heapq.heapspin"]
    assert unknown_identifiers("What does json.heapify do?", corpus, pages) == ["json.heapify"]

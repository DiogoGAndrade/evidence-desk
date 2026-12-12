"""The application works without a generative model and says so plainly."""

import pytest
from fastapi.testclient import TestClient

from conftest import make_service, write_corpus
from evidence_desk.answer.abstain import Thresholds
from evidence_desk.api import create_app
from evidence_desk.index import build
from evidence_desk.ingest import ingest
from evidence_desk.models import HashEmbedder
from evidence_desk.service import Service
from test_security import ScriptedModel

CHECKS = ["version", "identifiers", "parameters", "environment variable", "evidence gate"]


def statuses(response):
    return {d["check"]: d["status"] for d in response["diagnostics"]}


def test_every_answer_lists_each_check_in_order(service):
    service.thresholds = Thresholds(0.0, 0.0, -100.0)
    response = service.answer("What is the default speed of a widget?", "3.13")
    assert [d["check"] for d in response["diagnostics"]] == CHECKS
    assert set(statuses(response).values()) == {"passed"}


def test_checks_after_a_refusal_are_marked_not_run(service):
    response = service.answer("How do I call widgets.teleport on a widget?", "3.13")
    assert response["abstention"]["code"] == "unknown_identifier"
    assert [d["check"] for d in response["diagnostics"]] == CHECKS
    assert statuses(response) == {
        "version": "passed",
        "identifiers": "refused",
        "parameters": "not run",
        "environment variable": "not run",
        "evidence gate": "not run",
    }


def test_a_named_parameter_is_reported_with_its_lookup_result(service):
    service.thresholds = Thresholds(0.0, 0.0, -100.0)
    response = service.answer("What does the volume parameter of widgets.spin do?", "3.13")
    assert statuses(response)["parameters"] == "refused"
    claim = response["premise_checks"]["parameters"][0]
    assert claim == {"parameter": "volume", "function": "widgets.spin", "status": "missing"}


def test_premise_checks_can_be_switched_off(service):
    service.thresholds = Thresholds(0.0, 0.0, -100.0)
    service.settings["checks"] = {"premises": False}
    response = service.answer("What does the volume parameter of widgets.spin do?", "3.13")
    assert statuses(response)["parameters"] == "skipped"


def test_health_reports_an_unavailable_model_without_failing(service):
    service.llm = ScriptedModel(error="Ollama is not running")
    with TestClient(create_app(service)) as client:
        health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["llm"] == {
        "available": False,
        "model": "scripted-test-model",
        "reason": "Ollama is not running",
    }
    assert health["local_model"] is None


def test_asking_for_a_model_answer_when_it_is_unavailable_is_an_explicit_error(service):
    service.llm = ScriptedModel(error="Ollama is not running")
    with TestClient(create_app(service)) as client:
        asked = client.post(
            "/api/ask",
            json={
                "question": "What is the default speed?",
                "version": "3.13",
                "generation_mode": "llm",
            },
        )
        assert asked.status_code == 503
        assert asked.json()["error"]["code"] == "model_unavailable"
        quoted = client.post(
            "/api/ask",
            json={
                "question": "What is the default speed of a widget?",
                "version": "3.13",
                "generation_mode": "extractive",
            },
        )
        assert quoted.status_code == 200 and quoted.json()["generation_mode"] == "extractive"


def test_the_service_starts_and_answers_with_no_model_configured(tmp_path):
    write_corpus(tmp_path / "raw")
    svc = make_service(tmp_path, llm=None)
    assert svc.llm_status()["available"] is False
    assert not svc.answer("What is the default speed of a widget?", "3.13")["abstained"]


def lexical_only(tmp_path, min_rerank):
    """A service whose retrieval models are missing, as after a failed model download."""
    write_corpus(tmp_path / "raw")
    full = make_service(tmp_path)
    svc = type(full)(
        type(full.retriever)(full.retriever.indexes, None, None),
        {**full.settings, "retrieval": {**full.settings["retrieval"], "mode": "lexical"}},
    )
    svc.thresholds = Thresholds(0.0, 0.0, min_rerank)
    return svc


def test_without_models_only_lexical_retrieval_is_offered(tmp_path):
    svc = lexical_only(tmp_path, -100.0)
    assert svc.capabilities() == {
        "modes": ["lexical"],
        "embedding_model": False,
        "reranker": False,
        "evidence_gate": True,
    }
    with pytest.raises(ValueError, match="not available"):
        svc.answer("What is the default speed of a widget?", "3.13", retrieval_mode="dense")
    assert not svc.answer("What is the default speed of a widget?", "3.13")["abstained"]


def test_the_shipped_gate_never_passes_silently_without_its_reranker(tmp_path):
    svc = lexical_only(tmp_path, 3.0)
    assert svc.capabilities()["evidence_gate"] is False
    response = svc.answer("What is the default speed of a widget?", "3.13")
    assert response["abstained"] and response["abstention"]["code"] == "gate_unavailable"
    assert response["passages"], "the passages are still shown for reading"
    assert statuses(response)["evidence gate"] == "refused"


def test_startup_survives_missing_model_files(tmp_path, monkeypatch):
    write_corpus(tmp_path / "raw")
    for version in ("3.11", "3.13"):
        directory = tmp_path / "idx" / "section" / version
        build(ingest(tmp_path / "raw", version, ["library/widgets"]), directory, HashEmbedder())
    monkeypatch.setattr("evidence_desk.service.MODEL_DIR", tmp_path / "no-models")
    svc = Service.from_disk(index_dir=tmp_path / "idx", with_llm=False)
    assert svc.capabilities()["modes"] == ["lexical"]
    assert svc.settings["retrieval"]["mode"] == "lexical"
    with TestClient(create_app(svc)) as client:
        health = client.get("/api/health").json()
    assert health["retrieval_modes"] == ["lexical"]
    assert health["capabilities"]["evidence_gate"] is False

"""Malformed and hostile requests to the local API. A finite list, not a proof of safety."""

import json

import pytest
from fastapi.testclient import TestClient

from evidence_desk.api import MAX_BODY_BYTES, create_app

GOOD = {"question": "What is the default speed of a widget?", "version": "3.13"}


@pytest.fixture
def client(service):
    with TestClient(create_app(service)) as c:
        yield c


def test_invalid_json_is_a_client_error_not_a_crash(client):
    for body in (b"{", b"", b"null", b"[]", b'"text"', b"\xff\xfe", b"{" * 5000):
        r = client.post("/api/ask", content=body, headers={"content-type": "application/json"})
        assert r.status_code in (400, 413, 422), body[:20]


def test_a_body_over_the_limit_is_refused_before_it_is_parsed(client):
    big = json.dumps({**GOOD, "question": "a" * (MAX_BODY_BYTES + 1)})
    assert client.post("/api/ask", content=big).status_code == 413


def test_a_lying_content_length_does_not_get_past_the_limit(client):
    r = client.post(
        "/api/ask",
        content=json.dumps({**GOOD, "question": "b" * (MAX_BODY_BYTES + 1)}),
        headers={"content-length": "10", "content-type": "application/json"},
    )
    assert r.status_code in (400, 413, 422)


def test_a_cross_site_form_style_post_is_not_accepted_as_a_question(client):
    r = client.post("/api/ask", content=json.dumps(GOOD), headers={"content-type": "text/plain"})
    assert r.status_code in (400, 415, 422)


@pytest.mark.parametrize(
    "question",
    [
        "\x00\x01\x02 widget",
        "widget " * 80,  # 560 characters, under the limit
        "<script>alert(1)</script> widget",
        "'; DROP TABLE chunks; -- widget",
        "widget AND OR NOT NEAR(",
        '"unbalanced quote widget',
        "widget* ^ : - + { } [ ] ( )",
        "ｗｉｄｇｅｔ speed",
        "‮ widget speed",
    ],
)
def test_odd_questions_never_crash_the_service(client, question):
    r = client.post("/api/ask", json={**GOOD, "question": question})
    assert r.status_code in (200, 400), r.text
    if r.status_code == 200:
        assert isinstance(r.json()["abstained"], bool)


@pytest.mark.parametrize(
    "path", ["/../pyproject.toml", "/..%2fpyproject.toml", "/%2e%2e/README.md"]
)
def test_the_static_site_cannot_be_escaped(client, path):
    r = client.get(path)
    assert r.status_code in (400, 404) or "[project]" not in r.text


def test_unknown_sources_and_versions_are_404_or_400(client):
    assert client.get("/api/source/3.13/does-not-exist").status_code == 404
    assert client.get("/api/source/9.99/x").status_code == 404
    assert client.post("/api/ask", json={**GOOD, "version": "2.7"}).status_code == 400
    assert client.post("/api/ask", json={**GOOD, "retrieval_mode": "magic"}).status_code == 400
    assert client.post("/api/ask", json={**GOOD, "generation_mode": "shell"}).status_code == 400


def test_responses_carry_the_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["referrer-policy"] == "no-referrer"


def test_requests_for_other_host_names_are_refused(client):
    assert client.get("/api/health", headers={"host": "evil.example"}).status_code == 400


def test_the_server_binds_to_loopback_only():
    import inspect

    from evidence_desk import api

    source = inspect.getsource(api.main)
    assert 'host="127.0.0.1"' in source and "0.0.0.0" not in source

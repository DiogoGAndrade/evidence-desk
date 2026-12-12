from conftest import WIDGETS, write_corpus
from evidence_desk import rst
from evidence_desk.chunking import MAX_CHARS, chunk_document
from evidence_desk.index import build, load_chunks
from evidence_desk.ingest import CorpusError, ingest
from evidence_desk.models import HashEmbedder

DOCS = ["library/widgets"]


def test_parser_keeps_hierarchy_anchors_code_and_version_notes():
    sections = rst.parse(WIDGETS, "library/widgets")
    by_anchor = {s.anchor: s for s in sections}
    assert by_anchor["widgets.spin"].path == [
        "widgets — Imaginary widget helpers",
        "widgets.spin",
    ]
    assert by_anchor["widgets.paint"].path[1] == "Colours"
    kinds = [(b.kind, b.text) for b in by_anchor["widgets.paint"].blocks]
    assert ("code", 'paint(spin(widget), "green")') in kinds
    assert any("Changed in version VERSION" in b.text for b in by_anchor["widgets.spin"].blocks)


def test_chunk_ids_are_deterministic_and_version_specific():
    sections = rst.parse(WIDGETS, "library/widgets")
    first = chunk_document(sections, version="3.11", document_id="library/widgets")
    again = chunk_document(sections, version="3.11", document_id="library/widgets")
    other = chunk_document(sections, version="3.13", document_id="library/widgets")
    assert [c.chunk_id for c in first] == [c.chunk_id for c in again]
    assert not {c.chunk_id for c in first} & {c.chunk_id for c in other}
    assert all(c.source_url.startswith("https://docs.python.org/3.11/") for c in first)


def test_oversized_code_is_split_within_the_limit():
    source = "Title\n=====\n\nExample::\n\n" + "\n".join(f"   line_{i} = {i}" for i in range(600))
    chunks = chunk_document(
        rst.parse(source, "library/big"), version="3.13", document_id="library/big"
    )
    assert len(chunks) > 1
    assert max(len(c.content) for c in chunks) <= MAX_CHARS + 20


def test_window_strategy_covers_the_document():
    sections = rst.parse(WIDGETS, "library/widgets")
    chunks = chunk_document(
        sections, version="3.13", document_id="library/widgets", strategy="window"
    )
    assert "Paint the widget" in " ".join(c.content for c in chunks)


def test_duplicate_documents_are_removed_within_a_version_only(tmp_path):
    write_corpus(tmp_path, {"widgets": WIDGETS, "copy": WIDGETS})
    result = ingest(tmp_path, "3.13", ["library/widgets", "library/copy", "library/widgets"])
    alone = ingest(tmp_path, "3.13", DOCS)
    assert result.documents == 2
    assert len(result.chunks) == len(alone.chunks)
    assert result.duplicates
    assert ingest(tmp_path, "3.11", DOCS).chunks


def test_rebuild_reports_changed_and_deleted_documents(tmp_path):
    write_corpus(tmp_path / "raw", {"widgets": WIDGETS, "extra": "Extra\n=====\n\nExtra text.\n"})
    target = tmp_path / "index"
    both = ["library/widgets", "library/extra"]
    first = build(ingest(tmp_path / "raw", "3.13", both), target, HashEmbedder())
    unchanged = build(ingest(tmp_path / "raw", "3.13", both), target, HashEmbedder())
    assert unchanged["change"] == {"added": 0, "removed": 0, "unchanged": first["chunks"]}

    path = tmp_path / "raw" / "3.13" / "Doc" / "library" / "widgets.rst"
    path.write_text(path.read_text(encoding="utf-8").replace("Paint the widget", "Dye it"), "utf-8")
    changed = build(ingest(tmp_path / "raw", "3.13", both), target, HashEmbedder())
    assert changed["change"]["added"] == 1 and changed["change"]["removed"] == 1

    deleted = build(ingest(tmp_path / "raw", "3.13", DOCS), target, HashEmbedder())
    assert deleted["change"]["removed"] == 1
    assert {c.document_id for c in load_chunks(target / "chunks.jsonl")} == {"library/widgets"}


def test_missing_source_is_an_error_not_a_silent_gap(tmp_path):
    write_corpus(tmp_path)
    try:
        ingest(tmp_path, "3.13", ["library/absent"])
    except CorpusError as exc:
        assert "library/absent" in str(exc)
    else:
        raise AssertionError("expected CorpusError")

"""
Regression tests for a round of fixes found by a dedicated security
audit and code review: path traversal on document upload/delete, an
infinite-loop risk in the chunker, a stale-category bug in upsert, and a
chunk-id collision risk in the DB-ingestion path. Each test is written to
fail against the pre-fix code, not just pass against the current one.
"""
import os

import pytest


# ---- path traversal ------------------------------------------------------


def test_safe_filename_rejects_traversal_attempts():
    from app.ingest_service import safe_filename

    for bad in ["../etc/passwd", "../../data/docassist.db", "a/../../b", "/etc/passwd", "..", "."]:
        with pytest.raises(ValueError):
            safe_filename(bad)


def test_safe_filename_accepts_ordinary_names():
    from app.ingest_service import safe_filename

    assert safe_filename("policy.md") == "policy.md"
    assert safe_filename("Rapport 2026.pdf") == "Rapport 2026.pdf"


def test_upload_rejects_path_traversal_filename(auth_client, temp_data_dir):
    """An authenticated user sending a crafted filename must not be able
    to write outside DOCS_DIR. Confirmed this test fails against the
    pre-fix code: it happily writes the file, 200s, and a file named
    "passwd" appears in the parent of docs_dir."""
    docs_dir = temp_data_dir["docs_dir"]
    outside_target = os.path.join(os.path.dirname(docs_dir), "escaped.txt")

    res = auth_client.post(
        "/documents/upload",
        files={"file": ("../escaped.txt", b"pwned", "text/plain")},
        data={"category": "Non classé"},
    )
    assert res.status_code == 400
    assert not os.path.exists(outside_target)


def test_delete_rejects_path_traversal_filename(auth_client):
    # A bare ".." or a path with an encoded slash never reaches our
    # handler at all -- the HTTP client/router resolves ".." client-side
    # and {filename} is a single path segment that can't contain an
    # (encoded) slash, so both 404 before our code runs. The case that
    # *does* reach our handler, and that safe_filename() must catch, is
    # a percent-encoded ".." with no slash involved.
    res = auth_client.delete("/documents/%2e%2e")
    assert res.status_code == 400

    res = auth_client.delete("/documents/..%2F..%2Fsomewhere")
    assert res.status_code == 404


# ---- chunker infinite-loop guard -----------------------------------------


def test_chunk_text_terminates_when_overlap_equals_chunk_size():
    """overlap == chunk_size used to leave `start` unchanged forever,
    hanging any ingest/upload request that hit this config. The fix
    clamps overlap below chunk_size, so `start` always advances by at
    least 1 and the loop is guaranteed to finish in at most len(text)
    iterations -- confirmed this test hangs indefinitely against the
    pre-fix code."""
    from app.documents import chunk_text

    text = "x" * 10_000
    chunks = chunk_text(text, chunk_size=1000, overlap=1000)
    assert 0 < len(chunks) <= len(text)


def test_chunk_text_terminates_when_overlap_exceeds_chunk_size():
    from app.documents import chunk_text

    text = "x" * 5_000
    chunks = chunk_text(text, chunk_size=500, overlap=5000)
    assert len(chunks) > 0


# ---- upsert_document keeps category/uploaded_at in sync ------------------


def test_upsert_document_updates_category_on_conflict(temp_data_dir):
    from app import db

    db.init_db()
    db.upsert_document("policy.md", 3, "RH")
    docs = db.list_documents()
    assert docs[0]["category"] == "RH"

    # Re-upserting the same filename under a new category must actually
    # change it, not silently keep the old one.
    db.upsert_document("policy.md", 5, "Finance")
    docs = db.list_documents()
    assert len(docs) == 1
    assert docs[0]["category"] == "Finance"
    assert docs[0]["chunk_count"] == 5


# ---- DB-ingestion chunk_index uniqueness ----------------------------------


def test_db_ingest_chunk_index_unique_even_with_many_pieces_per_row(monkeypatch, temp_data_dir):
    """Force every row to chunk into more than 100 pieces (the old
    `i * 100 + piece_idx` encoding's overflow point) and confirm two
    different rows never produce the same chunk_index, which previously
    caused one row's chunks to silently overwrite another's in Chroma.
    Patches db_ingest's own `chunk_text` reference directly rather than
    app.documents.CHUNK_SIZE -- CHUNK_SIZE is bound once as a default
    argument value at import time, so patching the module attribute
    afterward wouldn't actually change chunk_text's behavior (the same
    gotcha this project's conftest works around elsewhere)."""
    import app.db_ingest as db_ingest_module

    seen_indices = []

    class FakeChunk:
        def __init__(self, **kw):
            seen_indices.append(kw["chunk_index"])

    monkeypatch.setattr(db_ingest_module, "Chunk", FakeChunk)
    monkeypatch.setattr(db_ingest_module, "chunk_text", lambda text_repr: [f"piece{i}" for i in range(150)])
    monkeypatch.setattr(db_ingest_module, "row_to_text", lambda row: "irrelevant")
    monkeypatch.setattr(db_ingest_module, "_replace_existing_chunks", lambda *a, **kw: None)
    monkeypatch.setattr(db_ingest_module, "_add_chunks_to_collection", lambda *a, **kw: None)

    class FakeResult:
        def keys(self):
            return ["id"]

        def fetchall(self):
            return [(1,), (2,)]  # two rows -- enough to collide under the old encoding

    class FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, *_a, **_kw):
            return FakeResult()

    class FakeEngine:
        def connect(self):
            return FakeConn()

    monkeypatch.setattr(db_ingest_module, "_get_engine", lambda: FakeEngine())
    monkeypatch.setattr(
        db_ingest_module.db, "get_db_source", lambda sid: {"name": "src", "sql_query": "SELECT 1", "category": "DB"}
    )
    monkeypatch.setattr(db_ingest_module.db, "mark_db_source_synced", lambda *a, **kw: None)
    monkeypatch.setattr(db_ingest_module, "validate_select_only", lambda sql: sql)

    db_ingest_module.sync_db_source(1)

    assert len(seen_indices) == len(set(seen_indices)), "chunk_index collided across rows"
    assert len(seen_indices) > 100  # actually exercised the >100-pieces-per-row case

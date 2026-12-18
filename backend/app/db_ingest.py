"""
Mode A — snapshot ingestion: pull rows from a database you configure,
convert them into text, and index them exactly like a PDF. Same
retrieval, same citations, same prompt — this just adds a new source of
content, it doesn't change how questions get answered.

This is the safe, recommended way to make database content searchable.
For letting the model query a live database directly, see sql_agent.py —
a fundamentally different, higher-risk feature, kept deliberately separate.
"""
from __future__ import annotations

from sqlalchemy import create_engine, text

from app.config import DB_INGEST_URL
from app.documents import Chunk, chunk_text
from app.ingest_service import _add_chunks_to_collection
from app.sql_safety import validate_select_only
from app import db


def _get_engine():
    if not DB_INGEST_URL:
        raise RuntimeError(
            "DOCASSIST_DB_INGEST_URL is not set. Configure it in your .env to enable database ingestion."
        )
    return create_engine(DB_INGEST_URL)


def row_to_text(row: dict) -> str:
    """Turns one database row into a short, readable paragraph. Simple by
    design — "column: value" pairs read fine to both the embedding model
    and the LLM, and stay easy to reason about when something looks wrong."""
    parts = [f"{key}: {value}" for key, value in row.items() if value is not None]
    return "; ".join(parts)


def preview_source(sql_query: str, limit: int = 5) -> dict:
    """Runs the query with a small forced limit, for the admin to see what
    a source will actually produce before committing to indexing it."""
    validated = validate_select_only(sql_query)
    engine = _get_engine()
    with engine.connect() as conn:
        result = conn.execute(text(f"SELECT * FROM ({validated}) AS _preview LIMIT :lim"), {"lim": limit})
        columns = list(result.keys())
        rows = [dict(zip(columns, r)) for r in result.fetchall()]
    return {"columns": columns, "rows": rows}


def _replace_existing_chunks(synthetic_filename: str):
    from app.rag import get_collection

    collection = get_collection()
    existing = collection.get(where={"source": synthetic_filename})
    ids = existing.get("ids", [])
    if ids:
        collection.delete(ids=ids)
    return collection


def sync_db_source(source_id: int) -> dict:
    """Re-runs a configured source's query and reindexes its rows,
    replacing whatever was indexed for it before. Call this whenever the
    underlying data changes — there's no automatic polling, by design: an
    admin should know when a resync happens, not have it running silently
    on a timer against a production database."""
    source = db.get_db_source(source_id)
    if not source:
        raise ValueError(f"Source {source_id} introuvable.")

    validated = validate_select_only(source["sql_query"])
    engine = _get_engine()

    with engine.connect() as conn:
        result = conn.execute(text(validated))
        columns = list(result.keys())
        rows = [dict(zip(columns, r)) for r in result.fetchall()]

    synthetic_filename = f"db:{source['name']}"
    chunks: list[Chunk] = []
    # A running counter, not i*100+piece_idx: that encoding silently
    # assumed no single row would ever chunk into 100+ pieces. A row with
    # unusually long text would overflow into the next row's index range,
    # collide on the same Chroma id, and get overwritten -- quietly
    # dropping indexed rows with no error anywhere.
    next_chunk_index = 0
    for row in rows:
        text_repr = row_to_text(row)
        for piece in chunk_text(text_repr):
            chunks.append(Chunk(text=piece, source=synthetic_filename, page=None, chunk_index=next_chunk_index))
            next_chunk_index += 1

    _replace_existing_chunks(synthetic_filename)
    _add_chunks_to_collection(chunks, category=source["category"])

    db.mark_db_source_synced(source_id, len(rows))
    return {"name": source["name"], "rows_indexed": len(rows), "chunks_indexed": len(chunks)}


def remove_db_source(source_id: int) -> None:
    source = db.get_db_source(source_id)
    if not source:
        return
    synthetic_filename = f"db:{source['name']}"
    _replace_existing_chunks(synthetic_filename)
    db.delete_db_source(source_id)

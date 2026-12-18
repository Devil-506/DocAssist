"""
Ingestion logic shared between ingest.py (CLI, full reindex) and the
/documents/upload API endpoint (single new file, added incrementally).
One implementation means the two paths can't silently drift apart.
"""
from __future__ import annotations

import os

from app.config import DOCS_DIR
from app.documents import Chunk, load_and_chunk_all, load_and_chunk_file
from app.rag import embed, get_collection
from app import db


def safe_filename(filename: str) -> str:
    """Reject anything that isn't a bare filename. `filename` comes from
    the client (an upload's original name, or a URL path segment on
    DELETE) and must never be trusted in a raw os.path.join — a name like
    "../../etc/passwd" or "..%2f..%2fdata%2fdocassist.db" would otherwise
    let an authenticated user write or delete files anywhere the process
    can reach, not just inside DOCS_DIR. Returns the filename unchanged
    if it's safe; raises ValueError otherwise. Callers still join it onto
    DOCS_DIR themselves — this only vouches for the name, not the path."""
    if not filename or filename in (".", "..") or "\\" in filename or any(ord(c) < 32 for c in filename):
        raise ValueError(f"Nom de fichier invalide : {filename!r}")
    # os.path.basename strips any directory components a path separator
    # would introduce; if that changes the string, something was hidden
    # in there (a "/", a "\", a "..\" segment on Windows-style input, etc).
    if os.path.basename(filename) != filename:
        raise ValueError(f"Nom de fichier invalide : {filename!r}")
    return filename


def _add_chunks_to_collection(chunks: list[Chunk], category: str = "Non classé") -> None:
    collection = get_collection()
    batch_size = 32
    for start in range(0, len(chunks), batch_size):
        batch = chunks[start : start + batch_size]
        ids = [f"{c.source}::{c.chunk_index}" for c in batch]
        embeddings = [embed(c.text) for c in batch]
        documents = [c.text for c in batch]
        metadatas = [{"source": c.source, "page": c.page or 0, "category": category} for c in batch]
        collection.add(ids=ids, embeddings=embeddings, documents=documents, metadatas=metadatas)


def ingest_all(docs_dir: str = DOCS_DIR) -> dict:
    """Full rebuild: wipes the collection and every document row, then
    reindexes everything currently in docs_dir. Used by `python ingest.py`
    and the "Réindexer tout" button."""
    chunks = load_and_chunk_all(docs_dir)

    collection = get_collection()
    existing_ids = collection.get()["ids"]
    if existing_ids:
        collection.delete(ids=existing_ids)

    _add_chunks_to_collection(chunks)

    db.init_db()
    with db.get_conn() as conn:
        conn.execute("DELETE FROM documents")
    per_file: dict[str, int] = {}
    for c in chunks:
        per_file[c.source] = per_file.get(c.source, 0) + 1
    for filename, count in per_file.items():
        db.upsert_document(filename, count)

    return {"files_indexed": len(per_file), "chunks_indexed": len(chunks)}


def ingest_single_file(file_path: str, filename: str, category: str = "Non classé") -> dict:
    """Adds ONE new file to the existing index without touching anything
    else already indexed — this is what makes upload-from-the-UI cheap
    instead of re-embedding the whole corpus every time someone adds a
    document."""
    chunks = load_and_chunk_file(file_path, filename)
    if not chunks:
        raise ValueError(
            f"No text extracted from {filename}. If this is a scanned PDF, enable OCR "
            "(DOCASSIST_OCR_ENABLED=true, see the README) and upload it again."
        )

    _add_chunks_to_collection(chunks, category=category)

    db.init_db()
    db.upsert_document(filename, len(chunks), category)

    return {"filename": filename, "chunks_indexed": len(chunks)}


def remove_document(filename: str) -> int:
    """Removes a document's chunks from the vector store, its row from the
    metadata DB, and its file from disk. Returns how many chunks were
    removed. Validates the filename itself (not just relying on the
    caller having done it) as a second, independent layer against path
    traversal — the same defense-in-depth principle applied to the SQL
    safety layer elsewhere in this app."""
    filename = safe_filename(filename)
    collection = get_collection()
    existing = collection.get(where={"source": filename})
    ids = existing.get("ids", [])
    if ids:
        collection.delete(ids=ids)

    db.delete_document_row(filename)

    path = os.path.join(DOCS_DIR, filename)
    if os.path.isfile(path):
        os.remove(path)

    return len(ids)

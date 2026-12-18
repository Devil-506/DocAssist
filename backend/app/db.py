"""
Lightweight metadata store, alongside (not instead of) ChromaDB.

Chroma holds vectors for search. It's bad at things a normal database is
good at: "list all documents with upload dates", "which questions got no
answer", "how many times was this document cited". This module is a small
SQLite database for exactly that — no extra infrastructure to run, just a
file on disk, which is the right amount of complexity for a prototype at
this scale.
"""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from app.config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    filename TEXT NOT NULL UNIQUE,
    category TEXT DEFAULT 'Non classé',
    chunk_count INTEGER NOT NULL DEFAULT 0,
    uploaded_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS db_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    sql_query TEXT NOT NULL,
    category TEXT DEFAULT 'Base de données',
    row_count INTEGER NOT NULL DEFAULT 0,
    last_synced_at REAL
);

CREATE TABLE IF NOT EXISTS live_query_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question TEXT NOT NULL,
    generated_sql TEXT,
    row_count INTEGER,
    success INTEGER NOT NULL,
    error TEXT,
    asked_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS queries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    sources_json TEXT NOT NULL,
    found_answer INTEGER NOT NULL,
    feedback TEXT,
    asked_at REAL NOT NULL
);
"""


@contextmanager
def get_conn():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(SCHEMA)


# ---- documents ----------------------------------------------------------


def upsert_document(filename: str, chunk_count: int, category: str = "Non classé") -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO documents (filename, category, chunk_count, uploaded_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(filename) DO UPDATE SET
                chunk_count = excluded.chunk_count,
                category = excluded.category,
                uploaded_at = excluded.uploaded_at
            """,
            (filename, category, chunk_count, time.time()),
        )


def list_documents() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM documents ORDER BY uploaded_at DESC").fetchall()
        return [dict(r) for r in rows]


def delete_document_row(filename: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM documents WHERE filename = ?", (filename,))


# ---- db_sources (Mode A: snapshot ingestion) -----------------------------


def add_db_source(name: str, sql_query: str, category: str) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO db_sources (name, sql_query, category) VALUES (?, ?, ?)",
            (name, sql_query, category),
        )
        return cur.lastrowid


def list_db_sources() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM db_sources ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]


def mark_db_source_synced(source_id: int, row_count: int) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE db_sources SET row_count = ?, last_synced_at = ? WHERE id = ?",
            (row_count, time.time(), source_id),
        )


def get_db_source(source_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM db_sources WHERE id = ?", (source_id,)).fetchone()
        return dict(row) if row else None


def delete_db_source(source_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM db_sources WHERE id = ?", (source_id,))


# ---- live_query_log (Mode B: live guarded query) -------------------------


def log_live_query(question: str, generated_sql: str | None, row_count: int | None, success: bool, error: str | None) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO live_query_log (question, generated_sql, row_count, success, error, asked_at) VALUES (?, ?, ?, ?, ?, ?)",
            (question, generated_sql, row_count, int(success), error, time.time()),
        )


def list_live_query_log(limit: int = 50) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM live_query_log ORDER BY asked_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


# ---- queries / analytics -------------------------------------------------


def log_query(question: str, answer: str, sources: list[dict], found_answer: bool) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO queries (question, answer, sources_json, found_answer, asked_at) VALUES (?, ?, ?, ?, ?)",
            (question, answer, json.dumps(sources), int(found_answer), time.time()),
        )
        return cur.lastrowid


def set_feedback(query_id: int, vote: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("UPDATE queries SET feedback = ? WHERE id = ?", (vote, query_id))
        return cur.rowcount > 0


def list_history(limit: int = 50) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM queries ORDER BY asked_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


def list_gaps(limit: int = 50) -> list[dict]:
    """Questions the system could NOT answer from indexed documents,
    grouped by exact question text with a count — this is the actual
    documentation-gap signal: if five people asked the same unanswered
    question, that's a real missing document, not noise."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT question, COUNT(*) as times_asked, MAX(asked_at) as last_asked
            FROM queries
            WHERE found_answer = 0
            GROUP BY question
            ORDER BY times_asked DESC, last_asked DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def stats() -> dict:
    with get_conn() as conn:
        total = conn.execute("SELECT COUNT(*) c FROM queries").fetchone()["c"]
        unanswered = conn.execute("SELECT COUNT(*) c FROM queries WHERE found_answer = 0").fetchone()["c"]
        up = conn.execute("SELECT COUNT(*) c FROM queries WHERE feedback = 'up'").fetchone()["c"]
        down = conn.execute("SELECT COUNT(*) c FROM queries WHERE feedback = 'down'").fetchone()["c"]
        return {"total_queries": total, "unanswered": unanswered, "feedback_up": up, "feedback_down": down}

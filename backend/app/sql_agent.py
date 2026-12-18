"""
Mode B — live query: the model translates a question into SQL, which gets
executed against a real database. This is meaningfully more powerful than
Mode A (always current, no reindexing needed) and meaningfully riskier
(the model is generating code that runs against your data). Every layer
below exists because of that tradeoff, not as decoration:

1. Off by default. LIVE_DB_ENABLED must be explicitly true.
2. The model is only ever shown the schema of tables you explicitly
   allowlisted — it cannot query, or even know about, anything else.
3. Every generated query passes through validate_select_only() before
   execution: single statement, SELECT only, no forbidden keywords, no
   comments, references only allowed tables.
4. A row limit and timeout bound the blast radius of a slow or
   accidentally expensive query.
5. The exact SQL and raw rows are always returned to the caller — nothing
   here is a black box the way a hosted AI's internal reasoning would be.
6. Every attempt (successful or blocked) is logged for audit.

None of this replaces a read-only database user as the actual security
boundary — see the backend README. This code can have bugs; a database
permission cannot be argued with by a cleverly-phrased question.
"""
from __future__ import annotations

import concurrent.futures

from sqlalchemy import create_engine, inspect, text

from app.config import (
    LIVE_DB_ALLOWED_TABLES,
    LIVE_DB_ENABLED,
    LIVE_DB_ROW_LIMIT,
    LIVE_DB_TIMEOUT_SECONDS,
    LIVE_DB_URL,
    LLM_MODEL,
)
from app.rag import _client
from app.sql_safety import UnsafeSQLError, validate_select_only
from app import db


class LiveQueryDisabled(RuntimeError):
    pass


def _require_enabled() -> None:
    if not LIVE_DB_ENABLED:
        raise LiveQueryDisabled("Le mode base de données en direct est désactivé (DOCASSIST_LIVE_DB_ENABLED).")
    if not LIVE_DB_URL:
        raise LiveQueryDisabled("DOCASSIST_LIVE_DB_URL n'est pas configuré.")
    if not LIVE_DB_ALLOWED_TABLES:
        raise LiveQueryDisabled(
            "Aucune table autorisée (DOCASSIST_LIVE_DB_ALLOWED_TABLES) — rien n'est interrogeable par sécurité."
        )


def get_schema_description() -> str:
    """Schema text for ONLY the allowlisted tables — the model is never
    shown, and therefore can never reference, anything outside this."""
    engine = create_engine(LIVE_DB_URL)
    inspector = inspect(engine)
    lines = []
    for table_name in LIVE_DB_ALLOWED_TABLES:
        if table_name not in inspector.get_table_names():
            continue
        columns = inspector.get_columns(table_name)
        col_desc = ", ".join(f"{c['name']} ({c['type']})" for c in columns)
        lines.append(f"Table {table_name}: {col_desc}")
    return "\n".join(lines)


SQL_GEN_SYSTEM_PROMPT = """You translate a question into a single read-only SQL SELECT query.

Rules:
- Output ONLY the SQL query. No explanation, no markdown code fences, no semicolon.
- Use ONLY the tables and columns listed in the schema below. Never reference any other table.
- Always add a reasonable LIMIT if the question doesn't imply an aggregate/single-row result.
- If the question cannot be answered using only the listed tables, output exactly: CANNOT_ANSWER
"""

ANSWER_SYSTEM_PROMPT = """You are a database assistant. Answer the user's question using ONLY the
query results provided below. Do not use outside knowledge. Be concise and factual.
If the results are empty, say so plainly rather than guessing.
"""


def _run_with_timeout(fn, timeout_seconds: int):
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(fn)
        try:
            return future.result(timeout=timeout_seconds)
        except concurrent.futures.TimeoutError:
            raise TimeoutError(f"La requête a dépassé le délai de {timeout_seconds}s.")


def ask_live(question: str) -> dict:
    _require_enabled()

    schema = get_schema_description()
    if not schema:
        raise LiveQueryDisabled("Aucune des tables autorisées n'existe dans la base de données.")

    gen_prompt = f"Schema:\n{schema}\n\nQuestion: {question}\n\nSQL:"
    gen_response = _client.generate(model=LLM_MODEL, system=SQL_GEN_SYSTEM_PROMPT, prompt=gen_prompt)
    generated_sql = gen_response["response"].strip().strip("`").strip()

    if generated_sql == "CANNOT_ANSWER" or not generated_sql:
        db.log_live_query(question, generated_sql or None, None, False, "Modèle : question hors périmètre des tables autorisées")
        return {
            "answer": "Cette question ne peut pas être répondue avec les tables de données autorisées.",
            "generated_sql": generated_sql or None,
            "columns": [],
            "rows": [],
            "row_count": 0,
        }

    try:
        validated_sql = validate_select_only(generated_sql, allowed_tables=LIVE_DB_ALLOWED_TABLES)
    except UnsafeSQLError as e:
        db.log_live_query(question, generated_sql, None, False, str(e))
        return {
            "answer": f"Requête générée refusée par les contrôles de sécurité : {e}",
            "generated_sql": generated_sql,
            "columns": [],
            "rows": [],
            "row_count": 0,
        }

    def _execute():
        engine = create_engine(LIVE_DB_URL)
        with engine.connect() as conn:
            wrapped = f"SELECT * FROM ({validated_sql}) AS _q LIMIT {LIVE_DB_ROW_LIMIT}"
            result = conn.execute(text(wrapped))
            columns = list(result.keys())
            rows = [dict(zip(columns, r)) for r in result.fetchall()]
            return columns, rows

    try:
        columns, rows = _run_with_timeout(_execute, LIVE_DB_TIMEOUT_SECONDS)
    except Exception as e:
        db.log_live_query(question, validated_sql, None, False, str(e))
        return {
            "answer": f"Échec de l'exécution de la requête : {e}",
            "generated_sql": validated_sql,
            "columns": [],
            "rows": [],
            "row_count": 0,
        }

    answer_prompt = f"Query results ({len(rows)} row(s)):\n{rows}\n\nQuestion: {question}\n\nAnswer:"
    answer_response = _client.generate(model=LLM_MODEL, system=ANSWER_SYSTEM_PROMPT, prompt=answer_prompt)
    answer = answer_response["response"].strip()

    db.log_live_query(question, validated_sql, len(rows), True, None)

    return {
        "answer": answer,
        "generated_sql": validated_sql,
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
    }

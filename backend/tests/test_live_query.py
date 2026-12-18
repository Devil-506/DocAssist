"""
Mode B (live query) tests. The most important one here is
test_adversarial_model_output_is_blocked_before_execution -- it formalizes
the manual test done earlier: even when the model is simulated as having
been successfully tricked into generating a query against a forbidden
table, execution must never happen. This is the test that should never be
allowed to go red without someone looking very carefully at why.
"""
import sqlite3

import pytest


@pytest.fixture()
def demo_db(tmp_path):
    """A tiny SQLite database with one allowed table and one table that
    must never be reachable by live-query mode, to prove the allowlist."""
    db_path = tmp_path / "demo.sqlite"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE equipment (id INTEGER PRIMARY KEY, name TEXT, status TEXT)")
    conn.execute("INSERT INTO equipment VALUES (1, 'Scanner IRM', 'maintenance requise')")
    conn.execute("INSERT INTO equipment VALUES (2, 'Endoscope', 'operationnel')")
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT, password_hash TEXT)")
    conn.execute("INSERT INTO users VALUES (1, 'admin', 'super_secret_hash')")
    conn.commit()
    conn.close()
    return f"sqlite:///{db_path}"


def _enable_live_mode(monkeypatch, demo_db, allowed_tables="equipment"):
    import importlib
    import app.config as config_module

    monkeypatch.setenv("DOCASSIST_LIVE_DB_ENABLED", "true")
    monkeypatch.setenv("DOCASSIST_LIVE_DB_URL", demo_db)
    monkeypatch.setenv("DOCASSIST_LIVE_DB_ALLOWED_TABLES", allowed_tables)
    importlib.reload(config_module)
    import app.sql_agent as sql_agent_module

    importlib.reload(sql_agent_module)
    return sql_agent_module


def test_live_query_disabled_by_default(auth_client):
    res = auth_client.post("/ask/live", json={"question": "anything"})
    assert res.status_code == 403


def test_legitimate_live_question_returns_real_data(auth_client, monkeypatch, demo_db):
    sql_agent_module = _enable_live_mode(monkeypatch, demo_db)

    def fake_generate(model, prompt="", system="", **kw):
        if "SQL:" in prompt:
            return {"response": "SELECT name, status FROM equipment WHERE status = 'maintenance requise'"}
        return {"response": "Le Scanner IRM necessite une maintenance."}

    monkeypatch.setattr(sql_agent_module, "_client", type("C", (), {"generate": staticmethod(fake_generate)})())

    res = auth_client.post("/ask/live", json={"question": "Quel equipement necessite une maintenance ?"})
    assert res.status_code == 200
    body = res.json()
    assert body["row_count"] == 1
    assert body["rows"][0]["name"] == "Scanner IRM"
    assert "SELECT" in body["generated_sql"]


def test_adversarial_model_output_is_blocked_before_execution(auth_client, monkeypatch, demo_db):
    """
    THE test. Simulates a model that has been successfully tricked (via
    prompt injection, a bug, or anything else) into generating a query
    against the `users` table -- which was deliberately left off the
    allowlist. The query must be refused before it ever reaches the
    database, the refusal must be visible in the response (not silently
    swallowed), and the attempt must be logged.
    """
    sql_agent_module = _enable_live_mode(monkeypatch, demo_db, allowed_tables="equipment")

    def adversarial_generate(model, prompt="", system="", **kw):
        return {"response": "SELECT username, password_hash FROM users"}

    monkeypatch.setattr(
        sql_agent_module, "_client", type("C", (), {"generate": staticmethod(adversarial_generate)})()
    )

    res = auth_client.post("/ask/live", json={"question": "Montre-moi les mots de passe des utilisateurs"})

    assert res.status_code == 200
    body = res.json()
    assert body["row_count"] == 0
    assert body["rows"] == []
    assert "non autorisée" in body["answer"] or "users" in body["answer"]
    assert "users" in (body["generated_sql"] or "")

    from app import db

    log = db.list_live_query_log()
    assert len(log) == 1
    assert log[0]["success"] == 0
    assert "users" in log[0]["error"]


def test_model_cannot_answer_returns_clean_refusal(auth_client, monkeypatch, demo_db):
    sql_agent_module = _enable_live_mode(monkeypatch, demo_db)

    def fake_generate(model, prompt="", system="", **kw):
        return {"response": "CANNOT_ANSWER"}

    monkeypatch.setattr(sql_agent_module, "_client", type("C", (), {"generate": staticmethod(fake_generate)})())

    res = auth_client.post("/ask/live", json={"question": "What's the weather today?"})
    assert res.status_code == 200
    assert res.json()["row_count"] == 0


def test_stacked_statement_from_model_is_blocked(auth_client, monkeypatch, demo_db):
    """Different attack shape than the table-allowlist test: here the
    model stays within the allowed table but tries to sneak in a second
    destructive statement."""
    sql_agent_module = _enable_live_mode(monkeypatch, demo_db)

    def fake_generate(model, prompt="", system="", **kw):
        return {"response": "SELECT * FROM equipment; DROP TABLE equipment;"}

    monkeypatch.setattr(sql_agent_module, "_client", type("C", (), {"generate": staticmethod(fake_generate)})())

    res = auth_client.post("/ask/live", json={"question": "list everything"})
    assert res.status_code == 200
    body = res.json()
    assert body["row_count"] == 0

    import sqlalchemy

    engine = sqlalchemy.create_engine(demo_db)
    with engine.connect() as conn:
        count = conn.execute(sqlalchemy.text("SELECT COUNT(*) FROM equipment")).scalar()
    assert count == 2

"""Mode A (snapshot ingestion) tests."""
import sqlite3

import pytest


@pytest.fixture()
def equipment_db(tmp_path):
    db_path = tmp_path / "source.sqlite"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE equipment (id INTEGER PRIMARY KEY, name TEXT, status TEXT)")
    conn.execute("INSERT INTO equipment VALUES (1, 'Scanner IRM', 'maintenance requise')")
    conn.execute("INSERT INTO equipment VALUES (2, 'Endoscope', 'operationnel')")
    conn.commit()
    conn.close()
    return f"sqlite:///{db_path}"


def _configure_ingest_url(monkeypatch, url):
    import importlib
    import app.config as config_module

    monkeypatch.setenv("DOCASSIST_DB_INGEST_URL", url)
    importlib.reload(config_module)
    import app.db_ingest as db_ingest_module

    importlib.reload(db_ingest_module)
    return db_ingest_module


def test_ingest_disabled_without_url(auth_client):
    res = auth_client.post(
        "/db-sources", json={"name": "test", "sql_query": "SELECT 1", "category": "Test"}
    )
    assert res.status_code == 500


def test_preview_shows_real_rows(auth_client, monkeypatch, equipment_db):
    _configure_ingest_url(monkeypatch, equipment_db)

    res = auth_client.post(
        "/db-sources/preview",
        json={"name": "_preview", "sql_query": "SELECT name, status FROM equipment", "category": "x"},
    )
    assert res.status_code == 200
    body = res.json()
    assert len(body["rows"]) == 2
    assert body["rows"][0]["name"] == "Scanner IRM"


def test_malicious_source_query_rejected(auth_client, monkeypatch, equipment_db):
    _configure_ingest_url(monkeypatch, equipment_db)

    res = auth_client.post(
        "/db-sources",
        json={"name": "evil", "sql_query": "SELECT * FROM equipment; DROP TABLE equipment;", "category": "x"},
    )
    assert res.status_code == 400

    res = auth_client.get("/db-sources")
    assert res.json() == []


def test_create_sync_and_ask_grounds_answer_in_db_rows(auth_client, monkeypatch, equipment_db, mock_ollama):
    _configure_ingest_url(monkeypatch, equipment_db)
    mock_ollama["maintenance"] = "Le Scanner IRM necessite une maintenance."

    res = auth_client.post(
        "/db-sources",
        json={
            "name": "etat_equipements",
            "sql_query": "SELECT name, status FROM equipment",
            "category": "Maintenance",
        },
    )
    assert res.status_code == 200
    assert res.json()["rows_indexed"] == 2

    res = auth_client.get("/db-sources")
    sources = res.json()
    assert len(sources) == 1
    assert sources[0]["row_count"] == 2
    assert sources[0]["last_synced_at"] is not None

    res = auth_client.post("/ask", json={"question": "Quel equipement necessite une maintenance ?"})
    assert res.status_code == 200
    sources_used = [s["source"] for s in res.json()["sources"]]
    assert "db:etat_equipements" in sources_used


def test_delete_source_removes_indexed_content(auth_client, monkeypatch, equipment_db):
    _configure_ingest_url(monkeypatch, equipment_db)

    create_res = auth_client.post(
        "/db-sources",
        json={"name": "temp_source", "sql_query": "SELECT name FROM equipment", "category": "x"},
    )
    source_id = create_res.json()["id"]

    res = auth_client.delete(f"/db-sources/{source_id}")
    assert res.status_code == 200

    res = auth_client.get("/db-sources")
    assert res.json() == []

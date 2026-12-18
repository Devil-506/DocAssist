"""
Shared fixtures. Every test gets:
- A fresh, isolated temp directory for docs/chroma/sqlite (never touches
  your real data/ folder)
- Ollama fully mocked (embeddings are deterministic-but-fake vectors,
  generate() responses are scripted per-test) — no real Ollama needed to
  run this suite, and no network calls happen at all
- A logged-in, authenticated TestClient ready to use
"""
import os
import shutil
import tempfile
import random
import importlib

import pytest
from fastapi.testclient import TestClient


TEST_PASSWORD = "test-password-123"


@pytest.fixture()
def temp_data_dir(monkeypatch):
    tmp = tempfile.mkdtemp()
    docs_dir = os.path.join(tmp, "docs")
    chroma_dir = os.path.join(tmp, "chroma")
    db_path = os.path.join(tmp, "test.db")
    os.makedirs(docs_dir)
    os.makedirs(chroma_dir)

    monkeypatch.setenv("DOCASSIST_DOCS_DIR", docs_dir)
    monkeypatch.setenv("DOCASSIST_CHROMA_DIR", chroma_dir)
    monkeypatch.setenv("DOCASSIST_DB_PATH", db_path)
    monkeypatch.setenv("DOCASSIST_ADMIN_PASSWORD", TEST_PASSWORD)
    monkeypatch.setenv("DOCASSIST_SESSION_SECRET", "test-secret")
    monkeypatch.setenv("CORS_ORIGINS", "*")
    # Live-query mode: off by default per test; individual tests that need
    # it override these via monkeypatch on the reloaded config module.
    monkeypatch.setenv("DOCASSIST_LIVE_DB_ENABLED", "false")

    yield {"docs_dir": docs_dir, "chroma_dir": chroma_dir, "db_path": db_path}
    shutil.rmtree(tmp, ignore_errors=True)


@pytest.fixture()
def mock_ollama():
    """A dict tests fill in: {"substring of prompt": "canned response"}.
    Actual wiring into ollama happens in the `client` fixture, after the
    module reload that isolates each test's environment."""
    return {}


@pytest.fixture()
def client(temp_data_dir, mock_ollama):
    """
    Config values are read at import time (some even become function
    default-argument values, which Python binds once and never re-reads)
    — so a clean per-test environment requires reloading the entire
    dependency chain in order, not just app.config. Reloading only the
    top-level module would leave stale DOCS_DIR/CHROMA_DIR baked into
    already-imported submodules, and tests would silently share state
    across temp dirs they think are isolated.
    """
    import app.config as config_module
    import app.documents as documents_module
    import app.rag as rag_module
    import app.ingest_service as ingest_service_module
    import app.db as db_module
    import app.db_ingest as db_ingest_module
    import app.sql_agent as sql_agent_module
    import app.auth as auth_module
    import app.login_rate_limit as login_rate_limit_module
    import app.main as main_module

    importlib.reload(config_module)
    importlib.reload(documents_module)
    importlib.reload(rag_module)
    importlib.reload(ingest_service_module)
    importlib.reload(db_module)
    importlib.reload(db_ingest_module)
    importlib.reload(sql_agent_module)
    importlib.reload(auth_module)
    importlib.reload(login_rate_limit_module)
    importlib.reload(main_module)

    def fake_embeddings(model, prompt, **kw):
        random.seed(hash(prompt) % (2**32))
        return {"embedding": [random.random() for _ in range(64)]}

    def fake_generate(model, prompt="", system="", **kw):
        haystack = (system + " " + prompt).lower()
        response = "I couldn't find this in the available documents."
        for key, text in mock_ollama.items():
            if key.lower() in haystack:
                response = text
                break
        if kw.get("stream"):
            # Real Ollama streaming yields many small pieces; mimic that
            # by splitting on spaces (keeping the spaces) so tests can
            # check that pieces reassemble into the full answer.
            pieces = response.split(" ")
            return iter(
                {"response": piece + (" " if i < len(pieces) - 1 else "")}
                for i, piece in enumerate(pieces)
            )
        return {"response": response}

    rag_module._client.embeddings = fake_embeddings
    rag_module._client.generate = fake_generate

    with TestClient(main_module.app) as c:
        yield c


@pytest.fixture()
def auth_client(client):
    """A TestClient pre-loaded with a valid Authorization header."""
    res = client.post("/auth/login", json={"password": TEST_PASSWORD})
    assert res.status_code == 200
    token = res.json()["token"]
    client.headers.update({"Authorization": f"Bearer {token}"})
    return client

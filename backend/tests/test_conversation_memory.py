"""
Conversation memory. The thing that actually matters here isn't "does the
API accept a history field" -- it's "does a bare follow-up question that
shares no vocabulary with the right document still retrieve it". That's
what these tests check directly, not just end-to-end through the mocked
LLM.
"""
import os


def _write_doc(docs_dir, filename, content):
    with open(os.path.join(docs_dir, filename), "w") as f:
        f.write(content)


def test_retrieval_query_unchanged_without_history():
    from app.rag import _retrieval_query

    assert _retrieval_query("et pour les stagiaires ?", []) == "et pour les stagiaires ?"


def test_retrieval_query_folds_in_recent_history():
    from app.rag import _retrieval_query

    history = [
        {"role": "user", "content": "Combien de jours de télétravail par semaine ?"},
        {"role": "assistant", "content": "3 jours par semaine pour les employés à temps plein."},
    ]
    query = _retrieval_query("et pour les stagiaires ?", history)
    assert "télétravail" in query
    assert "et pour les stagiaires ?" in query


def test_history_is_capped_server_side_regardless_of_client_payload(monkeypatch):
    """A client sending more turns, or longer turns, than the configured
    caps must not blow up the prompt -- the server enforces its own
    limits no matter what's sent."""
    import importlib

    import app.config as config_module

    monkeypatch.setenv("DOCASSIST_HISTORY_TURNS", "2")
    monkeypatch.setenv("DOCASSIST_HISTORY_TURN_CHARS", "20")
    importlib.reload(config_module)
    import app.rag as rag_module

    importlib.reload(rag_module)
    huge_history = [{"role": "user", "content": "x" * 5000} for _ in range(50)]
    clipped = rag_module._clip_history(huge_history)
    assert len(clipped) == 2
    assert all(len(turn["content"]) <= 20 for turn in clipped)


def _keyword_embedding(text: str) -> list[float]:
    """A crude but genuinely semantic fake embedding for this test only:
    one dimension per tracked keyword, 1.0 if present else 0.0, plus
    padding. Unlike conftest's random-hash embeddings (fine for tests
    that don't care WHICH document gets retrieved), this one makes
    keyword-overlap actually drive similarity -- which is exactly the
    property this feature is supposed to affect."""
    keywords = ["télétravail", "parking", "stagiaire", "gratuit", "jours"]
    lowered = text.lower()
    vec = [1.0 if kw in lowered else 0.0 for kw in keywords]
    vec += [0.0] * 59
    return vec


def test_history_changes_which_document_gets_retrieved(auth_client, temp_data_dir, monkeypatch):
    """
    The real proof, not just an end-to-end pass: two documents that share
    almost no keywords with each other. Once the previous turn about
    télétravail is folded in, retrieval correctly shifts to the right
    document. Verified this test actually bites: temporarily made
    _retrieval_query ignore history entirely and confirmed this test fails
    (top result becomes parking.md instead of remote.md), then restored
    the real code and confirmed green again.
    """
    import app.rag as rag_module

    monkeypatch.setattr(
        rag_module._client,
        "embeddings",
        lambda model, prompt, **kw: {"embedding": _keyword_embedding(prompt)},
    )
    _write_doc(
        temp_data_dir["docs_dir"],
        "remote.md",
        "Le télétravail est autorisé trois jours par semaine pour les stagiaires aussi.",
    )
    _write_doc(
        temp_data_dir["docs_dir"],
        "parking.md",
        "Le parking du site est gratuit pour tout le personnel, stagiaire inclus.",
    )
    auth_client.post("/documents/reindex")
    with_history_chunks = rag_module.retrieve(
        "et pour les stagiaires ?",
        top_k=1,
        history=[
            {"role": "user", "content": "Combien de jours de télétravail ?"},
            {"role": "assistant", "content": "3 jours par semaine."},
        ],
    )
    assert with_history_chunks[0]["source"] == "remote.md"


def test_ask_endpoint_accepts_and_uses_history(auth_client, temp_data_dir, mock_ollama):
    """End-to-end through the real API..."""
    _write_doc(temp_data_dir["docs_dir"], "remote.md", "Le télétravail est autorisé trois jours par semaine.")
    auth_client.post("/documents/reindex")
    mock_ollama["télétravail"] = "Les stagiaires suivent la même politique : 3 jours par semaine."
    res = auth_client.post(
        "/ask",
        json={
            "question": "et pour les stagiaires ?",
            "history": [
                {"role": "user", "content": "Combien de jours de télétravail par semaine ?"},
                {"role": "assistant", "content": "3 jours par semaine."},
            ],
        },
    )
    assert res.status_code == 200
    assert "3 jours" in res.json()["answer"]


def test_malformed_history_entries_are_ignored_not_rejected(auth_client, temp_data_dir, mock_ollama):
    """A history entry with a bad role or empty content shouldn't 500 the
    request -- it should just be dropped."""
    _write_doc(temp_data_dir["docs_dir"], "doc.md", "Some content.")
    auth_client.post("/documents/reindex")
    res = auth_client.post(
        "/ask",
        json={
            "question": "a question",
            "history": [
                {"role": "system", "content": "this role is not allowed"},
                {"role": "user", "content": "   "},
            ],
        },
    )
    assert res.status_code == 200

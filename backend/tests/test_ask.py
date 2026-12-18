"""Core Q&A flow: ingest -> ask -> citation, category filtering, empty-question handling."""
import os
import io


def _write_doc(docs_dir, filename, content):
    with open(os.path.join(docs_dir, filename), "w") as f:
        f.write(content)


def test_ask_before_ingesting_returns_503(auth_client):
    res = auth_client.post("/ask", json={"question": "anything"})
    assert res.status_code == 503


def test_empty_question_rejected(auth_client):
    res = auth_client.post("/ask", json={"question": "   "})
    assert res.status_code == 400


def test_ask_returns_grounded_answer_with_citation(auth_client, temp_data_dir, mock_ollama):
    _write_doc(
        temp_data_dir["docs_dir"],
        "policy.md",
        "Employees may work remotely up to 3 days per week.",
    )
    mock_ollama["télétravail"] = "Vous pouvez télétravailler jusqu'à 3 jours par semaine."

    res = auth_client.post("/documents/reindex")
    assert res.status_code == 200
    assert res.json()["files_indexed"] == 1

    res = auth_client.post("/ask", json={"question": "Combien de jours de télétravail ?"})
    assert res.status_code == 200
    body = res.json()
    assert "3 jours" in body["answer"]
    assert body["found_answer"] is True
    assert len(body["sources"]) >= 1
    assert body["sources"][0]["source"] == "policy.md"
    assert "remotely" in body["sources"][0]["excerpt"]
    assert isinstance(body["id"], int)


def test_ask_logs_to_history(auth_client, temp_data_dir, mock_ollama):
    _write_doc(temp_data_dir["docs_dir"], "policy.md", "Some content about vacation days.")
    mock_ollama["vacation"] = "You get 25 vacation days."
    auth_client.post("/documents/reindex")

    auth_client.post("/ask", json={"question": "How many vacation days?"})

    res = auth_client.get("/history")
    assert res.status_code == 200
    history = res.json()
    assert len(history) == 1
    assert history[0]["question"] == "How many vacation days?"


def test_unanswered_question_is_flagged_and_appears_in_gaps(auth_client, temp_data_dir, mock_ollama):
    _write_doc(temp_data_dir["docs_dir"], "policy.md", "Unrelated content.")
    auth_client.post("/documents/reindex")

    auth_client.post("/ask", json={"question": "What is the meaning of life?"})
    auth_client.post("/ask", json={"question": "What is the meaning of life?"})

    res = auth_client.get("/analytics/gaps")
    gaps = res.json()
    assert len(gaps) == 1
    assert gaps[0]["question"] == "What is the meaning of life?"
    assert gaps[0]["times_asked"] == 2

    res = auth_client.get("/analytics/stats")
    stats = res.json()
    assert stats["total_queries"] == 2
    assert stats["unanswered"] == 2


def test_category_filter_excludes_other_categories(auth_client, mock_ollama):
    mock_ollama["télétravail"] = "3 jours par semaine."

    auth_client.post(
        "/documents/upload",
        files={"file": ("rh.md", io.BytesIO(b"Remote work: 3 days per week."), "text/markdown")},
        data={"category": "RH"},
    )
    auth_client.post(
        "/documents/upload",
        files={"file": ("finance.md", io.BytesIO(b"Expense reports due monthly."), "text/markdown")},
        data={"category": "Finance"},
    )

    res = auth_client.post("/ask", json={"question": "Combien de jours de télétravail ?", "category": "Finance"})
    assert res.status_code == 200
    sources = [s["source"] for s in res.json()["sources"]]
    assert "rh.md" not in sources

    res = auth_client.post("/ask", json={"question": "Combien de jours de télétravail ?"})
    sources = [s["source"] for s in res.json()["sources"]]
    assert "rh.md" in sources

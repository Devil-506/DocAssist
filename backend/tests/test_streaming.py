"""
/ask/stream: same answers as /ask, delivered piece by piece. What matters:
the pieces reassemble into the exact answer, sources arrive first, the
query is logged once with the full text, and errors before the stream
opens are still proper HTTP errors.
"""
import json
import os


def _write_doc(docs_dir, filename, content):
    with open(os.path.join(docs_dir, filename), "w") as f:
        f.write(content)


def _index(auth_client, temp_data_dir, text="Employees may work remotely up to 3 days per week."):
    _write_doc(temp_data_dir["docs_dir"], "remote.md", text)
    assert auth_client.post("/documents/reindex").status_code == 200


def _events(response):
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


def test_stream_requires_auth(client):
    res = client.post("/ask/stream", json={"question": "x"})
    assert res.status_code in (401, 403)


def test_stream_event_order_and_reassembly(auth_client, temp_data_dir, mock_ollama):
    _index(auth_client, temp_data_dir)
    mock_ollama["remotely"] = "Employees may work remotely 3 days per week."

    res = auth_client.post("/ask/stream", json={"question": "Combien de jours de télétravail ?"})
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("application/x-ndjson")

    events = _events(res)
    types = [e["type"] for e in events]
    assert types[0] == "sources"
    assert types[-1] == "done"
    assert types.count("token") > 1  # genuinely incremental, not one big blob

    streamed = "".join(e["text"] for e in events if e["type"] == "token")
    done = events[-1]
    assert streamed.strip() == "Employees may work remotely 3 days per week."
    assert done["answer"] == streamed.strip()
    assert done["found_answer"] is True
    assert events[0]["sources"][0]["source"] == "remote.md"


def test_stream_logs_the_query_once_with_full_answer(auth_client, temp_data_dir, mock_ollama):
    _index(auth_client, temp_data_dir)
    mock_ollama["remotely"] = "Three days per week."

    events = _events(auth_client.post("/ask/stream", json={"question": "télétravail ?"}))
    query_id = events[-1]["id"]

    history = auth_client.get("/history").json()
    matching = [h for h in history if h["id"] == query_id]
    assert len(matching) == 1
    assert matching[0]["answer"] == "Three days per week."
    assert len(history) == 1


def test_stream_declined_answer_is_flagged_not_found(auth_client, temp_data_dir):
    _index(auth_client, temp_data_dir)
    events = _events(auth_client.post("/ask/stream", json={"question": "Quelle est la météo ?"}))
    assert events[-1]["found_answer"] is False


def test_stream_empty_question_is_400_before_streaming(auth_client):
    res = auth_client.post("/ask/stream", json={"question": "   "})
    assert res.status_code == 400


def test_stream_empty_index_is_503_before_streaming(auth_client):
    res = auth_client.post("/ask/stream", json={"question": "anything"})
    assert res.status_code == 503


def test_stream_mid_generation_failure_becomes_error_event(auth_client, temp_data_dir, monkeypatch):
    _index(auth_client, temp_data_dir)
    import app.main as main_module

    def exploding_stream(prompt):
        yield "partial "
        raise RuntimeError("ollama went away")

    monkeypatch.setattr(main_module, "stream_tokens", exploding_stream)
    events = _events(auth_client.post("/ask/stream", json={"question": "télétravail ?"}))
    assert events[-1]["type"] == "error"
    assert "ollama went away" in events[-1]["detail"]
    # A failed answer must not be logged as if it had succeeded.
    assert auth_client.get("/history").json() == []


def test_stream_uses_follow_up_history_like_ask(auth_client, temp_data_dir, mock_ollama):
    _index(auth_client, temp_data_dir)
    mock_ollama["conversation so far"] = "Follow-up understood."
    events = _events(
        auth_client.post(
            "/ask/stream",
            json={
                "question": "et pour les stagiaires ?",
                "history": [
                    {"role": "user", "content": "Combien de jours de télétravail ?"},
                    {"role": "assistant", "content": "3 jours."},
                ],
            },
        )
    )
    assert events[-1]["answer"] == "Follow-up understood."


def test_generation_is_capped_by_num_predict(auth_client, temp_data_dir, monkeypatch):
    """The answer-length cap must actually reach Ollama, for both the
    streaming and non-streaming paths."""
    _index(auth_client, temp_data_dir)
    import app.rag as rag_module

    seen = []

    def spy_generate(model, prompt="", **kw):
        seen.append(kw.get("options"))
        if kw.get("stream"):
            return iter([{"response": "ok"}])
        return {"response": "ok"}

    monkeypatch.setattr(rag_module._client, "generate", spy_generate)
    auth_client.post("/ask", json={"question": "télétravail ?"})
    auth_client.post("/ask/stream", json={"question": "télétravail ?"})
    assert len(seen) == 2
    for options in seen:
        assert options == {"num_predict": rag_module.MAX_ANSWER_TOKENS}
        assert options["num_predict"] > 0

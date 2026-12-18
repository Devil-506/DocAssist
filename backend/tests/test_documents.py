"""Document library: upload, duplicate rejection, listing, deletion."""
import io


def test_upload_and_list(auth_client):
    res = auth_client.post(
        "/documents/upload",
        files={"file": ("safety.md", io.BytesIO(b"Safety procedures for equipment X."), "text/markdown")},
        data={"category": "Sécurité"},
    )
    assert res.status_code == 200
    assert res.json()["chunks_indexed"] == 1

    res = auth_client.get("/documents")
    docs = res.json()
    assert len(docs) == 1
    assert docs[0]["filename"] == "safety.md"
    assert docs[0]["category"] == "Sécurité"


def test_duplicate_filename_rejected(auth_client):
    auth_client.post(
        "/documents/upload",
        files={"file": ("doc.md", io.BytesIO(b"content one"), "text/markdown")},
    )
    res = auth_client.post(
        "/documents/upload",
        files={"file": ("doc.md", io.BytesIO(b"content two"), "text/markdown")},
    )
    assert res.status_code == 409


def test_unsupported_file_type_rejected(auth_client):
    res = auth_client.post(
        "/documents/upload",
        files={"file": ("virus.exe", io.BytesIO(b"whatever"), "application/octet-stream")},
    )
    assert res.status_code == 400


def test_delete_document(auth_client):
    auth_client.post(
        "/documents/upload",
        files={"file": ("temp.md", io.BytesIO(b"temporary content"), "text/markdown")},
    )
    res = auth_client.delete("/documents/temp.md")
    assert res.status_code == 200

    res = auth_client.get("/documents")
    assert res.json() == []


def test_feedback_on_valid_and_invalid_query(auth_client, mock_ollama):
    auth_client.post(
        "/documents/upload",
        files={"file": ("doc.md", io.BytesIO(b"Some searchable content here."), "text/markdown")},
    )
    ask_res = auth_client.post("/ask", json={"question": "anything"})
    query_id = ask_res.json()["id"]

    res = auth_client.post(f"/queries/{query_id}/feedback", json={"vote": "up"})
    assert res.status_code == 200

    res = auth_client.post(f"/queries/{query_id}/feedback", json={"vote": "sideways"})
    assert res.status_code == 400

    res = auth_client.post("/queries/999999/feedback", json={"vote": "up"})
    assert res.status_code == 404


def test_gaps_csv_export(auth_client):
    auth_client.post(
        "/documents/upload",
        files={"file": ("doc.md", io.BytesIO(b"Irrelevant content."), "text/markdown")},
    )
    auth_client.post("/ask", json={"question": "Unanswerable question here"})

    res = auth_client.get("/analytics/gaps/export")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/csv")
    assert "Unanswerable question here" in res.text
    assert res.text.startswith("question,times_asked,last_asked")

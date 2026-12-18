"""
Small talk ("bonjour", "merci", "tu es qui ?") is answered naturally and
instantly, WITHOUT touching the documents or the model — and, just as
important, a real question is never mistaken for small talk.
"""
import pytest

from app import smalltalk


# ---- classification: what IS small talk --------------------------------------

@pytest.mark.parametrize(
    "message",
    [
        "hi", "Hello!", "hey", "heyyyy", "bonjour", "Bonjour !", "bonsoir", "salut", "Coucou",
        "Bonsoir tout le monde", "bonjour DocAssist", "hello hi", "3aslema", "ahla", "Salam", "marhba",
        "مرحبا", "السلام عليكم",
        "salut ça va ?", "ça va ?", "comment ça va", "how are you", "labes ?",
        "merci", "Merciiii", "ok merci beaucoup", "thanks a lot", "thank you", "shukran",
        "au revoir", "bye", "à bientôt", "bonne journée", "see you later",
        "tu es qui ?", "Qui es-tu ?", "c'est quoi ton nom", "who are you", "what's your name",
        "tu peux faire quoi ?", "Que peux-tu faire ?", "comment ça marche ?", "aide moi", "help", "what can you do",
        "ok", "d'accord", "super",
    ],
)
def test_pure_small_talk_gets_a_reply(message):
    assert smalltalk.reply(message, doc_count=2) is not None


# ---- classification: what is NOT small talk (the important half) -------------

@pytest.mark.parametrize(
    "message",
    [
        "Combien de jours de télétravail par semaine ?",
        "bonjour, combien de jours de télétravail ?",           # greeting + real question
        "Salut, quelle est la procédure de maintenance du scope ?",
        "hi what is the remote work policy",
        "Merci de me dire combien de jours de télétravail",     # starts with "merci" but is a request
        "et pour les stagiaires ?",                             # follow-up
        "qui est le responsable de la maintenance ?",           # "qui" + a real subject
        "c'est quoi la procédure d'aide en cas d'urgence ?",    # contains "aide"
        "Quelle est la capitale de la France ?",                # off-topic, but still a question
        "help me find the expense policy",
        "ok mais combien de jours ?",
        "",
        "   ",
        "bonjour " + "mot " * 30,                               # long message: never small talk
    ],
)
def test_real_questions_are_never_swallowed(message):
    assert smalltalk.reply(message, doc_count=2) is None


# ---- the replies themselves ---------------------------------------------------

def test_replies_follow_the_users_language():
    assert smalltalk.reply("hello", 1).startswith("Hello!")
    assert smalltalk.reply("good morning", 1).startswith("Good morning!")
    assert smalltalk.reply("bonjour", 1).startswith("Bonjour !")
    assert smalltalk.reply("bonsoir", 1).startswith("Bonsoir !")
    assert smalltalk.reply("salut", 1).startswith("Salut !")
    assert smalltalk.reply("ahla", 1).startswith("Ahlan !")
    assert "Avec plaisir" in smalltalk.reply("merci", 1)
    assert "You're welcome" in smalltalk.reply("thanks", 1)


def test_greeting_tells_the_user_how_many_documents_are_indexed():
    assert "2 documents sont actuellement indexés" in smalltalk.reply("bonjour", 2)
    assert "1 document est actuellement indexé" in smalltalk.reply("bonjour", 1)


def test_greeting_with_empty_library_points_to_the_library_tab():
    assert "Bibliothèque" in smalltalk.reply("bonjour", 0)


def test_identity_and_capabilities_explain_the_grounding():
    assert "DocAssist" in smalltalk.reply("tu es qui ?", 3)
    assert "local" in smalltalk.reply("tu es qui ?", 3)
    capabilities = smalltalk.reply("tu peux faire quoi ?", 3)
    assert "citant" in capabilities  # says it cites document + page
    assert "inventer" in capabilities  # says it won't make things up


# ---- through the API ------------------------------------------------------------

@pytest.fixture()
def no_model(client, monkeypatch):
    """Any call to the model or the embedder fails the test: small talk
    must not use either."""
    import app.rag as rag_module

    def boom(*a, **kw):
        raise AssertionError("the model/embedder must not be called for small talk")

    monkeypatch.setattr(rag_module._client, "generate", boom)
    monkeypatch.setattr(rag_module._client, "embeddings", boom)


def test_greeting_works_even_with_an_empty_index_and_no_model(auth_client, no_model):
    res = auth_client.post("/ask", json={"question": "bonjour"})
    assert res.status_code == 200  # not a 503 "index is empty"
    body = res.json()
    assert body["smalltalk"] is True
    assert body["id"] is None
    assert body["sources"] == []
    assert body["found_answer"] is True
    assert body["answer"].startswith("Bonjour")


def test_small_talk_is_not_logged_and_not_counted_as_a_documentation_gap(auth_client, no_model):
    for msg in ("bonjour", "merci", "tu es qui ?", "hi"):
        assert auth_client.post("/ask", json={"question": msg}).status_code == 200
    assert auth_client.get("/history").json() == []
    assert auth_client.get("/analytics/gaps").json() == []
    stats = auth_client.get("/analytics/stats").json()
    assert stats["total_queries"] == 0 and stats["unanswered"] == 0


def test_streaming_endpoint_also_handles_small_talk(auth_client, no_model):
    import json

    res = auth_client.post("/ask/stream", json={"question": "merci"})
    assert res.status_code == 200
    events = [json.loads(line) for line in res.text.splitlines() if line.strip()]
    assert [e["type"] for e in events] == ["sources", "token", "done"]
    assert events[-1]["smalltalk"] is True and events[-1]["id"] is None
    assert events[1]["text"] == events[-1]["answer"]
    assert auth_client.get("/history").json() == []


def test_greeting_plus_real_question_still_searches_the_documents(auth_client, temp_data_dir, mock_ollama):
    import os

    with open(os.path.join(temp_data_dir["docs_dir"], "remote.md"), "w") as f:
        f.write("Employees may work remotely up to 3 days per week.")
    assert auth_client.post("/documents/reindex").status_code == 200
    mock_ollama["remotely"] = "3 jours par semaine."

    res = auth_client.post("/ask", json={"question": "bonjour, combien de jours de télétravail ?"})
    body = res.json()
    assert body["smalltalk"] is False
    assert body["answer"] == "3 jours par semaine."
    assert body["id"] is not None  # a real question IS logged
    assert len(auth_client.get("/history").json()) == 1


def test_small_talk_can_be_switched_off(auth_client, monkeypatch):
    import app.main as main_module

    monkeypatch.setattr(main_module, "SMALLTALK_ENABLED", False)
    res = auth_client.post("/ask", json={"question": "bonjour"})
    assert res.status_code == 503  # goes to the document search, which has no index yet


def test_a_metadata_hiccup_does_not_break_greetings(auth_client, monkeypatch, no_model):
    import app.main as main_module

    def broken():
        raise RuntimeError("db unavailable")

    monkeypatch.setattr(main_module.db, "list_documents", broken)
    res = auth_client.post("/ask", json={"question": "bonjour"})
    assert res.status_code == 200 and res.json()["smalltalk"] is True


def test_system_prompt_asks_for_the_users_language_and_a_friendly_decline():
    from app.rag import SYSTEM_PROMPT, answer_found

    assert "same language" in SYSTEM_PROMPT
    assert "Je n'ai pas trouvé" in SYSTEM_PROMPT
    # a French decline must be recognised so it still shows up as a gap
    assert answer_found("Je n'ai pas trouvé cette information dans les documents disponibles.") is False
    assert answer_found("Les employés peuvent télétravailler 3 jours par semaine.") is True

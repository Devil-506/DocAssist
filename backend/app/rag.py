"""
Shared functions for embedding, storing, and retrieving chunks, and for
building the grounded prompt sent to the LLM. Both ingest.py and main.py
import from here so there's exactly one place that knows how the vector
store and the prompt are structured.
"""
from __future__ import annotations

import chromadb
import ollama

from app.config import (
    CHROMA_DIR,
    COLLECTION_NAME,
    EMBED_MODEL,
    HISTORY_TURN_CHARS,
    HISTORY_TURNS,
    LLM_MODEL,
    MAX_ANSWER_TOKENS,
    OLLAMA_HOST,
    TOP_K,
)

# Explicit client bound to OLLAMA_HOST, rather than relying on the ollama
# package's implicit default (localhost). This is what makes it possible to
# point at Ollama running in a separate container/service in a cloud
# deployment (e.g. docker-compose, or a managed Ollama instance) purely by
# changing an environment variable — no code change.
_client = ollama.Client(host=OLLAMA_HOST)


def get_collection():
    # Note: some chromadb 0.5.x versions print a harmless
    # "Failed to send telemetry event" warning here regardless of settings,
    # due to a bug in their own telemetry wrapper. It does not affect
    # functionality — safe to ignore.
    client = chromadb.PersistentClient(path=CHROMA_DIR)
    return client.get_or_create_collection(name=COLLECTION_NAME)


def embed(text: str) -> list[float]:
    response = _client.embeddings(model=EMBED_MODEL, prompt=text)
    return response["embedding"]


SYSTEM_PROMPT = """You are DocAssist, a friendly internal document assistant for a company. \
Answer the user's question using ONLY the excerpts provided below. \
Do not use outside knowledge, and do not guess.

Rules:
- Reply in the same language as the user's question (French if they write \
French, English if they write English), in a natural, polite, human tone — \
never robotic.
- If the excerpts don't contain enough information to answer, say so \
plainly and kindly, in the user's language, for example in French: \
"Je n'ai pas trouvé cette information dans les documents disponibles." \
(or in English: "I couldn't find this in the available documents."). You may \
suggest rephrasing the question or checking that the right document has been \
uploaded. Do not make up an answer.
- Keep answers concise and direct.
- When you state a fact, it must be traceable to one of the excerpts below.
"""


def _clip_history(history: list[dict] | None) -> list[dict]:
    """Server-side cap, independent of whatever the client sends — a
    client bug or a deliberately huge payload shouldn't be able to blow up
    the prompt size or the retrieval query."""
    if not history:
        return []
    clipped = []
    for turn in history[-HISTORY_TURNS:]:
        role = turn.get("role")
        content = str(turn.get("content", ""))[:HISTORY_TURN_CHARS]
        if role in ("user", "assistant") and content.strip():
            clipped.append({"role": role, "content": content})
    return clipped


def _retrieval_query(question: str, history: list[dict]) -> str:
    """What actually gets embedded for the similarity search. A bare
    follow-up like "et pour les stagiaires ?" shares almost no vocabulary
    with the document that would answer it — folding in the recent turns
    gives the embedding the context words ("télétravail", "jours par
    semaine") it needs to find the right chunks. This text is never shown
    to the user; only build_prompt()'s conversation block is."""
    if not history:
        return question
    recent_text = " ".join(turn["content"] for turn in history[-2:])
    return f"{recent_text} {question}"


def build_prompt(question: str, chunks: list[dict], history: list[dict] | None = None) -> str:
    excerpt_blocks = []
    for i, c in enumerate(chunks, start=1):
        page_note = f", page {c['page']}" if c.get("page") else ""
        excerpt_blocks.append(f"[Excerpt {i} — {c['source']}{page_note}]\n{c['text']}")
    excerpts_text = "\n\n".join(excerpt_blocks)

    history_block = ""
    if history:
        lines = [f"{turn['role'].capitalize()}: {turn['content']}" for turn in history]
        history_block = "--- CONVERSATION SO FAR ---\n" + "\n".join(lines) + "\n--- END CONVERSATION ---\n\n"

    return f"""{SYSTEM_PROMPT}

{history_block}--- EXCERPTS ---
{excerpts_text}
--- END EXCERPTS ---

Question: {question}

Answer:"""


def retrieve(
    question: str, top_k: int = TOP_K, category: str | None = None, history: list[dict] | None = None
) -> list[dict]:
    collection = get_collection()
    if collection.count() == 0:
        raise RuntimeError(
            "The document collection is empty. Run `python ingest.py` first to index your documents."
        )

    query_embedding = embed(_retrieval_query(question, history or []))
    where = {"category": category} if category else None
    results = collection.query(query_embeddings=[query_embedding], n_results=top_k, where=where)

    chunks = []
    docs = results.get("documents", [[]])[0]
    metas = results.get("metadatas", [[]])[0]
    distances = results.get("distances", [[]])[0]
    for text, meta, distance in zip(docs, metas, distances):
        chunks.append(
            {
                "text": text,
                "source": meta.get("source"),
                "page": meta.get("page"),
                "distance": distance,
            }
        )
    return chunks


DONT_KNOW_MARKERS = [
    "couldn't find this",
    "could not find",
    "je ne trouve pas",
    "n'ai pas trouvé",
    "je n'ai pas",
    "aucune information",
    "ne figure pas",
    "pas d'information",
    "pas mentionné",
]


def answer_found(answer: str) -> bool:
    """Heuristic: did the model actually answer, or decline? This feeds the
    gap-analysis dashboard — a question repeatedly landing here is a real
    signal that a document is missing, not just noise."""
    lowered = answer.lower()
    return not any(marker in lowered for marker in DONT_KNOW_MARKERS)


def _sources_from(chunks: list[dict]) -> list[dict]:
    # Excerpt included (not just the filename) so the interface can show
    # *why* the model said what it said — a generic chatbot can't do this
    # because it isn't grounded in retrievable documents at all.
    return [{"source": c["source"], "page": c["page"], "excerpt": c["text"][:280]} for c in chunks]


def prepare(
    question: str, top_k: int = TOP_K, category: str | None = None, history: list[dict] | None = None
) -> tuple[str, list[dict]]:
    """Everything that happens BEFORE the model starts writing: history
    clipping, retrieval, prompt building. Shared by ask() and
    ask_stream() so the two can never build different prompts. Raises
    RuntimeError (empty index) here — before any streaming has begun — so
    the API can still answer with a proper HTTP error."""
    clipped_history = _clip_history(history)
    chunks = retrieve(question, top_k=top_k, category=category, history=clipped_history)
    prompt = build_prompt(question, chunks, history=clipped_history)
    return prompt, _sources_from(chunks)


# Generation options. num_predict caps the answer length (see config.py):
# the cheapest, safest way to keep a small local model from dragging on.
_GEN_OPTIONS = {"num_predict": MAX_ANSWER_TOKENS}


def ask(
    question: str, top_k: int = TOP_K, category: str | None = None, history: list[dict] | None = None
) -> dict:
    prompt, sources = prepare(question, top_k=top_k, category=category, history=history)
    response = _client.generate(model=LLM_MODEL, prompt=prompt, options=_GEN_OPTIONS)
    answer = response["response"].strip()
    return {"answer": answer, "sources": sources, "found_answer": answer_found(answer)}


def stream_tokens(prompt: str):
    """Yields the model's answer piece by piece as Ollama produces it. Same
    model, same prompt, same options as ask() — only the delivery differs:
    the user sees words appear immediately instead of staring at a blank
    screen until the whole answer is finished."""
    for part in _client.generate(model=LLM_MODEL, prompt=prompt, options=_GEN_OPTIONS, stream=True):
        piece = part.get("response", "")
        if piece:
            yield piece

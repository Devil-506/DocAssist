"""
API. Run with:

    uvicorn app.main:app --reload

Open http://localhost:8000/docs for the interactive Swagger UI.

Everything except /health and /auth/login requires a Bearer session token,
obtained by POSTing the shared password to /auth/login. This is internal
company data — nothing else should be reachable without logging in.

Endpoint groups:
- /auth/login                — get a session token
- /ask, /health              — the core Q&A (every question is logged)
- /documents/*               — upload, list, delete, reindex-all
- /history, /analytics/*     — usage log, documentation-gap detection, CSV export
- /queries/{id}/feedback     — thumbs up/down on a past answer
"""
import csv
import json
import io
import os
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, UploadFile, File, Form, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from app.security import bounded_copy, UploadTooLarge, spreadsheet_safe
from app.config import MAX_UPLOAD_BYTES

logger = logging.getLogger(__name__)

from app.rag import ask as rag_ask
from app.rag import answer_found, prepare, stream_tokens
from app.config import CORS_ORIGINS, DOCS_DIR, LIVE_DB_ENABLED, SMALLTALK_ENABLED, TRUST_PROXY_HEADERS
from app import db
from app import smalltalk
from app.auth import create_token, require_auth, verify_password
from app.login_rate_limit import is_locked_out, record_failed_attempt, clear_attempts
from app.ingest_service import ingest_all, ingest_single_file, remove_document, safe_filename
from app.db_ingest import preview_source, sync_db_source, remove_db_source
from app.sql_agent import ask_live, LiveQueryDisabled
from app.sql_safety import UnsafeSQLError, validate_select_only


@asynccontextmanager
async def lifespan(_: FastAPI):
    os.makedirs(DOCS_DIR, exist_ok=True)
    db.init_db()
    yield


app = FastAPI(title="Company Doc Assistant", version="0.3.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---- auth ----------------------------------------------------------


class LoginRequest(BaseModel):
    password: str = Field(max_length=1024)


@app.get("/health")
def health():
    return {"ok": True}


def _client_ip(request: Request) -> str:
    """The identity the login rate limiter buckets on. Only trusts
    X-Forwarded-For when DOCASSIST_TRUST_PROXY_HEADERS says the deployment's
    own reverse proxy sets it (see config.py) — otherwise a client could
    just send a fresh X-Forwarded-For on every request to reset its own
    lockout for free."""
    if TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@app.post("/auth/login")
def login(req: LoginRequest, request: Request):
    ip = _client_ip(request)

    locked, retry_after = is_locked_out(ip)
    if locked:
        raise HTTPException(
            status_code=429,
            detail=f"Trop de tentatives. Réessayez dans {retry_after} secondes.",
            headers={"Retry-After": str(retry_after)},
        )

    if not verify_password(req.password):
        record_failed_attempt(ip)
        raise HTTPException(status_code=401, detail="Mot de passe incorrect")

    clear_attempts(ip)
    return {"token": create_token()}


# ---- core Q&A ----------------------------------------------------------


class HistoryTurn(BaseModel):
    role: str  # "user" | "assistant"
    content: str


class AskRequest(BaseModel):
    question: str = Field(max_length=12000)
    category: str | None = None
    # Recent conversation turns for follow-up questions ("et pour les
    # stagiaires ?"). Optional and capped server-side (HISTORY_TURNS /
    # HISTORY_TURN_CHARS in app/config.py) regardless of what's sent here
    # — a chatty or buggy client can't blow up the prompt size.
    history: list[HistoryTurn] | None = Field(default=None, max_length=100)


class Source(BaseModel):
    source: str
    page: int | None = None
    excerpt: str


class AskResponse(BaseModel):
    # None for small talk ("bonjour", "merci"): those are not logged, so
    # there is no history row to attach feedback to.
    id: int | None = None
    answer: str
    sources: list[Source]
    found_answer: bool
    smalltalk: bool = False


def _smalltalk_reply(question: str) -> str | None:
    """A natural reply if the message is pure small talk, else None. Never
    raises: a metadata hiccup must not turn "bonjour" into a 500."""
    if not SMALLTALK_ENABLED:
        return None
    try:
        doc_count = len(db.list_documents())
    except Exception:  # noqa: BLE001
        doc_count = 0
    return smalltalk.reply(question, doc_count)


@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest, _: None = Depends(require_auth)):
    question = req.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="question cannot be empty")

    chat = _smalltalk_reply(question)
    if chat is not None:
        return {"id": None, "answer": chat, "sources": [], "found_answer": True, "smalltalk": True}

    history = [turn.model_dump() for turn in req.history] if req.history else None
    try:
        result = rag_ask(question, category=req.category, history=history)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception:
        logger.exception("Question processing failed")
        raise HTTPException(status_code=500, detail="Failed to answer. Check server logs.")

    query_id = db.log_query(question, result["answer"], result["sources"], result["found_answer"])
    return {**result, "id": query_id}


def _ndjson(event: dict) -> str:
    return json.dumps(event, ensure_ascii=False) + "\n"


@app.post("/ask/stream")
def ask_stream(req: AskRequest, _: None = Depends(require_auth)):
    """Same question-answering as /ask, delivered as a stream of
    newline-delimited JSON events so the interface can show the answer as
    it is written:

        {"type": "sources", "sources": [...]}     once, first
        {"type": "token",   "text": "..."}        many
        {"type": "done",    "id": 12, "answer": "...", "found_answer": true}
        {"type": "error",   "detail": "..."}      only if generation fails

    Validation and retrieval happen BEFORE the stream opens, so an empty
    question or an empty index still returns a normal 400/503."""
    question = req.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="question cannot be empty")

    chat = _smalltalk_reply(question)
    if chat is not None:

        def chat_events():
            yield _ndjson({"type": "sources", "sources": []})
            yield _ndjson({"type": "token", "text": chat})
            yield _ndjson({"type": "done", "id": None, "answer": chat, "found_answer": True, "smalltalk": True})

        return StreamingResponse(
            chat_events(),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    history = [turn.model_dump() for turn in req.history] if req.history else None
    try:
        prompt, sources = prepare(question, category=req.category, history=history)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception:
        logger.exception("Question processing failed")
        raise HTTPException(status_code=500, detail="Failed to answer. Check server logs.")

    def events():
        yield _ndjson({"type": "sources", "sources": sources})
        pieces: list[str] = []
        try:
            for piece in stream_tokens(prompt):
                pieces.append(piece)
                yield _ndjson({"type": "token", "text": piece})
        except Exception as e:  # noqa: BLE001 — report to the client, don't crash the stream
            yield _ndjson({"type": "error", "detail": f"Failed to answer: {e}"})
            return
        answer = "".join(pieces).strip()
        found = answer_found(answer)
        query_id = db.log_query(question, answer, sources, found)
        yield _ndjson({"type": "done", "id": query_id, "answer": answer, "found_answer": found})

    return StreamingResponse(
        events(),
        media_type="application/x-ndjson",
        # No proxy/browser buffering: tokens must reach the user as they are produced.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---- documents ----------------------------------------------------------


class DocumentOut(BaseModel):
    id: int
    filename: str
    category: str
    chunk_count: int
    uploaded_at: float


@app.get("/documents", response_model=list[DocumentOut])
def get_documents(_: None = Depends(require_auth)):
    return db.list_documents()


@app.post("/documents/upload")
async def upload_document(
    file: UploadFile = File(...), category: str = Form("Non classé"), _: None = Depends(require_auth)
):
    try:
        filename = safe_filename(file.filename or "")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    ext = os.path.splitext(filename)[1].lower()
    if ext not in (".pdf", ".txt", ".md"):
        raise HTTPException(status_code=400, detail="Formats acceptés : .pdf, .txt, .md")

    dest_path = os.path.join(DOCS_DIR, filename)
    if os.path.exists(dest_path):
        raise HTTPException(status_code=409, detail=f"Un document nommé '{filename}' existe déjà.")

    # Exclusive creation prevents concurrent uploads from overwriting a file.
    created = False
    try:
        with open(dest_path, "xb") as target:
            created = True
            await run_in_threadpool(bounded_copy, file.file, target, MAX_UPLOAD_BYTES)
        result = await run_in_threadpool(ingest_single_file, dest_path, filename, category)
    except FileExistsError:
        raise HTTPException(status_code=409, detail="Ce document existe déjà.")
    except UploadTooLarge as e:
        if created:
            os.unlink(dest_path)
        raise HTTPException(status_code=413, detail=str(e))
    except ValueError as e:
        if created:
            os.unlink(dest_path)
        raise HTTPException(status_code=422, detail=str(e))
    except Exception:
        if created:
            os.unlink(dest_path)
        logger.exception("Document ingestion failed")
        raise HTTPException(status_code=500, detail="Échec de l'indexation.")
    finally:
        await file.close()

    return result


@app.delete("/documents/{filename}")
def delete_document(filename: str, _: None = Depends(require_auth)):
    try:
        removed = remove_document(filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "chunks_removed": removed}


@app.post("/documents/reindex")
def reindex(_: None = Depends(require_auth)):
    try:
        return ingest_all()
    except (FileNotFoundError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))


# ---- history / analytics -------------------------------------------------


@app.get("/history")
def get_history(limit: int = 50, _: None = Depends(require_auth)):
    return db.list_history(limit)


@app.get("/analytics/gaps")
def get_gaps(limit: int = 50, _: None = Depends(require_auth)):
    return db.list_gaps(limit)


@app.get("/analytics/gaps/export")
def export_gaps(_: None = Depends(require_auth)):
    gaps = db.list_gaps(limit=1000)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["question", "times_asked", "last_asked"])
    for g in gaps:
        writer.writerow([spreadsheet_safe(g["question"]), g["times_asked"], spreadsheet_safe(g["last_asked"])])
    buffer.seek(0)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=lacunes-documentaires.csv"},
    )


@app.get("/analytics/stats")
def get_stats(_: None = Depends(require_auth)):
    return db.stats()


@app.get("/capabilities")
def capabilities(_: None = Depends(require_auth)):
    """So the frontend knows whether to even show the live-query mode —
    it should never appear as an option unless the backend actually has
    it configured and enabled."""
    return {"live_db_enabled": LIVE_DB_ENABLED, "streaming": True}


class FeedbackRequest(BaseModel):
    vote: str  # "up" | "down"


@app.post("/queries/{query_id}/feedback")
def feedback(query_id: int, req: FeedbackRequest, _: None = Depends(require_auth)):
    if req.vote not in ("up", "down"):
        raise HTTPException(status_code=400, detail="vote must be 'up' or 'down'")
    ok = db.set_feedback(query_id, req.vote)
    if not ok:
        raise HTTPException(status_code=404, detail="Query not found")
    return {"ok": True}


# ---- Mode A: database snapshot ingestion ---------------------------------


class DbSourceCreate(BaseModel):
    name: str
    sql_query: str
    category: str = "Base de données"


@app.get("/db-sources")
def list_db_sources(_: None = Depends(require_auth)):
    return db.list_db_sources()


@app.post("/db-sources/preview")
def preview_db_source(req: DbSourceCreate, _: None = Depends(require_auth)):
    try:
        return preview_source(req.sql_query)
    except UnsafeSQLError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/db-sources")
def create_db_source(req: DbSourceCreate, _: None = Depends(require_auth)):
    try:
        validate_select_only(req.sql_query)
    except UnsafeSQLError as e:
        raise HTTPException(status_code=400, detail=str(e))
    source_id = db.add_db_source(req.name, req.sql_query, req.category)
    try:
        result = sync_db_source(source_id)
    except Exception as e:
        db.delete_db_source(source_id)
        raise HTTPException(status_code=500, detail=f"Échec de la synchronisation initiale : {e}")
    return {"id": source_id, **result}


@app.post("/db-sources/{source_id}/sync")
def resync_db_source(source_id: int, _: None = Depends(require_auth)):
    try:
        return sync_db_source(source_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/db-sources/{source_id}")
def delete_db_source_route(source_id: int, _: None = Depends(require_auth)):
    remove_db_source(source_id)
    return {"ok": True}


# ---- Mode B: live guarded query -------------------------------------------


class LiveAskRequest(BaseModel):
    question: str = Field(max_length=12000)


@app.post("/ask/live")
def ask_live_route(req: LiveAskRequest, _: None = Depends(require_auth)):
    question = req.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="question cannot be empty")
    try:
        return ask_live(question)
    except LiveQueryDisabled as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Échec : {e}")

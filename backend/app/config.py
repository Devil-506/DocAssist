"""
Central configuration. Change these once here rather than hunting through
the codebase — that's the whole point of this file existing.

Loads a .env file if present (local dev convenience). On a real cloud
deployment (Render, Railway, Fly, etc.) you won't have a .env file at all —
you'll set these as actual environment variables/secrets in the platform's
dashboard, and this same code picks them up identically, since
os.environ.get() doesn't care where a variable came from.

Every setting here can be overridden via an env var of the same name
(shown in the comment above each one) — nothing below needs editing by
hand if you're just changing a password or a model; edit your .env
instead (see .env.example) and this file picks it up automatically.
"""
import os
from dotenv import load_dotenv

load_dotenv()


# =============================================================================
# PASSWORD & LOGIN — change these before anyone but you uses this
# =============================================================================
# ADMIN_PASSWORD is the one shared password checked at /auth/login. To
# change it: edit DOCASSIST_ADMIN_PASSWORD in your .env file (or your
# platform's environment variables in production) and restart the
# backend — no code change needed. There is nothing else to touch.
ADMIN_PASSWORD = os.environ.get("DOCASSIST_ADMIN_PASSWORD", "changeme")

# Signs session tokens issued after a successful login. Change this at the
# same time as the password in any real deployment — both are secrets.
SESSION_SECRET = os.environ.get("DOCASSIST_SESSION_SECRET", "dev-secret-change-in-production")

# How long a login session stays valid before requiring a fresh login.
TOKEN_TTL_SECONDS = int(os.environ.get("DOCASSIST_TOKEN_TTL_SECONDS", str(60 * 60 * 12)))  # 12h

# Login rate limiting is keyed by client IP. By default that's the TCP
# peer address, which is correct for a direct connection but is the
# *proxy's* address for every user once this sits behind nginx/a load
# balancer — meaning 5 failed logins from any one person would lock out
# the entire team. Only set this to true if the reverse proxy in front of
# this app is configured to set X-Forwarded-For itself (overwriting, not
# appending to, any value a client sends) — otherwise a client can forge
# that header to pick its own rate-limit bucket and dodge the lockout
# entirely. Off by default: a shared-IP lockout is a usability problem;
# a forgeable identity is a security one.
TRUST_PROXY_HEADERS = os.environ.get("DOCASSIST_TRUST_PROXY_HEADERS", "false").lower() == "true"


# =============================================================================
# MODELS — change which Ollama models this uses
# =============================================================================
# The model that actually writes answers. Swap freely for anything you've
# pulled with `ollama pull <name>` — bigger/newer generally means better
# answers but slower and more RAM; start here and adjust once you see real
# answers on your real documents.
LLM_MODEL = os.environ.get("DOCASSIST_LLM_MODEL", "llama3.2:3b")

# The model that turns text into vectors for search. If you change this,
# wipe data/chroma and re-run ingest.py — vectors from two different
# embedding models aren't comparable, and mixing them silently breaks
# retrieval quality without throwing an error.
EMBED_MODEL = os.environ.get("DOCASSIST_EMBED_MODEL", "nomic-embed-text")

# Where Ollama itself is reachable. Default is right when everything runs
# on one machine. On a cloud deployment where Ollama runs as its own
# service/container, point this at that address instead (e.g.
# http://ollama:11434 in docker-compose).
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")


# =============================================================================
# STORAGE — where documents, vectors, and metadata live on disk
# =============================================================================
DOCS_DIR = os.environ.get("DOCASSIST_DOCS_DIR", "data/docs")
CHROMA_DIR = os.environ.get("DOCASSIST_CHROMA_DIR", "data/chroma")
COLLECTION_NAME = "company_docs"

# The metadata database: document list, query history, analytics,
# database-source configs. Separate from CHROMA_DIR, which only holds
# vectors — this is a plain SQLite file.
DB_PATH = os.environ.get("DOCASSIST_DB_PATH", "data/docassist.db")


# =============================================================================
# RETRIEVAL TUNING — how documents get split and searched
# =============================================================================
# ~1000 chars is a reasonable starting point for prose; tune down for
# dense technical docs, up for narrative text. Overlap keeps context from
# being severed exactly at a chunk boundary.
CHUNK_SIZE = int(os.environ.get("DOCASSIST_CHUNK_SIZE", "1000"))
CHUNK_OVERLAP = int(os.environ.get("DOCASSIST_CHUNK_OVERLAP", "150"))

# How many chunks get retrieved per question and handed to the LLM as context.
TOP_K = int(os.environ.get("DOCASSIST_TOP_K", "4"))

# Conversation memory: how many previous messages (user + assistant,
# counted together) get considered when answering a follow-up question,
# and how many characters of each are kept. More history = better
# follow-ups but a longer prompt (slower on a local model). The server
# enforces these caps no matter what the client sends.
HISTORY_TURNS = int(os.environ.get("DOCASSIST_HISTORY_TURNS", "6"))
HISTORY_TURN_CHARS = int(os.environ.get("DOCASSIST_HISTORY_TURN_CHARS", "800"))


# =============================================================================
# CORS — which frontend origins may call this API from a browser
# =============================================================================
# Comma-separated, e.g. "https://docassist.mts.tn,http://localhost:5173".
# "*" is fine for local development only — set this explicitly before
# deploying anywhere reachable beyond your own machine. A wildcard origin
# on a public API is a real gap, not a formality.
_cors_raw = os.environ.get("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
CORS_ORIGINS = ["*"] if _cors_raw.strip() == "*" else [o.strip() for o in _cors_raw.split(",") if o.strip()]


# =============================================================================
# DATABASE FEATURES — two independent, optional modes (see backend README)
# =============================================================================

# Mode A, snapshot ingestion: a SQLAlchemy connection string to a database
# whose rows you want to make searchable, e.g.
# "postgresql://user:pass@host/dbname" or "sqlite:///path/to/file.db".
# Leave unset to disable this feature entirely.
DB_INGEST_URL = os.environ.get("DOCASSIST_DB_INGEST_URL", "")

# Mode B, live query: OFF by default on purpose — this lets the model
# generate and execute SQL against a real database. Both of these must be
# set for it to do anything:
LIVE_DB_ENABLED = os.environ.get("DOCASSIST_LIVE_DB_ENABLED", "false").lower() == "true"
LIVE_DB_URL = os.environ.get("DOCASSIST_LIVE_DB_URL", "")
# Strongly recommended: point LIVE_DB_URL at a read-only database user,
# not an admin account — the query validator blocks non-SELECT
# statements, but a read-only DB role is a second, independent layer of
# protection that doesn't depend on this application's code being
# bug-free.

# Comma-separated allowlist of tables the live-query mode may ever touch
# or even know exist. A question that would require any other table gets
# refused before a single query is generated — the model is never shown a
# schema it isn't allowed to query.
_live_tables_raw = os.environ.get("DOCASSIST_LIVE_DB_ALLOWED_TABLES", "")
LIVE_DB_ALLOWED_TABLES = [t.strip() for t in _live_tables_raw.split(",") if t.strip()]

LIVE_DB_ROW_LIMIT = int(os.environ.get("DOCASSIST_LIVE_DB_ROW_LIMIT", "50"))
LIVE_DB_TIMEOUT_SECONDS = int(os.environ.get("DOCASSIST_LIVE_DB_TIMEOUT_SECONDS", "10"))


# =============================================================================
# ANSWER LENGTH — keeps a small local model from rambling (and from being slow)
# =============================================================================
# Hard cap on how many tokens the model may generate per answer. A local
# model on a modest GPU produces a few tokens per second, so an unbounded
# answer is the single biggest source of "it's slow". The prompt already
# asks for concise answers; this is the safety net. Raise it if you see
# answers cut off mid-sentence.
MAX_ANSWER_TOKENS = int(os.environ.get("DOCASSIST_MAX_ANSWER_TOKENS", "512"))


# =============================================================================
# OCR — reading scanned PDFs (OPTIONAL, OFF by default)
# =============================================================================
# Many equipment manuals are scanned images with no text layer; without OCR
# they index as empty. OCR is deliberately opt-in because it needs extra
# software (Tesseract) and costs CPU time at ingestion — it NEVER runs at
# question time, so it cannot slow down answers. It only touches PDF pages
# that have no text, never pages that already have it.
OCR_ENABLED = os.environ.get("DOCASSIST_OCR_ENABLED", "false").lower() == "true"
# Tesseract language codes, "+"-joined: French first, then English.
OCR_LANG = os.environ.get("DOCASSIST_OCR_LANG", "fra+eng")
# Render resolution. 200 is a good speed/accuracy balance; 300 is more
# accurate on small print but ~2x slower and heavier on memory.
OCR_DPI = int(os.environ.get("DOCASSIST_OCR_DPI", "200"))
# Safety cap: at most this many pages are OCR'd per document, so one huge
# scanned manual can't freeze the machine for an hour. 0 = no cap.
OCR_MAX_PAGES = int(os.environ.get("DOCASSIST_OCR_MAX_PAGES", "40"))
# Full path to tesseract.exe if it's not on PATH. Typical Windows value:
#   C:\Program Files\Tesseract-OCR\tesseract.exe
TESSERACT_CMD = os.environ.get("DOCASSIST_TESSERACT_CMD", "")


# =============================================================================
# SMALL TALK — greetings, thanks, "who are you?" (answered without the model)
# =============================================================================
# Messages that are not questions about the documents ("bonjour", "merci",
# "tu peux faire quoi ?") get a natural reply instantly, without searching
# the documents or calling the model — so they are free, they work even if
# Ollama is down, and they are never counted as "documentation gaps".
# Anything containing a real question still goes through the normal
# document search. Set to false to send everything to the document search.
SMALLTALK_ENABLED = os.environ.get("DOCASSIST_SMALLTALK_ENABLED", "true").lower() == "true"

# Deployment guard: local mode is intentionally explicit and must not be exposed.
APP_ENV = os.environ.get('DOCASSIST_ENV', 'development').lower()
MAX_UPLOAD_BYTES = int(os.environ.get('DOCASSIST_MAX_UPLOAD_BYTES', str(20 * 1024 * 1024)))
if APP_ENV not in ('development', 'production') or MAX_UPLOAD_BYTES <= 0:
    raise ValueError('Invalid DOCASSIST_ENV or upload size limit.')
if APP_ENV == 'production':
    from app.security import validate_production
    validate_production(ADMIN_PASSWORD, SESSION_SECRET, CORS_ORIGINS, TOKEN_TTL_SECONDS,
                        LIVE_DB_ENABLED, LIVE_DB_URL, LIVE_DB_ALLOWED_TABLES)

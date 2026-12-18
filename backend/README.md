# Company Doc Assistant (prototype)

Ask questions in plain language, get answers grounded in your company's own
documents — with sources cited and the exact excerpt shown, so nothing is a
black-box guess. Runs entirely locally via Ollama; no data leaves your
machine. Beyond Q&A, it also manages the document library itself and
tracks what questions your documentation *fails* to answer — something a
generic hosted AI chatbot structurally cannot do, since it isn't grounded
in your company's documents at all.

Two sample documents are included so you can see it working immediately.
Swap them for real company documents whenever you're ready — same process,
or use the upload feature described below.

## How it works

```
data/docs/*.pdf,.txt,.md
        │
        ▼  ingest.py (full rebuild) OR /documents/upload (single file)
   chunk → embed → store in Chroma (data/chroma/, local vector database)
                          │              also recorded in data/docassist.db
                          │              (filename, chunk count, category)
Question ──────────────►  │  (embedded the same way, then matched against
                          │   the stored chunks)
                          ▼
                 top-k most relevant chunks
                          │
                          ▼
        prompt: "answer ONLY from these excerpts"
                          │
                          ▼
                 Ollama (local LLM) → answer + which
                 documents it came from + the exact excerpt
                          │
                          ▼
        every question logged to data/docassist.db, including
        whether an answer was found — this is what powers the
        gap-analysis dashboard
```

This is retrieval-augmented generation (RAG) — the model's own knowledge
isn't what's being tapped here, it's just following instructions to answer
from what it's handed. That's deliberate: it's what makes the answers
grounded instead of hallucinated, and it's why you don't need to fine-tune
anything.

## API endpoints

Everything except `/health` and `/auth/login` requires
`Authorization: Bearer <token>`, obtained by POSTing the shared password to
`/auth/login`. This is internal company data — nothing else is reachable
without logging in.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | liveness check (no auth) |
| POST | `/auth/login` | exchange the shared password for a session token (no auth) |
| POST | `/ask` | ask a question; optional `category` to scope search; logs it and returns an answer + sources + excerpts |
| POST | `/ask/stream` | same as `/ask`, but the answer arrives word by word (newline-delimited JSON events: `sources`, `token`…, `done`) — what the chat interface uses |
| GET | `/documents` | list indexed documents with metadata |
| POST | `/documents/upload` | add ONE new document (with a category) without a full reindex |
| DELETE | `/documents/{filename}` | remove a document from the index and disk |
| POST | `/documents/reindex` | full rebuild from everything in `data/docs/` |
| GET | `/history` | recent question/answer log |
| GET | `/analytics/gaps` | questions that found NO answer, grouped and counted |
| GET | `/analytics/gaps/export` | same, as a downloadable CSV |
| GET | `/analytics/stats` | totals: questions asked, unanswered, feedback |
| POST | `/queries/{id}/feedback` | record a 👍/👎 on a past answer |
| GET | `/capabilities` | tells the frontend whether live-query mode is available |
| GET/POST | `/db-sources` | Mode A: list / create a database snapshot source |
| POST | `/db-sources/preview` | Mode A: preview a query's results before indexing |
| POST | `/db-sources/{id}/sync` | Mode A: re-run a source's query and reindex |
| DELETE | `/db-sources/{id}` | Mode A: remove a source and its indexed content |
| POST | `/ask/live` | Mode B: ask a question answered by live SQL (see below) |

## Database features — two modes, two risk levels

Both let the assistant answer from database content instead of (or
alongside) documents. They are architecturally separate on purpose —
sharing code between them would mean a bug in the safer mode's code could
affect the riskier one.

### Mode A — snapshot ingestion (safe, recommended default)

You configure a named SQL query once; its results get converted to text
and indexed exactly like a PDF — same citations, same retrieval, same
"answer only from what's indexed" grounding. Nothing here executes SQL at
question-answering time; sync happens only when you (or an admin) click
"Créer et indexer" / "Resynchroniser".

Setup: set `DOCASSIST_DB_INGEST_URL` to a SQLAlchemy connection string,
then use the "Sources base de données" panel in the Bibliothèque tab, or:

```
POST /db-sources  {"name": "etat_equipements", "sql_query": "SELECT ... FROM equipment", "category": "Maintenance"}
```

The query is validated as a single read-only `SELECT` before it's ever run
(see `app/sql_safety.py`).

### Mode B — live query (powerful, off by default, real risk if misconfigured)

The model translates a question into SQL and it actually executes against
a real database, every time. This is meaningfully more capable (always
current data, no reindexing) and meaningfully riskier (the model is
generating code that runs). It is OFF by default and stays off until
**both** of these are true:

```
DOCASSIST_LIVE_DB_ENABLED=true
DOCASSIST_LIVE_DB_URL=<connection string>
DOCASSIST_LIVE_DB_ALLOWED_TABLES=equipment,maintenance_log   # comma-separated
```

What actually protects you, in order of how much you should trust each one:

1. **A read-only database user.** This is the real boundary. Point
   `DOCASSIST_LIVE_DB_URL` at a DB role that only has `SELECT` granted —
   full stop. Everything below is defense-in-depth on top of this, not a
   substitute for it.
2. **The table allowlist.** The model is only ever shown the schema of
   tables in `DOCASSIST_LIVE_DB_ALLOWED_TABLES` — it cannot query, or even
   know about, anything else. I tested this directly: simulated a model
   that successfully generates `SELECT username, password_hash FROM
   users` against a table deliberately left off the allowlist, and
   confirmed the query is refused before execution, with the refusal
   (and the rejected SQL) logged and shown back to the user.
3. **`app/sql_safety.py`'s validator.** Single statement, `SELECT` only,
   no forbidden keywords (`DROP`, `DELETE`, `ATTACH`, etc.), no SQL
   comments (a common way to smuggle a second statement past naive
   checks). Stress-tested against 14 injection patterns including
   stacked statements, disguised writes, and comment smuggling.
4. **Row limit and timeout.** Bounds how much a slow or accidentally
   expensive query can cost you, whether or not it's malicious.
5. **Full transparency.** Every answer shows the exact SQL that ran and
   the raw rows — nothing is a black box. Every attempt, blocked or not,
   is logged (`live_query_log` table) for audit.

**Known limitation, stated plainly:** the validator's keyword-based checks
don't catch a resource-exhaustion query that uses no forbidden keyword at
all (e.g. `SELECT pg_sleep(10)` on Postgres, or an expensive unindexed
join). The row limit and timeout are the actual mitigation for that class
of problem, not the keyword filter — don't rely on the filter alone.

## Setup

**1. Install Ollama** (if you haven't): https://ollama.com/download

**2. Pull the two models this uses:**

```bash
ollama pull llama3.2:3b
ollama pull nomic-embed-text
```

(Ollama needs to be running in the background — it usually starts
automatically after install; if not, run `ollama serve`.)

**3. Python environment:**

```bash
python3 -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

**4. Index the sample documents:**

```bash
python ingest.py
```

You should see it index a handful of chunks and finish in a couple seconds
(embedding is fast; it's the LLM generation step that's slower).

**5. Start the API:**

```bash
uvicorn app.main:app --reload
```

**6. Ask a question:**

Open http://localhost:8000/docs for an interactive API UI, or run the real
frontend (see `../frontend/README.md`):

```bash
cd ../frontend
npm install && npm run dev
```

The frontend is a separate Vite + React app — it only talks to this
backend over HTTP, no shared code. This backend's CORS is wide open
(`allow_origins=["*"]`) for local development; tighten it to the
frontend's real origin before deploying either publicly.

**7. Run the evaluation benchmark:**

```bash
python evaluate.py
```

This runs the test questions in `eval/questions.json` against the live API
and reports: accuracy on questions whose answer is in the documents, how
often out-of-scope questions are correctly refused, whether the **right
source document** was cited, and response times — total and
time-to-first-word (what streaming improves). Results are also saved to
`eval/results/` as a CSV (opens in Excel) and a Markdown report, ready to
paste into a report. Edit `eval/questions.json` to match the documents you
actually index (the shipped file matches the two sample documents).
Options: `--cases other.json`, `--no-stream`, `--no-save`.

The first question can be slow while the model loads into memory; that is
normal and does not mean a failure.

## OCR — reading scanned PDFs (optional, off by default)

Without OCR, a scanned PDF (an image of a page, no text layer) indexes as
empty. OCR is opt-in because it needs extra software and uses CPU at
**ingestion time only** — it never runs when a question is asked, so it
cannot slow down answers. It only processes pages that have no text (pages
with real text are never re-read), one page at a time, capped per document.

Install (Windows):

1. Install **Tesseract** (the "UB Mannheim" Windows installer). In the
   installer, under *Additional language data*, tick **French**.
2. `pip install -r requirements-ocr.txt` (inside your venv)
3. In `.env`:
   ```
   DOCASSIST_OCR_ENABLED=true
   DOCASSIST_TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe
   ```
4. Restart the backend, then upload the scanned PDF again (or run
   `python ingest.py`).

If OCR is enabled but the software is missing, ingestion does not crash:
the scanned pages are simply skipped, with a clear message. Not included in
the Docker image by default (it would make the image much larger).

## Swapping in real company documents

1. Delete or keep the sample files in `data/docs/` (your call).
2. Drop real PDFs/txt/md files into `data/docs/`.
3. Re-run `python ingest.py` — this rebuilds the index from scratch, so it
   picks up everything currently in `data/docs/`, including removals.

## Known limitations (say these out loud in your presentation — it builds credibility, not weakens it)

- **Scanned/image-only PDFs need OCR.** `pypdf` extracts real text; a
  scanned page has no text layer. OCR is supported but optional and off by
  default (see the OCR section) — and OCR quality depends on scan quality:
  skewed, faint or handwritten pages read poorly.
- **Small local models are meaningfully weaker than hosted frontier
  models** at nuanced reasoning. For narrow "find this fact in our docs"
  questions they're genuinely good; don't oversell it as general-purpose
  smart.
- **No access control.** Anyone who can reach this API can ask about
  anything in `data/docs/`. Fine for a prototype; before real use, decide
  whether some documents need to be restricted to certain people, and
  build that in before it's relied on.
- **Single shared password, not per-user accounts.** Good enough to keep
  the tool from being wide open to anyone with the URL, but everyone who
  logs in looks identical in the history/feedback log — there's no "who
  asked this" or per-user permissions. Real multi-user accounts would
  replace `app/auth.py`'s single-password check with a real users table;
  nothing else in the app needs to change, since everything else only
  cares whether a request is authenticated, not who it's from.
- **Full reindex (`ingest.py` / "Réindexer tout") rebuilds everything from
  scratch.** Fine at this document-set size. For adding documents one at a
  time without rebuilding, use `/documents/upload` instead — that's the
  actual point of having both paths.
- **Full reindex loses per-file categories.** `/documents/reindex` rebuilds
  the metadata table from scratch and doesn't know what category you'd
  assigned each file before — uploads via `/documents/upload` keep their
  category, full reindexes reset everything to "Non classé". Worth fixing
  before this matters at real scale (store category assignments separately
  from the ingestion pass).
- **The gap-analysis dashboard groups by exact question text.** Two
  phrasings of the same underlying question ("télétravail combien de
  jours" vs "combien de jours de télétravail") count as two different
  gaps, not one. Semantic clustering of similar questions would be the
  natural next step, not implemented here.
- **Chunking is a simple character-based sliding window.** If you notice
  answers missing obvious context, this — not the model — is usually the
  first thing to improve (e.g. chunk on paragraph boundaries instead).

## Login security

5 failed login attempts from the same IP within 5 minutes locks out
further attempts — including correct-password ones, deliberately: a
lockout that resets the moment someone finally guesses right would just
give an attacker unlimited tries with extra steps. In-memory, so it's
correct for a single backend instance; same caveat as the other in-memory
state in this project if you ever scale horizontally.

## Automated tests

```
pip install -r requirements.txt
pytest
```

176 tests, no real Ollama or database needed — everything is mocked and
runs against isolated temp directories, so it's safe to run repeatedly
and fast (~3 seconds). Covers:

- Core Q&A: grounded answers with citations, category filtering, gap
  detection, history logging
- Document management: upload, duplicate rejection, delete, unsupported
  file types
- Auth: login success/failure, protected routes reject without a token
- **`app/sql_safety.py`**: 18 tests covering the injection patterns this
  project's two database modes depend on for safety
- **Mode B (live query)**: including the adversarial test that matters
  most — a simulated model that successfully generates a query against a
  forbidden table, confirming it's refused before execution, shown
  transparently in the response, and logged. I verified this test is
  actually meaningful, not just passing by construction: temporarily
  disabled the validation call in `app/sql_agent.py` and confirmed the
  test goes red, then restored it and confirmed it goes green again.
- Mode A (snapshot ingestion): preview, create, sync, delete, malicious
  query rejection at admin-configuration time
- **Streaming** (`/ask/stream`): event order, reassembly into the exact
  answer, single logging, errors before and during the stream
- **OCR**: off by default, only pages without text, page cap, graceful when
  the software is missing (plus one real OCR run, skipped automatically
  where Tesseract isn't installed)
- **Small talk**: greetings/thanks/"who are you" answered instantly without the model, never logged as gaps, and real questions never swallowed
- **Evaluation scoring**: pass/fail rules, source check, summary metrics

If you touch `app/sql_agent.py`, `app/sql_safety.py`, or `app/auth.py`,
run this before trusting the change — those are the files where a subtle
mistake has real consequences, not just a wrong answer.

## Tuning knobs (all in `app/config.py`)

- `MAX_ANSWER_TOKENS` — hard cap on answer length (default 512). The
  cheapest way to keep a small local model fast; raise it if answers get
  cut off mid-sentence.
- `OCR_*` — see the OCR section (all off/conservative by default).
- `LLM_MODEL` — try a bigger model if answers feel shallow and your
  hardware can take it; try a smaller one if it's too slow.
- `CHUNK_SIZE` / `CHUNK_OVERLAP` — smaller chunks = more precise retrieval
  but less context per chunk; tune based on what your real documents look
  like.
- `TOP_K` — how many chunks get handed to the model per question. Higher
  gives more context but dilutes relevance and costs more generation time.

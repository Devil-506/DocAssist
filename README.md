# DocAssist — Separated Frontend + Backend

![CI](https://github.com/Devil-506/DocAssist/actions/workflows/ci.yml/badge.svg)

**Habib Lahmar · Biomedical engineering**

[Public retrieval laboratory](https://habib-docassist-lab.vercel.app) · [GitHub Actions](https://github.com/Devil-506/DocAssist/actions)

The separate `demo/` directory is a browser-only lexical retrieval experiment using the example policies. It is not the full Ollama/ChromaDB system, which runs locally using the instructions below. No patient data or clinical validation.

```
backend/    Python + FastAPI. Owns Ollama, ChromaDB, document ingestion,
            the /ask and /health endpoints, and the evaluation harness.
frontend/   Vite + React + TypeScript. Owns only the chat UI. Talks to
            the backend purely over HTTP — no shared code, no coupling.
```

Split into two git repos with zero rework if you want — just `git init`
inside each folder.

## What's actually in it now

Not just a chat window — a real internal tool:

- **Chat** — grounded Q&A, **streamed word by word** as the model writes
  it, with cited, clickable-to-preview excerpts,
  per-answer 👍/👎 feedback, and a category filter to scope search (e.g.
  "only search Sécurité documents").
- **Bibliothèque (Library)** — upload new documents (with a category)
  straight from the browser, no command line; list, delete, full reindex.
- **Tableau de bord (Dashboard)** — live stats, a documentation-gap list
  you can export as CSV for a manager to act on, and recent history.
- **Evaluation** — `python evaluate.py` measures accuracy, correct
  refusals, source correctness and response times on a question file, and
  saves a CSV + Markdown report.
- **OCR (optional)** — scanned PDFs can be read too; off by default, see
  the backend README.
- **Login** — the whole tool sits behind a shared password and signed
  session tokens. Nothing here is reachable without logging in, which
  matters given it's internal company data.

## Why this split, concretely

- The backend can be redeployed, restarted, or moved to a different
  machine (e.g. one with a GPU for Ollama) without touching the frontend.
- The frontend is a plain static site once built — deployable to any
  static host, with zero Python runtime needed where it's served from.
- Anyone could point a completely different frontend (a CLI, a Slack bot,
  another team's app) at the same backend without changing a line of it.
- It mirrors how a real internal tool at a company would actually be
  built and deployed, not just prototyped — which is worth mentioning in
  your report as a deliberate architecture decision, not a default.

## Running it locally

```bash
# 1. Backend
cd backend
cp .env.example .env        # review CORS_ORIGINS, and SET A REAL PASSWORD
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
ollama pull llama3.2:3b
ollama pull nomic-embed-text
python ingest.py
uvicorn app.main:app --reload   # http://localhost:8000
```

⚠️ Set `DOCASSIST_ADMIN_PASSWORD` and `DOCASSIST_SESSION_SECRET` in your
`.env` to real values before anyone but you can reach this — the defaults
(`changeme` / `dev-secret-change-in-production`) are exactly what they
sound like.

```bash
# 2. Frontend (separate terminal)
cd frontend
cp .env.example .env        # set VITE_API_URL if backend isn't on :8000
npm install
npm run dev   # http://localhost:5173
```

Open http://localhost:5173, log in with the password you set, and that's
the real tool — talking to your locally-running backend and locally-running
model.

## Environment variables and security

Nothing sensitive is hardcoded anymore. Both services read their config
from environment variables (`.env` locally, real platform secrets in the
cloud):

- **`DOCASSIST_ADMIN_PASSWORD` / `DOCASSIST_SESSION_SECRET`** (backend) —
  the whole app is behind a login now. Both default to obviously-fake
  local-dev values; treat leaving either at its default in a real
  deployment the same as leaving `CORS_ORIGINS` wide open.
- **`CORS_ORIGINS`** (backend) — this is the one that actually matters for
  security. It was a wildcard (`*`) before, meaning literally any website
  could call your API from a browser. It now defaults to
  `http://localhost:5173` for local dev; **set it to your real deployed
  frontend's exact URL** before putting this anywhere reachable beyond your
  own machine. A wildcard on a public API is a real gap, not a formality —
  don't ship it that way.
- **`OLLAMA_HOST`** (backend) — lets Ollama run somewhere other than
  `localhost`, which you'll need the moment backend and Ollama aren't on
  the same machine (e.g. a cloud deployment where Ollama runs in its own
  container/service, possibly one with a GPU).
- **`VITE_API_URL`** (frontend) — baked into the frontend's build at build
  time (that's how Vite env vars work), not read at runtime. If you change
  it, you must rebuild the frontend, not just restart it.

Neither `.env` file is committed (both are gitignored) — copy the
`.env.example` in each folder and fill in real values per environment.

## Deploying to a cloud platform

```bash
docker compose up --build
```

builds and runs both services together locally as a first check. Note:
**Ollama itself isn't in the compose file** — it needs real compute (ideally
a GPU) and a multi-gigabyte model download, which doesn't belong in an
app container that rebuilds often. Run Ollama on the host, or as its own
managed service, and point `OLLAMA_HOST` at it.

For an actual cloud deployment, most platforms (Render, Railway, Fly.io,
etc.) want each service deployed separately rather than reading
`docker-compose.yml` directly — same pattern as the MedFleet project if
you've seen that one: backend as one Docker-based web service, frontend
as a static site build. Set `CORS_ORIGINS` and `VITE_API_URL` to each
other's real deployed URLs once both exist — same chicken-and-egg order as
before: deploy the backend first, get its URL, then build the frontend
pointed at it.

I haven't run these Dockerfiles through an actual `docker build` myself in
this environment (no Docker available here) — they follow standard,
tested conventions, but run `docker compose build` yourself before
trusting them fully, the same honest caveat as the rest of this project.

## Continuous integration

`.github/workflows/ci.yml` runs on every push/PR to `main`: the full
50-test backend suite (no Ollama or real database needed — everything's
mocked), the 48-test frontend suite, a frontend typecheck, and a
production build. Two independent jobs, matching the real architecture —
a backend-only change doesn't wait on a Node install, and vice versa.

I validated this without push access to a real GitHub repo by doing the
next best thing: parsed the YAML to confirm it's syntactically valid,
then reproduced each job's exact steps, **in the exact order they run**,
by hand in a clean environment (a fresh Python venv for the backend, a
genuine `npm ci` for the frontend). Running each step in isolation wasn't
enough to trust — doing that first actually hid a real bug (`global.fetch`
passed under Vitest alone but broke the typecheck/build steps that run
after it in the same job), which only running the full sequence in order
caught.

## What to screenshot for your report

Once both are running with your real MTDS documents indexed, this is the
moment worth a figure in Chapter 4: a real multi-turn conversation with
chat bubbles and cited sources, not a curl command in a terminal.

## Security and deployment hardening (December 2026)

- For Docker, copy the root `.env.example` to `.env`, set an independent strong password and random session secret, then run `docker compose up --build`. Ports are bound to loopback by default; Linux hosts can resolve `host.docker.internal` via host-gateway. Ollama must be installed separately and reachable from the backend.
- For any Internet-facing deployment set `DOCASSIST_ENV=production`, configure HTTPS CORS origins and independent credentials. Startup rejects unsafe production configuration. The shared-password design remains appropriate only for a trusted single team; per-user authorization, TLS, secret management, persistent storage, request-body limits at the reverse proxy, and security review are required before sensitive use.
- File copying is capped at 20 MiB by default, with exclusive creation and cleanup on failure. Configure the reverse proxy request-body limit independently; the multipart parser may spool uploads before application-level copying. Document indexing is offloaded from the async event loop. Index/metadata updates are not yet transactional.
- Health requests time out after five seconds; session signature/password comparison handles Unicode; production CORS rejects wildcard origins.
- Verify the isolated security checks with `cd backend && python -m unittest tests.test_deployment_security -v`. Run the full backend/frontend suites in CI after installing dependencies.

Validation in this maintenance environment: four isolated security tests and Python compilation passed. Full dependency-based tests, browser interactions, real Ollama inference and clinical/security validation remain unverified.

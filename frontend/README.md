# DocAssist Frontend

Real separated frontend: a Vite + React + TypeScript app, no coupling to the
backend's code. Talks to the backend purely over HTTP (`fetch`), same as
any external client would.

## Components

- **`ChatBubble.tsx`** — the reusable message component. Purely
  presentational: given a role, text, status, sources, and feedback state,
  it renders itself and reports clicks (feedback vote, excerpt toggle)
  upward via callbacks. Knows nothing about fetching.
- **`ChatWindow.tsx`** — owns the conversation state (messages, which
  backend query id maps to which message), the composer, and calls the
  API. Renders a list of `ChatBubble`s.
- **`Library.tsx`** — document management: upload (with category), list
  with metadata, delete, full reindex. This is what makes the tool
  self-service rather than requiring someone to SSH in and run a script
  every time a document changes.
- **`Dashboard.tsx`** — the documentation-gap finder: live stats, the list
  of questions the system couldn't answer (grouped and counted — a
  repeated unanswered question is a real signal, not noise), and recent
  history with feedback shown inline.
- **`StatusBar.tsx`** — connection indicator + tucked-away API URL setting.
- **`lib/api.ts`** — the only file that knows the backend's HTTP contract.

## Why this is more than "a chatbot"

A generic hosted AI assistant can answer questions, but it can't:
- persist and manage a specific set of company documents you control
- tell you which questions your documentation *fails* to answer (the
  gaps dashboard) — this is the closest thing to a feedback loop for
  improving your actual documentation, and no generic chatbot can offer
  it since it isn't grounded in your documents to begin with
- let a non-technical colleague add a new PDF themselves, no command line
- show you the literal excerpt an answer came from, so you can verify it
  rather than trust it blindly

## Setup

```bash
cp .env.example .env      # set VITE_API_URL if your backend isn't on :8000
npm install
npm run dev                # http://localhost:5173
```

Make sure the backend (`../backend`) is running first — see its own
README for setup (Ollama, ingestion, `uvicorn app.main:app`).

## Build & deploy

```bash
npm run build       # outputs static files to dist/
```

Or containerized:

```bash
docker build -t docassist-frontend .
docker run -p 8080:80 docassist-frontend
```

Deploy `dist/` anywhere that serves static files. Since this is a pure SPA
with no client-side routing (single screen), there's no server-side
rewrite rule needed, unlike apps with multiple routes.

## Why separated from the backend

The backend owns Ollama, ChromaDB, and all document processing — none of
that belongs in a browser. The frontend owns only the conversation UI and
talks to the backend exactly like a real client would: over HTTP, with no
shared code, no shared process. You can redeploy either independently, and
you could point a completely different frontend at the same backend
without changing a line of Python.

## Automated tests

```
npm test
```

48 tests (Vitest + React Testing Library), closing the gap with the
backend's own suite — every component that mattered had been verified by
hand with Playwright screenshots up to this point, which works but leaves
nothing to catch a regression automatically. Covers:

- `lib/api.ts`: token storage, the Bearer header actually gets attached,
  a 401 clears the token and fires the `docassist:unauthorized` event
- `ChatBubble`: every status (pending/done/error), source excerpt
  toggle, live-query SQL/result display, feedback button wiring
- `ChatWindow`: sending via click/Enter, Shift+Enter for a newline,
  category filtering, error handling, switching into live-query mode
- `Login`, `StatusBar`: form validation, error display, config panel,
  logout

I verified two things about this suite beyond "the tests pass":
1. **A caught-and-fixed bug during setup**: jsdom doesn't implement
   `scrollIntoView` at all (ChatWindow calls it to auto-scroll), which
   surfaced as unhandled errors Vitest explicitly warns can cause false
   positives. Stubbed it in `src/test/setup.ts` rather than ignoring the
   warning.
2. **A test that actually catches regressions, not just passes by
   construction**: I temporarily swapped the 👍/👎 button's callback
   arguments in `ChatBubble.tsx`, confirmed the feedback test failed with
   a precise diff, then reverted and confirmed green again.

**Also worth knowing:** simulating the full CI job locally (not just
running `npm test` alone) caught a real gap — `global.fetch` in the test
file compiled fine under Vitest but broke `tsc --noEmit` and `vite build`,
since `global` isn't a recognized type without Node's type definitions.
Fixed by using `globalThis` instead, which is properly typed by the DOM
lib already in use. Worth remembering generally: a test passing in
isolation doesn't prove the whole pipeline works — only running the
actual sequence does.

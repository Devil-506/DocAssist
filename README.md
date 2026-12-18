# DocAssist — Local document intelligence

Habib Lahmar | Biomedical engineering

## Public retrieval laboratory

The independent, browser-only demonstration in `demo/` uses the two sample policies from the supplied project. It ranks evidence by term overlap and inverse document frequency, shows sources and refuses unsupported searches. It does not run Ollama or generate LLM answers. No accounts or confidential uploads.

Run locally: `python -m http.server 8000 --directory demo`, then open http://localhost:8000. Run retrieval checks: `node --test demo/retrieval.test.mjs`.

## Full local application

React/TypeScript → FastAPI → ChromaDB retrieval → Ollama; optional OCR, authenticated sessions, streaming responses and read-only SQL safeguards. Full source import is pending; the original source is maintained separately. Security validation is required before handling sensitive data. No clinical validation claimed.

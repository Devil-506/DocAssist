# DocAssist — Local document intelligence

Habib Lahmar | Biomedical engineering

The original application uses React/TypeScript, FastAPI, Ollama, ChromaDB, OCR, authenticated sessions, streaming responses and read-only SQL safeguards. Full source import and integration testing are pending.

## Architecture

React client → FastAPI → document ingestion and retrieval → local Ollama model; optional read-only database query path.

This research prototype requires security validation before processing sensitive documents. No clinical validation is claimed.

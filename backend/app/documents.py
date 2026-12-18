"""
Load documents from DOCS_DIR and split them into overlapping text chunks
ready for embedding. Supports .pdf, .txt, and .md — extend load_document()
if you need other formats (docx, html, etc.).
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from pypdf import PdfReader

from app.config import CHUNK_OVERLAP, CHUNK_SIZE, DOCS_DIR
from app import ocr


@dataclass
class Chunk:
    text: str
    source: str  # filename
    page: int | None  # 1-indexed page number, or None for non-paginated formats
    chunk_index: int  # position within the document, for a stable unique id


NO_TEXT_HINT = (
    "aucun texte extrait — probablement un PDF scanné (image). "
    "Activez l'OCR : DOCASSIST_OCR_ENABLED=true (voir le README, section OCR)."
)


def load_document(path: str) -> list[tuple[str, int | None]]:
    """Returns a list of (text, page_number) for one file. page_number is
    None for formats without a natural page concept (.txt, .md)."""
    ext = os.path.splitext(path)[1].lower()

    if ext == ".pdf":
        reader = PdfReader(path)
        # Decided once per document, not per page: whether OCR is both
        # switched on AND actually usable (software installed).
        use_ocr = ocr.ocr_enabled_and_ready()
        ocr_done = 0
        pages = []
        for i, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            # OCR only ever touches pages with NO text layer — pages that
            # already have real text are never re-read (faster, and more
            # accurate than OCR would be).
            if not text.strip() and use_ocr and ocr.page_budget(ocr_done):
                text = ocr.ocr_pdf_page(path, i - 1)
                ocr_done += 1
            if text.strip():
                pages.append((text, i))
        return pages

    if ext in (".txt", ".md"):
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return [(f.read(), None)]

    raise ValueError(f"Unsupported file type: {ext} ({path})")


def chunk_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Simple sliding-window chunker on characters. Good enough to start;
    if answers come back missing context, this is the first thing to
    improve (e.g. split on sentence/paragraph boundaries instead)."""
    text = text.strip()
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]

    # An overlap >= chunk_size means `start = end - overlap` never advances
    # past its previous value (or moves backwards), so the loop below
    # would never reach len(text) — a misconfigured .env (e.g. overlap
    # left at the old chunk_size after lowering chunk_size) would hang
    # every ingest/upload request forever instead of just producing a
    # worse chunking. Clamp defensively rather than trust the caller.
    overlap = max(0, min(overlap, chunk_size - 1))

    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunks.append(text[start:end])
        if end >= len(text):
            break
        start = end - overlap
    return chunks


def load_and_chunk_file(path: str, filename: str) -> list[Chunk]:
    """Loads and chunks exactly one file. Used both by load_and_chunk_all
    (looping over a directory) and by single-file upload ingestion — one
    implementation, so the two paths can never silently drift apart."""
    ext = os.path.splitext(filename)[1].lower()
    if ext not in (".pdf", ".txt", ".md"):
        raise ValueError(f"Unsupported file type: {ext} ({filename})")

    pages = load_document(path)
    results: list[Chunk] = []
    chunk_idx = 0
    for text, page_num in pages:
        for piece in chunk_text(text):
            results.append(Chunk(text=piece, source=filename, page=page_num, chunk_index=chunk_idx))
            chunk_idx += 1
    return results


def load_and_chunk_all(docs_dir: str = DOCS_DIR) -> list[Chunk]:
    """Walks docs_dir, loads every supported file, and returns all chunks
    with their source metadata attached."""
    results: list[Chunk] = []

    if not os.path.isdir(docs_dir):
        raise FileNotFoundError(
            f"Docs directory '{docs_dir}' doesn't exist. Create it and add PDFs/txt/md files."
        )

    filenames = sorted(os.listdir(docs_dir))
    if not filenames:
        raise ValueError(f"No files found in '{docs_dir}'. Add at least one document and re-run.")

    for filename in filenames:
        path = os.path.join(docs_dir, filename)
        if not os.path.isfile(path):
            continue
        ext = os.path.splitext(filename)[1].lower()
        if ext not in (".pdf", ".txt", ".md"):
            continue

        try:
            file_chunks = load_and_chunk_file(path, filename)
        except Exception as e:
            print(f"  [skip] {filename}: {e}")
            continue
        if not file_chunks:
            print(f"  [skip] {filename}: {NO_TEXT_HINT}")
            continue
        results.extend(file_chunks)

    return results

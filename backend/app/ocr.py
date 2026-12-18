"""
Optional OCR for scanned PDF pages. Everything heavy is imported lazily
inside functions, so a machine without PyMuPDF/pytesseract/Tesseract
installed pays nothing and the rest of the app is unaffected — OCR is a
bonus, never a requirement.

How it stays light: pages are rendered and recognised ONE AT A TIME (the
image is freed before the next page), only pages with no extractable text
are processed, and OCR_MAX_PAGES caps the work per document. It runs at
ingestion only, never when a question is asked.
"""
from __future__ import annotations

import io
import logging

from app.config import OCR_DPI, OCR_ENABLED, OCR_LANG, OCR_MAX_PAGES, TESSERACT_CMD

log = logging.getLogger("docassist.ocr")

_availability_cache: tuple[bool, str] | None = None


def _import_pymupdf():
    """PyMuPDF's module is called `pymupdf` in recent releases and `fitz`
    in older ones; accept either."""
    try:
        import pymupdf
        return pymupdf
    except ImportError:
        import fitz
        return fitz


def check_available(force: bool = False) -> tuple[bool, str]:
    """(usable, reason). Cached: the answer can't change while the process
    runs, and re-probing Tesseract for every page would be wasteful."""
    global _availability_cache
    if _availability_cache is not None and not force:
        return _availability_cache

    try:
        _import_pymupdf()
    except ImportError:
        result = (False, "PyMuPDF n'est pas installé (pip install -r requirements-ocr.txt)")
    else:
        try:
            import pytesseract
            from PIL import Image  # noqa: F401
        except ImportError:
            result = (False, "pytesseract/Pillow ne sont pas installés (pip install -r requirements-ocr.txt)")
        else:
            if TESSERACT_CMD:
                pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD
            try:
                pytesseract.get_tesseract_version()
                result = (True, "ok")
            except Exception:
                result = (
                    False,
                    "le programme Tesseract est introuvable (installez-le, ou renseignez "
                    "DOCASSIST_TESSERACT_CMD avec le chemin complet de tesseract.exe)",
                )
    _availability_cache = result
    return result


def ocr_enabled_and_ready() -> bool:
    return OCR_ENABLED and check_available()[0]


def ocr_pdf_page(path: str, page_index: int) -> str:
    """OCR of one page (0-indexed). Returns "" on any failure — a page that
    can't be read must never abort the whole document's ingestion."""
    try:
        fitz = _import_pymupdf()
        import pytesseract
        from PIL import Image

        if TESSERACT_CMD:
            pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD

        with fitz.open(path) as doc:
            pixmap = doc[page_index].get_pixmap(dpi=OCR_DPI, colorspace=fitz.csGRAY)
            png_bytes = pixmap.tobytes("png")
            del pixmap
        with Image.open(io.BytesIO(png_bytes)) as img:
            return pytesseract.image_to_string(img, lang=OCR_LANG).strip()
    except Exception as e:  # noqa: BLE001 — deliberately broad, see docstring
        log.warning("OCR failed on %s page %d: %s", path, page_index + 1, e)
        return ""


def page_budget(already_done: int) -> bool:
    """True while this document is still under its per-document OCR cap."""
    return OCR_MAX_PAGES == 0 or already_done < OCR_MAX_PAGES

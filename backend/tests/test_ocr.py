"""
Optional OCR for scanned PDFs. The properties that matter:
- OFF by default: a scanned PDF indexes as empty, exactly as before, and
  the OCR code is never even called.
- When on, ONLY pages with no text layer are OCR'd (pages with real text
  are never re-read), and a per-document page cap is honoured.
- Missing software never crashes ingestion — it degrades to "no OCR".
- One real end-to-end OCR run, skipped automatically where Tesseract
  isn't installed (so CI without it still passes).
"""
import os
import shutil

import pytest

from app import documents, ocr


class _FakePage:
    def __init__(self, text):
        self._text = text

    def extract_text(self):
        return self._text


class _FakeReader:
    def __init__(self, texts):
        self.pages = [_FakePage(t) for t in texts]


@pytest.fixture()
def fake_pdf(monkeypatch):
    """Makes documents.load_document see a PDF whose pages have the given
    text layers ("" = scanned page with no text)."""

    def install(texts):
        monkeypatch.setattr(documents, "PdfReader", lambda path: _FakeReader(texts))
        return "whatever.pdf"

    return install


@pytest.fixture()
def ocr_calls(monkeypatch):
    calls = []

    def fake_ocr(path, page_index):
        calls.append(page_index)
        return f"OCR text of page {page_index + 1}"

    monkeypatch.setattr(ocr, "ocr_pdf_page", fake_ocr)
    return calls


def test_ocr_is_off_by_default_and_never_called(fake_pdf, ocr_calls):
    assert ocr.OCR_ENABLED is False
    path = fake_pdf(["", "real text here", ""])
    pages = documents.load_document(path)
    assert pages == [("real text here", 2)]
    assert ocr_calls == []


def test_ocr_only_touches_pages_without_text(fake_pdf, ocr_calls, monkeypatch):
    monkeypatch.setattr(ocr, "OCR_ENABLED", True)
    monkeypatch.setattr(ocr, "_availability_cache", (True, "ok"))
    path = fake_pdf(["", "real text here", "   ", "more real text"])
    pages = documents.load_document(path)

    assert ocr_calls == [0, 2]  # pages 1 and 3 only; the text pages were never re-read
    assert pages == [
        ("OCR text of page 1", 1),
        ("real text here", 2),
        ("OCR text of page 3", 3),
        ("more real text", 4),
    ]


def test_ocr_respects_per_document_page_cap(fake_pdf, ocr_calls, monkeypatch):
    monkeypatch.setattr(ocr, "OCR_ENABLED", True)
    monkeypatch.setattr(ocr, "OCR_MAX_PAGES", 2)
    monkeypatch.setattr(ocr, "_availability_cache", (True, "ok"))
    path = fake_pdf([""] * 10)
    pages = documents.load_document(path)
    assert ocr_calls == [0, 1]
    assert len(pages) == 2


def test_ocr_cap_zero_means_unlimited(fake_pdf, ocr_calls, monkeypatch):
    monkeypatch.setattr(ocr, "OCR_ENABLED", True)
    monkeypatch.setattr(ocr, "OCR_MAX_PAGES", 0)
    monkeypatch.setattr(ocr, "_availability_cache", (True, "ok"))
    fake = fake_pdf([""] * 5)
    assert len(documents.load_document(fake)) == 5


def test_enabled_but_software_missing_degrades_without_crashing(fake_pdf, ocr_calls, monkeypatch):
    monkeypatch.setattr(ocr, "OCR_ENABLED", True)
    monkeypatch.setattr(ocr, "_availability_cache", (False, "Tesseract introuvable"))
    path = fake_pdf(["", "real text"])
    assert documents.load_document(path) == [("real text", 2)]
    assert ocr_calls == []


def test_ocr_page_failure_returns_empty_string_not_exception(monkeypatch):
    """A page that can't be read must never abort a whole ingestion."""
    monkeypatch.setattr(ocr, "OCR_ENABLED", True)
    assert ocr.ocr_pdf_page("/definitely/not/a/file.pdf", 0) == ""


def test_scanned_pdf_upload_error_tells_the_user_about_ocr(auth_client, monkeypatch):
    import app.documents as documents_module

    monkeypatch.setattr(documents_module, "PdfReader", lambda path: _FakeReader(["", ""]))
    res = auth_client.post(
        "/documents/upload",
        files={"file": ("scan.pdf", b"%PDF-1.4 fake", "application/pdf")},
        data={"category": "Maintenance"},
    )
    assert res.status_code >= 400
    assert "OCR" in res.text


def test_full_reindex_prints_ocr_hint_for_empty_pdf(temp_data_dir, monkeypatch, capsys):
    with open(os.path.join(temp_data_dir["docs_dir"], "scan.pdf"), "wb") as f:
        f.write(b"%PDF-1.4 fake")
    monkeypatch.setattr(documents, "PdfReader", lambda path: _FakeReader([""]))
    assert documents.load_and_chunk_all(temp_data_dir["docs_dir"]) == []
    out = capsys.readouterr().out
    assert "scan.pdf" in out and "OCR" in out


def _real_ocr_possible():
    try:
        import pymupdf  # noqa: F401
    except ImportError:
        try:
            import fitz  # noqa: F401
        except ImportError:
            return False
    try:
        import pytesseract  # noqa: F401
        from PIL import Image  # noqa: F401
    except ImportError:
        return False
    return shutil.which("tesseract") is not None


@pytest.mark.skipif(not _real_ocr_possible(), reason="OCR dependencies/Tesseract not installed")
def test_real_ocr_reads_an_image_only_pdf(tmp_path, monkeypatch):
    from PIL import Image, ImageDraw, ImageFont

    monkeypatch.setattr(ocr, "OCR_ENABLED", True)
    monkeypatch.setattr(ocr, "OCR_LANG", "eng")
    monkeypatch.setattr(ocr, "_availability_cache", None)

    img = Image.new("RGB", (1240, 400), "white")
    font = ImageFont.load_default(size=44)
    ImageDraw.Draw(img).text((60, 100), "Replace the filter every six months", font=font, fill="black")
    pdf_path = str(tmp_path / "scan.pdf")
    img.save(pdf_path, "PDF", resolution=150)

    pages = documents.load_document(pdf_path)
    assert len(pages) == 1
    assert "filter" in pages[0][0].lower()

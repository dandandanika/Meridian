"""
webapp/backend/test_cv_extract.py
─────────────────────────────────
Contract for CV text extraction. The happy paths (.txt, .docx, and .pdf when a PDF writer is
available) return real text; every bad input raises ExtractError with a user-facing message so
the API can turn it into a clean 422 rather than a 500.
"""

import io

import pytest

import cv_extract
from cv_extract import ExtractError, extract_text


# ── plain text ────────────────────────────────────────────────────────────────
def test_txt_utf8():
    assert "James Wilson" in extract_text("cv.txt", b"James Wilson\nEconomics")


def test_txt_utf16():
    data = "Aoife Ó Braonáin\nAnalyst".encode("utf-16")
    out = extract_text("cv.txt", data)
    assert "Aoife" in out


def test_md_treated_as_text():
    assert "Skills" in extract_text("cv.md", b"# CV\nSkills: Python")


# ── docx ──────────────────────────────────────────────────────────────────────
def _make_docx(paragraphs, table_rows=None) -> bytes:
    docx = pytest.importorskip("docx")
    doc = docx.Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    if table_rows:
        t = doc.add_table(rows=len(table_rows), cols=len(table_rows[0]))
        for i, row in enumerate(table_rows):
            for j, val in enumerate(row):
                t.rows[i].cells[j].text = val
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_docx_paragraphs():
    data = _make_docx(["Priya Sharma", "BSc Computer Science, Manchester"])
    out = extract_text("cv.docx", data)
    assert "Priya Sharma" in out and "Manchester" in out


def test_docx_reads_table_cells():
    data = _make_docx(["Header"], table_rows=[["Skill", "Level"], ["Python", "Expert"]])
    out = extract_text("cv.docx", data)
    assert "Python" in out and "Expert" in out


def test_docx_corrupt_raises():
    with pytest.raises(ExtractError):
        extract_text("cv.docx", b"not a real docx")


# ── pdf ───────────────────────────────────────────────────────────────────────
def _make_pdf(text: str):
    """Build a tiny text PDF if a writer is available, else skip the PDF happy-path test."""
    try:
        from reportlab.pdfgen import canvas  # type: ignore
    except Exception:
        pytest.skip("no PDF writer (reportlab) available to build a fixture")
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, text)
    c.save()
    return buf.getvalue()


def test_pdf_text_extraction():
    data = _make_pdf("Marcus Bennett Analyst")
    out = extract_text("cv.pdf", data)
    assert "Marcus" in out


def test_pdf_corrupt_raises():
    with pytest.raises(ExtractError):
        extract_text("cv.pdf", b"%PDF-1.4 broken garbage")


def test_pdf_no_text_layer_message():
    # A structurally-valid-ish but text-free PDF should give the scanned-image guidance,
    # not a crash. We assert the error path is taken for empty/garbage content.
    with pytest.raises(ExtractError):
        extract_text("scan.pdf", b"%PDF-1.4\n%%EOF\n")


# ── validation / guards ───────────────────────────────────────────────────────
def test_empty_file_raises():
    with pytest.raises(ExtractError):
        extract_text("cv.txt", b"")


def test_whitespace_only_raises():
    with pytest.raises(ExtractError):
        extract_text("cv.txt", b"   \n\t  ")


def test_unsupported_type_raises():
    with pytest.raises(ExtractError) as e:
        extract_text("cv.rtf", b"some bytes")
    assert "Unsupported" in str(e.value) or "rtf" in str(e.value)


def test_legacy_doc_message():
    with pytest.raises(ExtractError) as e:
        extract_text("cv.doc", b"\xd0\xcf\x11\xe0legacy")
    assert ".docx" in str(e.value)


def test_oversize_raises(monkeypatch):
    monkeypatch.setattr(cv_extract, "MAX_BYTES", 10)
    with pytest.raises(ExtractError) as e:
        extract_text("cv.txt", b"x" * 50)
    assert "too large" in str(e.value).lower()

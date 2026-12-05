"""
webapp/backend/cv_extract.py
────────────────────────────
Extract plain text from an uploaded CV file so it can be fed into the Test-a-CV scorer.

Supported formats: .txt / .md, .pdf, .docx. Design goals:
  • ROBUST — a bad upload (wrong type, empty, corrupt, oversized, scanned-image PDF) fails
    with a clear, typed message the UI can show, never a 500.
  • DEPENDENCY-LIGHT — PDF via `pypdf`, DOCX via `python-docx`; both optional. If a parser
    isn't installed, we say so instead of crashing.
  • SIDE-EFFECT-FREE — pure functions over bytes; the file is never written to disk. The API
    layer decides what (not) to persist.

The heavy lifting (`extract_text`) is pure and unit-tested in `test_cv_extract.py`.
"""

from __future__ import annotations

import io
from pathlib import Path

# 5 MB is plenty for a CV and keeps parsing fast + memory bounded.
MAX_BYTES = 5 * 1024 * 1024
SUPPORTED_EXTS = (".txt", ".md", ".text", ".pdf", ".docx")


class ExtractError(Exception):
    """A user-actionable extraction failure (bad type, empty, corrupt, too large)."""


def _ext(filename: str) -> str:
    return Path(filename or "").suffix.lower()


def _extract_txt(data: bytes) -> str:
    # Decode leniently — CVs are copied from many editors/encodings.
    for enc in ("utf-8", "utf-16", "latin-1"):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", "replace")


def _extract_pdf_pypdf(data: bytes) -> str:
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    if getattr(reader, "is_encrypted", False):
        # Some PDFs are encrypted with an empty owner password; try to unlock.
        try:
            reader.decrypt("")
        except Exception:  # noqa: BLE001
            raise ExtractError("That PDF is password-protected — remove the password and re-upload.")
    parts = []
    for page in reader.pages:
        try:
            parts.append(page.extract_text() or "")
        except Exception:  # noqa: BLE001
            continue
    return "\n".join(parts)


def _extract_pdf_pdfplumber(data: bytes) -> str:
    import pdfplumber
    parts = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            try:
                parts.append(page.extract_text() or "")
            except Exception:  # noqa: BLE001
                continue
    return "\n".join(parts)


def _extract_pdf(data: bytes) -> str:
    """Extract text from a PDF. Try pypdf first (fast); if it yields little/nothing, fall back to
    pdfplumber (better on multi-column / awkward layouts). Both are optional — a clear message is
    raised if neither is installed or the PDF has no text layer."""
    text, errors = "", []
    for extractor in (_extract_pdf_pypdf, _extract_pdf_pdfplumber):
        try:
            candidate = extractor(data)
        except ExtractError:
            raise
        except Exception as e:  # noqa: BLE001 — parser missing or parse failure; try the next
            errors.append(f"{extractor.__name__}: {e}")
            continue
        # Keep the richer of the two extractions.
        if len(candidate.strip()) > len(text.strip()):
            text = candidate
        # pypdf output is usually enough; only fall through to pdfplumber if it looks thin.
        if len(text.strip()) >= 200:
            break

    if not text.strip():
        if len(errors) >= 2 and all("No module" in e or "cannot import" in e for e in errors):
            raise ExtractError(
                "PDF support isn't installed on the server (pypdf / pdfplumber). Paste the CV "
                "text, or upload a .docx / .txt instead.")
        raise ExtractError(
            "No selectable text found in that PDF — it looks like a scanned image. "
            "Upload a text-based PDF/.docx, or paste the CV text.")
    return text


def _extract_docx(data: bytes) -> str:
    try:
        import docx  # python-docx
    except Exception as e:  # noqa: BLE001
        raise ExtractError(
            "Word (.docx) support isn't installed on the server (python-docx). Paste the "
            "CV text, or upload a .pdf / .txt instead.") from e
    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as e:  # noqa: BLE001
        raise ExtractError(
            "Couldn't read that Word file. If it's an older .doc, re-save it as .docx "
            f"and try again ({e}).") from e
    lines = [p.text for p in document.paragraphs]
    # Include table cells — many CVs lay content out in tables.
    for table in document.tables:
        for row in table.rows:
            lines.extend(cell.text for cell in row.cells)
    text = "\n".join(l for l in lines if l is not None)
    if not text.strip():
        raise ExtractError("That Word file has no readable text.")
    return text


def extract_text(filename: str, data: bytes) -> str:
    """Extract plain text from an uploaded CV. Raises ExtractError with a user-facing message
    for anything that isn't a clean, supported, non-empty document."""
    if not data:
        raise ExtractError("The uploaded file is empty.")
    if len(data) > MAX_BYTES:
        mb = MAX_BYTES // (1024 * 1024)
        raise ExtractError(f"File is too large (max {mb} MB). Please upload a smaller CV.")

    ext = _ext(filename)
    if ext in (".txt", ".md", ".text"):
        text = _extract_txt(data)
    elif ext == ".pdf":
        text = _extract_pdf(data)
    elif ext == ".docx":
        text = _extract_docx(data)
    elif ext in (".doc",):
        raise ExtractError("Legacy .doc isn't supported — re-save as .docx, or paste the text.")
    else:
        raise ExtractError(
            f"Unsupported file type '{ext or 'unknown'}'. Upload a PDF, Word (.docx) or "
            "plain-text (.txt) CV.")

    text = text.strip()
    if not text:
        raise ExtractError("No readable text could be extracted from that file.")
    return text

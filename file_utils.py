"""
file_utils.py
--------------
Helpers to pull plain text out of a requirements document, whatever
format the student/stakeholder happens to upload it in.

Supported formats: .txt, .md, .pdf, .docx
"""

from __future__ import annotations

import io
from pathlib import Path


class UnsupportedFileType(Exception):
    """Raised when the uploaded file extension isn't one we know how to read."""


def extract_text(file_name: str, file_bytes: bytes) -> str:
    """
    Extract plain text from an uploaded file's raw bytes.

    Parameters
    ----------
    file_name : the original filename (used only to read the extension)
    file_bytes : raw bytes of the uploaded file

    Returns
    -------
    str : extracted plain text
    """
    suffix = Path(file_name).suffix.lower()

    if suffix in (".txt", ".md"):
        return _extract_txt(file_bytes)
    if suffix == ".pdf":
        return _extract_pdf(file_bytes)
    if suffix == ".docx":
        return _extract_docx(file_bytes)

    raise UnsupportedFileType(
        f"'{suffix}' files aren't supported yet. Please upload .txt, .md, .pdf, or .docx"
    )


def _extract_txt(file_bytes: bytes) -> str:
    # Try utf-8 first, fall back to latin-1 so odd encodings don't crash the app
    try:
        return file_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return file_bytes.decode("latin-1", errors="ignore")


def _extract_pdf(file_bytes: bytes) -> str:
    try:
        import pypdf
    except ImportError as exc:
        raise RuntimeError(
            "pypdf is required to read PDF files. Run: pip install pypdf"
        ) from exc

    reader = pypdf.PdfReader(io.BytesIO(file_bytes))
    pages_text = []
    for page in reader.pages:
        pages_text.append(page.extract_text() or "")
    text = "\n\n".join(pages_text).strip()

    if not text:
        raise RuntimeError(
            "Couldn't extract any text from this PDF. It may be a scanned "
            "image-only document. Try pasting the text directly instead."
        )
    return text


def _extract_docx(file_bytes: bytes) -> str:
    try:
        import docx  # python-docx
    except ImportError as exc:
        raise RuntimeError(
            "python-docx is required to read .docx files. Run: pip install python-docx"
        ) from exc

    document = docx.Document(io.BytesIO(file_bytes))
    chunks = [p.text for p in document.paragraphs if p.text.strip()]

    # Also pull text out of any tables (common in requirements docs)
    for table in document.tables:
        for row in table.rows:
            row_text = " | ".join(cell.text.strip() for cell in row.cells)
            if row_text.strip(" |"):
                chunks.append(row_text)

    text = "\n".join(chunks).strip()
    if not text:
        raise RuntimeError("Couldn't find any readable text in this .docx file.")
    return text


def truncate_for_model(text: str, max_chars: int = 60_000) -> tuple[str, bool]:
    """
    Guard against pasting in something enormous. Returns (possibly-truncated
    text, was_truncated). max_chars is a character budget, not a token
    count, but it's a generous, simple safety net for a class project.
    """
    if len(text) <= max_chars:
        return text, False
    return text[:max_chars], True

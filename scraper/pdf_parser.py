"""Safe in-memory PDF text extractor with dual pypdf / pdftotext backend."""

from __future__ import annotations

import io
import logging
import re
import shutil
import subprocess

logger = logging.getLogger(__name__)

_WHITESPACE_RE = re.compile(r"\s+")


def _normalize_text(text: str, max_chars: int) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip()[:max_chars]


def extract_pdf_text(pdf_bytes: bytes, max_pages: int = 3, max_chars: int = 12000) -> str:
    """Extract text from the first `max_pages` pages of an official job PDF.

    Uses `pypdf` when installed (GitHub Actions), and falls back cleanly to
    Poppler's `pdftotext` CLI when available locally.
    """
    if not pdf_bytes or not pdf_bytes.startswith(b"%PDF-"):
        return ""

    # Backend 1: pypdf (pure Python, installed in GitHub Actions via requirements.txt)
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        if getattr(reader, "is_encrypted", False):
            try:
                reader.decrypt("")
            except Exception:
                return ""
        parts: list[str] = []
        for page in reader.pages[:max_pages]:
            extracted = page.extract_text() or ""
            if extracted:
                parts.append(extracted)
        return _normalize_text("\n".join(parts), max_chars)
    except ImportError:
        pass
    except Exception as exc:
        logger.debug("pypdf extraction failed: %s", exc)

    # Backend 2: pdftotext CLI (available locally on Linux / poppler-utils)
    pdftotext_bin = shutil.which("pdftotext")
    if pdftotext_bin:
        try:
            proc = subprocess.run(
                [pdftotext_bin, "-f", "1", "-l", str(max_pages), "-q", "-", "-"],
                input=pdf_bytes,
                capture_output=True,
                timeout=10,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                decoded = proc.stdout.decode("utf-8", errors="replace")
                return _normalize_text(decoded, max_chars)
        except Exception as exc:
            logger.debug("pdftotext extraction failed: %s", exc)

    return ""

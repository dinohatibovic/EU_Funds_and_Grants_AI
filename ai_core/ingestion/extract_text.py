"""Extract text from HTML, PDF and DOCX with OCR fallback."""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class PageText:
    page: int
    text: str


def extract_html_pages(html: str) -> list[PageText]:
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        return [PageText(page=1, text=html)]
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = " ".join(soup.get_text(" ", strip=True).split())
    return [PageText(page=1, text=text)]


def extract_pdf_pages(payload: bytes, gemini_reader=None) -> list[PageText]:
    if gemini_reader is not None:
        try:
            pages = gemini_reader(payload)
            if pages:
                return pages
        except Exception as exc:
            logger.warning("Gemini PDF understanding failed: %s", exc)

    pages = _pdfplumber_pages(payload)
    if pages and any(page.text.strip() for page in pages):
        return pages
    return _ocr_pdf_pages(payload)


def _pdfplumber_pages(payload: bytes) -> list[PageText]:
    try:
        import pdfplumber
    except ImportError:
        return []
    pages: list[PageText] = []
    with pdfplumber.open(io.BytesIO(payload)) as pdf:
        for index, page in enumerate(pdf.pages, start=1):
            pages.append(PageText(page=index, text=page.extract_text() or ""))
    return pages


def _ocr_pdf_pages(payload: bytes) -> list[PageText]:
    try:
        import pdfplumber
        import pytesseract
    except ImportError:
        logger.warning("Tesseract OCR fallback is unavailable")
        return []

    pages: list[PageText] = []
    with pdfplumber.open(io.BytesIO(payload)) as pdf:
        for index, page in enumerate(pdf.pages, start=1):
            image = page.to_image(resolution=200).original
            text = pytesseract.image_to_string(image, lang="eng+bos")
            pages.append(PageText(page=index, text=text or ""))
    return pages


def extract_docx_pages(payload: bytes) -> list[PageText]:
    try:
        from docx import Document
    except ImportError as exc:
        raise RuntimeError("python-docx is required to read DOCX files") from exc
    document = Document(io.BytesIO(payload))
    text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    return [PageText(page=1, text=text)]


def pages_to_document_text(pages: list[PageText]) -> str:
    blocks = []
    for page in pages:
        blocks.append(f"[page {page.page}]\n{page.text}".strip())
    return "\n\n".join(blocks)

"""Extract trustworthy page text and positioned word spans from text PDFs."""

from dataclasses import dataclass
from io import BytesIO
from time import perf_counter
from typing import Protocol, TypedDict, cast

import pdfplumber
from pdfminer.pdfdocument import PDFPasswordIncorrect
from pdfplumber.utils.exceptions import PdfminerException

from app.logging import get_logger

MAX_PAGES = 200
MIN_TEXT_LAYER_CHARS = 20


@dataclass(frozen=True)
class Word:
    """One PDF word with page coordinates and offsets into its page text."""

    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    char_start: int
    char_end: int


@dataclass(frozen=True)
class Page:
    """The layout-preserving text and words extracted from one PDF page."""

    number: int
    text: str
    words: list[Word]


@dataclass(frozen=True)
class PdfText:
    """All extractable PDF text plus document-level quality facts."""

    pages: list[Page]
    has_text_layer: bool
    page_count: int


class PdfEncryptedError(Exception):
    """The PDF cannot be opened with the permitted empty password."""


class PdfPageLimitError(Exception):
    """The PDF exceeds the bounded extraction page count."""

    def __init__(self, page_count: int) -> None:
        super().__init__(f"PDF contains {page_count} pages; maximum is {MAX_PAGES}")
        self.page_count = page_count


class _RawWord(TypedDict):
    text: str
    x0: float
    top: float
    x1: float
    bottom: float


class _PageWithWords(Protocol):
    def extract_words(self) -> list[_RawWord]: ...


def _words_with_offsets(raw_page: object, text: str) -> list[Word]:
    # pdfplumber has no published type information. Narrow its dictionary
    # boundary immediately so the rest of the integration stays fully typed.
    page = cast("_PageWithWords", raw_page)
    raw_words = page.extract_words()
    words: list[Word] = []
    cursor = 0
    for raw_word in raw_words:
        word_text = str(raw_word["text"])
        char_start = text.find(word_text, cursor)
        if char_start < 0:
            raise ValueError(f"PDF word {word_text!r} does not occur sequentially in page text")
        char_end = char_start + len(word_text)
        words.append(
            Word(
                text=word_text,
                x0=float(raw_word["x0"]),
                y0=float(raw_word["top"]),
                x1=float(raw_word["x1"]),
                y1=float(raw_word["bottom"]),
                char_start=char_start,
                char_end=char_end,
            )
        )
        cursor = char_end
    return words


def extract(data: bytes) -> PdfText:
    """Extract layout text and positioned words from a PDF byte string.

    Password-protected PDFs are opened only with an empty password. A caller
    routes a non-empty-password document to review rather than attempting to
    bypass its encryption.
    """

    started = perf_counter()
    try:
        document = pdfplumber.open(BytesIO(data), password="")
    except (PDFPasswordIncorrect, PdfminerException) as exc:
        cause = exc.args[0] if isinstance(exc, PdfminerException) and exc.args else exc
        if isinstance(cause, PDFPasswordIncorrect):
            raise PdfEncryptedError("PDF requires a password") from exc
        raise

    with document:
        page_count = len(document.pages)
        if page_count > MAX_PAGES:
            raise PdfPageLimitError(page_count)

        pages: list[Page] = []
        non_whitespace_chars = 0
        for raw_page in document.pages:
            text = cast("str | None", raw_page.extract_text(layout=True)) or ""
            non_whitespace_chars += sum(not char.isspace() for char in text)
            pages.append(
                Page(
                    number=int(raw_page.page_number),
                    text=text,
                    words=_words_with_offsets(raw_page, text),
                )
            )

    result = PdfText(
        pages=pages,
        has_text_layer=non_whitespace_chars >= MIN_TEXT_LAYER_CHARS,
        page_count=page_count,
    )
    get_logger().info(
        "pdf extraction complete",
        page_count=result.page_count,
        has_text_layer=result.has_text_layer,
        duration_ms=round((perf_counter() - started) * 1000, 2),
    )
    return result


__all__ = [
    "MAX_PAGES",
    "MIN_TEXT_LAYER_CHARS",
    "Page",
    "PdfEncryptedError",
    "PdfPageLimitError",
    "PdfText",
    "Word",
    "extract",
]

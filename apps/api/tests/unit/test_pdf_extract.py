"""PDF extraction retains page layout, word positions, and source offsets."""

from io import BytesIO
from pathlib import Path
from time import perf_counter

import pytest
from app.integrations.pdf import PdfEncryptedError, PdfPageLimitError, extract
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen.canvas import Canvas

FIXTURES = Path(__file__).parents[1] / "fixtures" / "pdf"


def _pdf_with_pages(page_count: int) -> bytes:
    output = BytesIO()
    canvas = Canvas(output, pagesize=letter)
    for page_number in range(page_count):
        canvas.drawString(54, 738, f"Page {page_number + 1}")
        canvas.showPage()
    canvas.save()
    return output.getvalue()


def test_text_pdf_pages_and_words_with_offsets() -> None:
    started = perf_counter()
    result = extract((FIXTURES / "contract_apex.pdf").read_bytes())

    assert perf_counter() - started < 3
    assert result.page_count == 12
    assert result.has_text_layer is True
    assert result.pages[0].number == 1
    assert result.pages[0].words
    for page in result.pages:
        for word in page.words:
            assert page.text[word.char_start : word.char_end] == word.text
            assert word.x0 < word.x1
            assert word.y0 < word.y1


def test_scanned_pdf_no_text_layer() -> None:
    result = extract((FIXTURES / "scanned_quote.pdf").read_bytes())

    assert result.page_count == 1
    assert result.has_text_layer is False
    assert result.pages[0].text == ""
    assert result.pages[0].words == []


def test_layout_keeps_table_columns_in_order() -> None:
    result = extract((FIXTURES / "quote_meridian.pdf").read_bytes())

    assert any(
        "Nitrile gloves M" in line and line.rstrip().endswith("0.55")
        for line in result.pages[0].text.splitlines()
    )


def test_encrypted_pdf_reported() -> None:
    with pytest.raises(PdfEncryptedError):
        extract((FIXTURES / "encrypted.pdf").read_bytes())


def test_page_cap() -> None:
    with pytest.raises(PdfPageLimitError) as caught:
        extract(_pdf_with_pages(201))

    assert caught.value.page_count == 201

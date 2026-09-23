"""Deterministic document chunk boundaries and page-relative offsets."""

from itertools import pairwise

from app.ai.chunking import chunk_pages
from app.integrations.pdf import Page


def test_offsets_slice_back_to_text() -> None:
    text = (
        "Apex Contract 2026\n\n"
        "Supplier: Apex Foods\n"
        "Terms: Net 30. Pricing starts on page two.\n\n"
        "Chicken breast, fresh, 10 lb case.\n"
    )
    chunks = chunk_pages([Page(number=3, text=text, words=[])], target_tokens=9, overlap_tokens=2)

    assert chunks
    for chunk in chunks:
        assert chunk.page == 3
        assert text[chunk.char_start : chunk.char_end] == chunk.text


def test_overlap_and_target_size() -> None:
    paragraphs = [
        f"Paragraph {index}. This is a sentence with enough words to create useful overlap."
        for index in range(24)
    ]
    text = "\n\n".join(paragraphs)
    chunks = chunk_pages([Page(number=1, text=text, words=[])], target_tokens=32, overlap_tokens=8)

    assert len(chunks) > 2
    assert all(len(chunk.text) <= 32 * 4 + 40 for chunk in chunks)
    assert all(current.char_start < previous.char_end for previous, current in pairwise(chunks))
    assert all(
        previous.char_end - current.char_start >= 8 * 4 - 40
        for previous, current in pairwise(chunks)
    )


def test_never_splits_mid_word() -> None:
    text = "A verylongsupplieridentifierwithoutspaces follows ordinary words. " * 16
    chunks = chunk_pages([Page(number=1, text=text, words=[])], target_tokens=10, overlap_tokens=2)

    assert len(chunks) > 1
    for chunk in chunks:
        if chunk.char_start > 0:
            assert text[chunk.char_start - 1].isspace() or text[chunk.char_start].isspace()
        if chunk.char_end < len(text):
            assert text[chunk.char_end].isspace() or text[chunk.char_end - 1].isspace()


def test_ordinal_monotonic_across_pages() -> None:
    pages = [
        Page(number=2, text="First page text. " * 8, words=[]),
        Page(number=7, text="Second page text. " * 8, words=[]),
    ]
    chunks = chunk_pages(pages, target_tokens=8, overlap_tokens=1)

    assert [chunk.ordinal for chunk in chunks] == list(range(len(chunks)))
    assert {chunk.page for chunk in chunks} == {2, 7}

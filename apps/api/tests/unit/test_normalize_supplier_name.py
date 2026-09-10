"""Supplier-name normalization tests."""

from app.rules.names import normalize_supplier_name


def test_case_punctuation_and_spacing_collapse() -> None:
    """Equivalent punctuation and spacing produce one canonical name."""

    spellings = (
        "Apex Packaging Co.",
        "APEX  packaging co",
        "apex-packaging/co",
    )

    assert {normalize_supplier_name(spelling) for spelling in spellings} == {"apex packaging co"}


def test_unicode_nfkc() -> None:
    """Full-width Unicode characters are normalized before case folding."""

    assert (
        normalize_supplier_name(
            "\uff21\uff30\uff25\uff38\u3000\uff30\uff41\uff43\uff4b\uff41\uff47\uff49\uff4e\uff47\u3000\uff23\uff4f"
        )
        == "apex packaging co"
    )

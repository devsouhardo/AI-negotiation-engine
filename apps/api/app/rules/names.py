"""Deterministic normalization rules for supplier names."""

import unicodedata


def normalize_supplier_name(name: str) -> str:
    """Return a case-insensitive, punctuation-independent supplier name key."""

    normalized = unicodedata.normalize("NFKC", name).casefold()
    canonical = "".join(character if character.isalnum() else " " for character in normalized)
    return " ".join(canonical.split())


__all__ = ["normalize_supplier_name"]

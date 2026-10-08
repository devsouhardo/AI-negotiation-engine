"""Deterministic normalization rules for supplier and document names."""

import re
import unicodedata

# A leading "Re:", "Fw:" or "Fwd:", possibly repeated.
REPLY_PREFIX = r"^\s*((re|fw|fwd)\s*:\s*)+"
_REPLY_PREFIX = re.compile(REPLY_PREFIX, re.IGNORECASE)
_DISPLAY_MAX = 120


def normalize_supplier_name(name: str) -> str:
    """Return a case-insensitive, punctuation-independent supplier name key."""

    normalized = unicodedata.normalize("NFKC", name).casefold()
    canonical = "".join(character if character.isalnum() else " " for character in normalized)
    return " ".join(canonical.split())


def email_display_name(subject: str | None) -> str | None:
    """What people call an emailed document: its subject without Re/Fwd prefixes.

    Its filename is the Message-ID, which nobody can scan (#605); the filename
    itself stays, since the classifier's model input and its cassettes use it.
    """

    if subject is None:
        return None
    text = _REPLY_PREFIX.sub("", " ".join(subject.split()))[:_DISPLAY_MAX].strip()
    return text or None


__all__ = ["REPLY_PREFIX", "email_display_name", "normalize_supplier_name"]

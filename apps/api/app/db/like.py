"""LIKE patterns built from user search text."""

LIKE_ESCAPE = "\\"


def contains_pattern(q: str) -> str | None:
    """A ``%text%`` pattern for ``ilike(pattern, escape=LIKE_ESCAPE)``; None for blank text.

    The text is trimmed, and ``%``, ``_`` and the escape character match literally, so
    ``q=%`` finds names containing a percent sign instead of every row (#617).
    """

    text = q.strip()
    if not text:
        return None
    for char in (LIKE_ESCAPE, "%", "_"):
        text = text.replace(char, LIKE_ESCAPE + char)
    return f"%{text}%"


__all__ = ["LIKE_ESCAPE", "contains_pattern"]

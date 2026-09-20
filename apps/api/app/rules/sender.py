"""Deterministic sender verification rules (issue #220).

Pure, deterministic, no I/O, no model calls (CLAUDE.md rule 2 and rule 6).
Compares the authenticated From domain with display name claims and known
supplier domains, and flags lookalike mismatches to protect against spoofing.
"""

import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, NamedTuple

from app.rules.names import normalize_supplier_name


class Sender(NamedTuple):
    """A display name and address pulled from a ``From`` header."""

    display_name: str
    address: str


@dataclass(frozen=True)
class SenderVerdict:
    """The deterministic outcome of checking a sender against known suppliers."""

    status: Literal["verified", "unknown", "mismatch"]
    matched_domain: str | None
    reasons: tuple[str, ...]


_MIN_LOOKALIKE_LABEL_LEN = 6
_MAX_LOOKALIKE_EDIT_DISTANCE = 2
_MIN_TOKEN_MATCH_LEN = 3
_LONG_TOKEN_MATCH_LEN = 6
_MIN_REGISTRABLE_DOMAIN_LABELS = 2

_CONFUSABLES: dict[str, str] = {
    "\u0430": "a",  # Cyrillic small letter a
    "\u0435": "e",  # Cyrillic small letter ie
    "\u043e": "o",  # Cyrillic small letter o
    "\u0440": "p",  # Cyrillic small letter er
    "\u0441": "c",  # Cyrillic small letter es
    "\u0445": "x",  # Cyrillic small letter ha
    "\u0443": "y",  # Cyrillic small letter u
    "\u03bf": "o",  # Greek small letter omicron
    "0": "o",
    "1": "l",
    "5": "s",
}


def _registrable_domain(address: str) -> str:
    """Lowercase, IDNA round-tripped to Unicode, last two labels.

    Known false-negative ceiling: last two dot-separated labels approximates
    the registrable domain without a public suffix list dependency. Three-label
    public suffixes (such as .co.uk or .com.au) are an accepted MVP ceiling.
    """
    raw = address.rsplit("@", 1)[-1].strip().lower()
    try:
        ascii_label = raw.encode("idna").decode("ascii") if not raw.isascii() else raw
        unicode_label = ascii_label.encode("ascii").decode("idna")
    except Exception:
        unicode_label = raw
    labels = unicode_label.split(".")
    if len(labels) >= _MIN_REGISTRABLE_DOMAIN_LABELS:
        return ".".join(labels[-2:])
    return unicode_label


def _label_without_tld(domain: str) -> str:
    """Return the label before the top-level domain."""
    return domain.rsplit(".", 1)[0]


def _strip_hyphens_digits(label: str) -> str:
    """Remove hyphens, underscores, and digits from a domain label."""
    return "".join(c for c in label if c not in "-_0123456789")


def _damerau_levenshtein(a: str, b: str, max_distance: int = 2) -> int:
    """Bounded Damerau-Levenshtein distance (insert/delete/substitute/transpose)."""
    if abs(len(a) - len(b)) > max_distance:
        return max_distance + 1

    len_a, len_b = len(a), len(b)
    table: dict[tuple[int, int], int] = {}
    for i in range(-1, len_a + 1):
        table[(i, -1)] = i + 1
    for j in range(-1, len_b + 1):
        table[(-1, j)] = j + 1

    for i in range(len_a):
        for j in range(len_b):
            cost = 0 if a[i] == b[j] else 1
            table[(i, j)] = min(
                table[(i - 1, j)] + 1,
                table[(i, j - 1)] + 1,
                table[(i - 1, j - 1)] + cost,
            )
            if i > 0 and j > 0 and a[i] == b[j - 1] and a[i - 1] == b[j]:
                table[(i, j)] = min(table[(i, j)], table[(i - 2, j - 2)] + 1)

    return table[(len_a - 1, len_b - 1)]


def _has_confusable(label: str) -> bool:
    """Check whether a label contains any character from the confusables table."""
    nfkc = unicodedata.normalize("NFKC", label)
    return any(c in _CONFUSABLES and _CONFUSABLES[c] != c for c in nfkc)


def _fold_confusables(label: str) -> str:
    """Fold Unicode confusable characters to their ASCII target."""
    nfkc = unicodedata.normalize("NFKC", label)
    return "".join(_CONFUSABLES.get(c, c) for c in nfkc)


def _matches_lookalike_criteria(candidate: str, known_label: str, known_stripped: str) -> bool:
    """Check stripped equality, prefix match, or edit distance against a known label."""
    candidate_stripped = _strip_hyphens_digits(candidate)
    if candidate_stripped and candidate_stripped == known_stripped:
        return True
    if (
        len(known_label) >= _MIN_LOOKALIKE_LABEL_LEN
        and len(known_stripped) >= _MIN_LOOKALIKE_LABEL_LEN
        and candidate_stripped.startswith(known_stripped)
    ):
        return True
    return (
        len(known_label) >= _MIN_LOOKALIKE_LABEL_LEN
        and len(candidate) >= _MIN_LOOKALIKE_LABEL_LEN
        and _damerau_levenshtein(candidate, known_label, max_distance=_MAX_LOOKALIKE_EDIT_DISTANCE)
        <= _MAX_LOOKALIKE_EDIT_DISTANCE
    )


def _is_lookalike(sender_label: str, known_label: str) -> bool:
    """Determine whether sender_label resembles known_label."""
    if sender_label == known_label:
        return False
    known_stripped = _strip_hyphens_digits(known_label)
    if _matches_lookalike_criteria(sender_label, known_label, known_stripped):
        return True
    if _has_confusable(sender_label):
        folded = _fold_confusables(sender_label)
        if folded == known_label or _matches_lookalike_criteria(
            folded, known_label, known_stripped
        ):
            return True
    return False


def _tokens_claim_domain_label(known_label: str, tokens: frozenset[str]) -> bool:
    """Heuristic for whether display-name tokens claim a domain's main label."""
    if known_label in tokens:
        return True
    for token in tokens:
        if len(token) >= _LONG_TOKEN_MATCH_LEN and (
            known_label.startswith(token) or token.startswith(known_label)
        ):
            return True
    for t1 in tokens:
        if len(t1) >= _MIN_TOKEN_MATCH_LEN and known_label.startswith(t1):
            remainder = known_label[len(t1) :]
            if not remainder:
                return True
            for t2 in tokens:
                if (
                    t2 != t1
                    and len(t2) >= _MIN_TOKEN_MATCH_LEN
                    and (t2.startswith(remainder) or remainder.startswith(t2))
                ):
                    return True
    return False


def _display_name_claims_supplier(
    display_name: str,
    known_domains: frozenset[str],
    supplier_names_by_domain: Mapping[str, str] | None = None,
) -> str | None:
    """Return the claimed domain if display name indicates a known supplier."""
    normalized = normalize_supplier_name(display_name)
    tokens = frozenset(normalized.split())
    if not tokens:
        return None

    if supplier_names_by_domain:
        for domain, supplier_name in supplier_names_by_domain.items():
            sup_tokens = frozenset(normalize_supplier_name(supplier_name).split())
            if sup_tokens and sup_tokens.issubset(tokens):
                return domain

    for domain in known_domains:
        known_label = _label_without_tld(domain).lower()
        if _tokens_claim_domain_label(known_label, tokens):
            return domain

    return None


def check_sender(
    from_: Sender,
    known_domains: frozenset[str],
    headers_authenticated: bool,
    supplier_names_by_domain: Mapping[str, str] | None = None,
) -> SenderVerdict:
    """Verify sender facts against known supplier domains in priority order."""
    sender_domain = _registrable_domain(from_.address)
    sender_label = _label_without_tld(sender_domain)

    if headers_authenticated and sender_domain in known_domains:
        claimed = _display_name_claims_supplier(
            from_.display_name, known_domains, supplier_names_by_domain
        )
        if claimed is None or claimed == sender_domain:
            return SenderVerdict("verified", sender_domain, ())

    claimed_domain = _display_name_claims_supplier(
        from_.display_name, known_domains, supplier_names_by_domain
    )
    lookalike_domain = next(
        (
            d
            for d in known_domains
            if d != sender_domain and _is_lookalike(sender_label, _label_without_tld(d))
        ),
        None,
    )

    reasons: list[str] = []
    if not headers_authenticated and (claimed_domain or lookalike_domain):
        reasons.append("unauthenticated_headers")
    if claimed_domain is not None and (
        sender_domain != claimed_domain or not headers_authenticated
    ):
        reasons.append("display_name_claims_known_supplier")
    if lookalike_domain is not None:
        reasons.append("lookalike_domain")

    if reasons:
        matched = claimed_domain or lookalike_domain
        return SenderVerdict("mismatch", matched, tuple(reasons))

    return SenderVerdict("unknown", None, ("domain_not_known",))


__all__ = [
    "Sender",
    "SenderVerdict",
    "check_sender",
]

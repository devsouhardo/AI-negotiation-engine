"""Pure evidence-firewall verification: number matching and recalculation.

Never calls the model and never touches the database. Every fact needed to
verify or recalculate a claim arrives as plain ``Decimal``/``str`` data that
``app/services/firewall.py`` has already read from evidence rows: this module
only compares and computes, matching golden rule 6 (a false saving is worse
than a missed one) and the issue's own rule that verification never trusts
the model that produced the claim.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from enum import StrEnum
from typing import Literal
from uuid import UUID

from app.rules import savings
from app.rules.policy import PolicyResult

__all__ = [
    "Claim",
    "ClaimKind",
    "Derivation",
    "DerivationOp",
    "FirewallContext",
    "find_named_suppliers",
    "find_orphan_numbers",
    "matches_recalculated",
    "number_in_source",
    "recalculate",
]

_NUMBER_TOKEN = re.compile(r"[-+]?\$?\d[\d,]*(?:\.\d+)?%?")
_NUMBER_WORD = (
    r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen"
    r"|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty"
    r"|sixty|seventy|eighty|ninety|hundred|thousand|million|billion|dozen)"
)
_FRACTION_WORD = (
    r"(?:half|halves|(?:third|quarter|fourth|fifth|sixth|seventh|eighth|ninth|tenth)s?)"
)
_JOIN = r"(?:[\s-]+(?:and\s+)?)"
# A cardinal ("forty-two", "one hundred and twenty"), a fraction ("a third",
# "two-thirds", "half") or "a dozen". An ordinal alone ("first delivery",
# "our third order") is not a number, nor is "a third-party".
_SPELLED_NUMBER = re.compile(
    rf"\b(?:{_NUMBER_WORD}(?:{_JOIN}{_NUMBER_WORD})*(?:{_JOIN}{_FRACTION_WORD})?"
    rf"|an?{_JOIN}(?:hundred|thousand|million|billion|dozen|{_FRACTION_WORD}(?![\s-]+part))"
    r"|half|halves)\b",
    re.IGNORECASE,
)
# A bare "one" is usually a pronoun ("one of our suppliers") unless money or a percent follows.
_AFTER_ONE = re.compile(
    r"[\s-]+(?:percent|per\s+cent|cents?|dollars?|euros?|pounds?|pence)\b", re.IGNORECASE
)
_TOLERANCE_PCT = Decimal("0.005")
_PCT_PLACES = Decimal("0.01")

DerivationOp = Literal["landed_price", "savings", "percentage"]


class ClaimKind(StrEnum):
    """How a claim's number is verified by the firewall."""

    PRESENT = "present"
    DERIVED = "derived"
    TARGET = "target"


@dataclass(frozen=True, slots=True)
class Derivation:
    """A named formula and the Decimal inputs it needs.

    ``inputs["baseline_price"]`` and ``inputs["price"]`` are overwritten by
    ``firewall.check`` from the claim's linked evidence before ``recalculate``
    runs, never trusted from whatever produced the claim; any value given
    here for those two keys is only a placeholder.
    """

    op: DerivationOp
    inputs: Mapping[str, Decimal]
    currency: str = "USD"


@dataclass(frozen=True, slots=True)
class Claim:
    """One claim inside a draft message, in the shape the prompt (#253) emits.

    ``id`` identifies this claim's own entry inside ``negotiation_message.claims``
    and is the ``EvidenceSubjectType.CLAIM`` subject id its evidence is linked
    under (see ``app/models/evidence.py``).
    """

    id: UUID
    text: str
    number: Decimal
    unit: str | None = None
    evidence_id: UUID | None = None
    kind: ClaimKind = ClaimKind.PRESENT
    derivation: Derivation | None = None
    rounded: bool = False
    precision: int | None = None


@dataclass(frozen=True, slots=True)
class FirewallContext:
    """Everything ``firewall.check`` needs beyond the claims themselves.

    ``excluded_evidence_ids`` is the do-not-cite hook (#243): evidence ids a
    claim must not rely on. ``policy_result`` is the policy hook (#249): when
    present, its violations block the message regardless of per-claim status.
    ``target_price`` verifies a buyer's synthetic target claim against the
    persisted negotiation value because it has no source evidence row.
    """

    negotiation_message_id: UUID
    excluded_evidence_ids: frozenset[UUID] = field(default_factory=frozenset)
    policy_result: PolicyResult | None = None
    target_price: Decimal | None = None


def _clean_token(token: str) -> str:
    return token.replace("$", "").replace(",", "").replace("%", "").strip()


def number_in_source(
    number: Decimal,
    quoted_text: str,
    *,
    rounded: bool = False,
    precision: int | None = None,
) -> bool:
    """Whether ``number`` appears in ``quoted_text``, tolerant only of formatting.

    Thousand separators, currency symbols, trailing zeros and percent signs
    are normalized away before comparing. No numeric tolerance is applied
    beyond that: 0.488 does not match 0.49 unless the claim is marked
    ``rounded`` to a stated ``precision``, in which case an exact rounding of
    a quoted number is also accepted.
    """

    for match in _NUMBER_TOKEN.finditer(quoted_text):
        try:
            found = Decimal(_clean_token(match.group()))
        except InvalidOperation:
            continue
        if found == number:
            return True
        if rounded and precision is not None:
            exponent = Decimal(1).scaleb(-precision)
            if found.quantize(exponent, rounding=ROUND_HALF_EVEN) == number:
                return True
    return False


def find_orphan_numbers(message_text: str, claim_texts: Sequence[str]) -> list[str]:
    """Number tokens in ``message_text`` that fall outside every claim's text span.

    Digits and English number words both count: "twelve percent" is as much a
    claim as "12%", so a model cannot slip a number past the firewall in words.
    """

    spelled = [
        match
        for match in _SPELLED_NUMBER.finditer(message_text)
        if match.group().casefold() != "one" or _AFTER_ONE.match(message_text, match.end())
    ]
    tokens = sorted([*_NUMBER_TOKEN.finditer(message_text), *spelled], key=lambda m: m.start())
    return [
        match.group() for match in tokens if not any(match.group() in text for text in claim_texts)
    ]


def find_named_suppliers(message_text: str, names: Iterable[str]) -> list[str]:
    """Spans of ``message_text`` naming any supplier in ``names``.

    A supplier is named by the leading word of its name, whole word and case
    insensitive ("Apex" or "apex" for "Apex Packaging Co"), since that is how a
    competitor gets written; a leading "The" is skipped.
    """

    # ponytail: a name led by an everyday word ("First Choice") also blocks that
    # word; a false block costs one edit, a leaked do-not-cite name cannot be
    # unsent. Add per-supplier aliases if it bites.
    found: list[str] = []
    for name in names:
        words = re.findall(r"\w+", name)
        if words and words[0].casefold() == "the":
            words = words[1:]
        if not words:
            continue
        match = re.search(rf"\b{re.escape(words[0])}\b", message_text, re.IGNORECASE)
        if match is not None:
            found.append(match.group())
    return found


def _within_tolerance(
    claimed: Decimal, recalculated: Decimal, *, rounded: bool, precision: int | None
) -> bool:
    if rounded and precision is not None:
        exponent = Decimal(1).scaleb(-precision)
        return claimed == recalculated.quantize(exponent, rounding=ROUND_HALF_EVEN)
    if recalculated == 0:
        return claimed == 0
    return abs(claimed - recalculated) <= abs(recalculated) * _TOLERANCE_PCT


def matches_recalculated(claim: Claim, recalculated: Decimal) -> bool:
    """Whether ``claim.number`` is close enough to ``recalculated`` to pass.

    Within 0.5% for an ordinary derived claim; an exact rounding to
    ``claim.precision`` when the claim is marked ``rounded``.
    """

    return _within_tolerance(
        claim.number, recalculated, rounded=claim.rounded, precision=claim.precision
    )


def _percentage_change(inputs: Mapping[str, Decimal]) -> Decimal | None:
    baseline = inputs.get("baseline_price")
    price = inputs.get("price")
    if baseline is None or price is None or baseline == 0:
        return None
    return ((baseline - price) / baseline * Decimal(100)).quantize(
        _PCT_PLACES, rounding=ROUND_HALF_EVEN
    )


def recalculate(claim: Claim, context: FirewallContext) -> Decimal | None:
    """Recompute a derived claim's number from its (evidence-sourced) inputs.

    Pure: every input is plain Decimal data already read from the database by
    the caller. Returns ``None`` when the claim is not derived, or is missing
    an input its ``op`` needs -- ``firewall.check`` treats that as unverifiable,
    the same as missing evidence.
    """

    del context  # no op defined today needs anything beyond claim.derivation
    if claim.kind is not ClaimKind.DERIVED or claim.derivation is None:
        return None
    derivation = claim.derivation
    if not derivation.currency:
        return None
    inputs = derivation.inputs
    try:
        if derivation.op == "landed_price":
            price = inputs.get("price", inputs.get("baseline_price"))
            return None if price is None else savings.quantize(price, derivation.currency)
        if derivation.op == "savings":
            return savings.agreed(
                inputs["baseline_price"], inputs["price"], inputs["quantity"], derivation.currency
            )
        return _percentage_change(inputs)
    except KeyError:
        return None

"""Post-generation checks on a drafted ask, before it is ever persisted.

Never calls the model and never touches the database: every fact needed here
is already sitting in the ``Draft`` the model returned. This is the first,
cheap gate golden rule 6 requires -- no number the model wrote may reach a
screen or a supplier unless a claim accounts for it, and every claim must
point at evidence the draft was actually allowed to cite. The deeper,
database-backed recalculation of a claim's own number (#254,
``app/services/firewall.py``) runs later, once a claim has real evidence
links; this module only checks what the model's own output already contains.
"""

import re
from collections.abc import Collection, Sequence
from typing import Protocol

__all__ = ["claims_reference_allowed_evidence", "numbers_outside_claims"]

_NUMBER_TOKEN = re.compile(r"[-+]?\$?\d[\d,]*(?:\.\d+)?%?")


class DraftClaim(Protocol):
    """The shape of one claim from a model's drafted output (#253).

    A structural protocol, not an import of ``app.ai.prompts.schemas.Claim``:
    ``app/rules`` never depends on ``app/ai`` (golden rule 2), so this module
    only names the two fields it actually reads.
    """

    text: str
    evidence_id: str


def numbers_outside_claims(body: str, claims: Sequence[DraftClaim]) -> list[str]:
    """Number tokens in ``body`` that fall outside every claim's own text span.

    A number is covered only when its exact token appears inside at least one
    claim's ``text``; a claim covering a different number does not cover it.
    """

    return [
        match.group()
        for match in _NUMBER_TOKEN.finditer(body)
        if not any(match.group() in claim.text for claim in claims)
    ]


def claims_reference_allowed_evidence(
    claims: Sequence[DraftClaim], allowed_ids: Collection[str]
) -> list[DraftClaim]:
    """Claims whose ``evidence_id`` is not one of ``allowed_ids``.

    ``allowed_ids`` is every id the draft prompt actually listed, including
    the synthetic target id -- a claim citing anything else, including an id
    the model invented, is reported here rather than trusted.
    """

    allowed = set(allowed_ids)
    return [claim for claim in claims if claim.evidence_id not in allowed]

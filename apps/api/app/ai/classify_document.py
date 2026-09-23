"""Classify parsed procurement documents using bounded, untrusted page text."""

import json
import re
from email.utils import parseaddr
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ai.prompts import load as load_prompt
from app.ai.provider import Block, Provider, TrustedText, UntrustedText
from app.models.document import Document

_INVOICE_MARKER = re.compile(r"(?:invoice|inv-)", re.IGNORECASE)
_INVOICE_REFERENCE = re.compile(
    r"\b(?:invoice|inv)[\s._#-]*(?:no\.?|number|#)?[\s:#._-]*"
    r"[A-Z]{0,4}[-/]?\d{3,}(?:[-_/]\d+)?\b",
    re.IGNORECASE,
)
_TABULAR_MIMES = frozenset(
    {
        "text/csv",
        "text/tab-separated-values",
        "application/vnd.ms-excel",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }
)
_TABULAR_EXTENSIONS = frozenset({".csv", ".tsv", ".xls", ".xlsx"})


class Classification(BaseModel):
    """A document kind, calibrated confidence, non-authoritative name hint and cues."""

    model_config = ConfigDict(extra="forbid", strict=True)

    kind: Literal["quote", "invoice", "contract", "po", "email", "other"]
    confidence: float = Field(ge=0, le=1)
    supplier_name_guess: str | None = None
    signals: list[str] = Field(default_factory=list)


def _is_tabular(document: Document) -> bool:
    mime = (document.mime or "").lower()
    suffix = ""
    if document.filename:
        suffix = document.filename.rsplit(".", maxsplit=1)[-1].lower()
        suffix = f".{suffix}" if "." in document.filename else ""
    return mime in _TABULAR_MIMES or suffix in _TABULAR_EXTENSIONS


def _invoice_reference(value: str) -> bool:
    return bool(_INVOICE_MARKER.search(value) and _INVOICE_REFERENCE.search(value))


def precheck(document: Document, text: str) -> Classification | None:
    """Return deterministic classifications that do not need a model call."""

    first_line = text.splitlines()[0] if text.splitlines() else ""
    if _invoice_reference(document.filename or "") or _invoice_reference(first_line):
        return Classification(
            kind="invoice",
            confidence=1.0,
            supplier_name_guess=None,
            signals=["filename"],
        )
    if _is_tabular(document):
        return Classification(
            kind="po",
            confidence=1.0,
            supplier_name_guess=None,
            signals=["filename"],
        )
    return None


def sender_domain_for_document(document: Document) -> str | None:
    """Read the parsed sender's domain as context, never as supplier attribution."""

    if document.source != "email" and document.mime != "message/rfc822":
        return None

    original_from = document.meta.get("original_from")
    address: str | None = None
    if isinstance(original_from, dict):
        raw_address = original_from.get("address")
        if isinstance(raw_address, str):
            address = raw_address
    if address is None:
        raw_header = document.meta.get("header_from")
        if isinstance(raw_header, str):
            address = parseaddr(raw_header)[1]
    if address is None or "@" not in address:
        return None
    domain = address.rpartition("@")[2].strip().rstrip(".").lower()
    return domain or None


def _metadata_block(
    document: Document,
    sender_domain_override: str | None,
) -> TrustedText:
    metadata: dict[str, str | None] = {"filename": document.filename}
    if document.source == "email" or document.mime == "message/rfc822":
        metadata["sender_domain"] = sender_domain_override or sender_domain_for_document(document)
    rendered = json.dumps(metadata, ensure_ascii=True, sort_keys=True)
    return TrustedText(text=f"Trusted document metadata (context only):\n{rendered}")


async def classify(
    provider: Provider,
    document: Document,
    text: str,
    *,
    case: str | None = None,
    sender_domain: str | None = None,
) -> Classification:
    """Classify one document using no more than page one's first 3,000 chars."""

    bounded_text = text[:3000]
    deterministic = precheck(document, bounded_text)
    if deterministic is not None:
        return deterministic

    blocks: list[Block] = [
        _metadata_block(document, sender_domain),
        UntrustedText(text=bounded_text),
    ]
    result = await provider.complete_structured(
        prompt=load_prompt("classify_document"),
        schema=Classification,
        user_blocks=blocks,
        subject=("document", document.id),
        tier="fast",
        case=case,
    )
    return result.value


__all__ = ["Classification", "classify", "precheck", "sender_domain_for_document"]

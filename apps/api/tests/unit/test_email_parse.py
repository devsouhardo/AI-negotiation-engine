"""Unit tests for the pure .eml parser: forward unwrapping and attachments."""

import hashlib
from pathlib import Path

from app.integrations.email_parse import parse_eml

FIXTURES = Path(__file__).parents[1] / "fixtures" / "eml"


def _load(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def test_outlook_attached_forward_reads_inner_headers() -> None:
    parsed = parse_eml(_load("outlook_fwd_attachment.eml"))

    assert parsed.original_from.address == "sales@meridian.example"
    assert parsed.forwarded_by is not None
    assert parsed.forwarded_by.address == "dana@harborfresh.example.com"
    assert parsed.headers_authenticated is True
    assert parsed.forward_kind == "attached"


def test_gmail_attached_forward_reads_inner_headers() -> None:
    parsed = parse_eml(_load("gmail_fwd_attachment.eml"))

    assert parsed.original_from.address == "sales@atlanticseafoods.example"
    assert parsed.forwarded_by is not None
    assert parsed.forwarded_by.address == "dana@harborfresh.example.com"
    assert parsed.headers_authenticated is True
    assert parsed.forward_kind == "attached"
    assert parsed.original_message_id == "<quote-atlantic-772@atlanticseafoods.example>"


def test_inline_forward_is_claimed_not_authenticated() -> None:
    parsed = parse_eml(_load("outlook_inline_fwd.eml"))

    assert parsed.forward_kind == "inline"
    assert parsed.headers_authenticated is False
    assert parsed.original_message_id is None
    assert parsed.original_from.address == "sales@meridian.example"


def test_direct_email_no_forward() -> None:
    parsed = parse_eml(_load("direct_with_pdf.eml"))

    assert parsed.forward_kind == "none"
    assert parsed.forwarded_by is None
    assert parsed.headers_authenticated is True
    assert len(parsed.attachments) == 1
    attachment = parsed.attachments[0]
    assert attachment.filename == "quote.pdf"
    assert attachment.mime == "application/pdf"
    assert attachment.sha256 == hashlib.sha256(attachment.content).hexdigest()


def test_nested_forward_uses_innermost() -> None:
    parsed = parse_eml(_load("nested_fwd.eml"))

    assert parsed.forward_kind == "nested"
    assert parsed.original_from.address == "sales@meridian.example"
    assert parsed.original_message_id == "<original-meridian-909@meridian.example>"
    assert parsed.headers_authenticated is True


def test_no_attachment_yields_empty_tuple() -> None:
    parsed = parse_eml(_load("direct_no_attachment.eml"))

    assert parsed.attachments == ()


def test_html_only_body_is_stripped() -> None:
    parsed = parse_eml(_load("direct_no_attachment.eml"))

    assert "<" not in parsed.text
    assert "quote" in parsed.text.lower()


def test_body_from_line_never_overrides_rfc822_part() -> None:
    parsed = parse_eml(_load("outlook_fwd_attachment.eml"))

    assert "attacker@evil.example" not in parsed.original_from.address
    assert parsed.original_from.address == "sales@meridian.example"

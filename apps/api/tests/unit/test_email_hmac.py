"""Unit tests for the inbound-email HMAC signature check."""

import hashlib
import hmac

from app.integrations.email_inbound import verify_signature

_SECRET = "test-inbound-email-secret"  # noqa: S105 -- local test-only HMAC key, never a real secret
_BODY = b"From: sales@example.com\r\nSubject: test\r\n\r\nbody\r\n"


def _sign(body: bytes, secret: str = _SECRET) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def test_valid_signature_accepts() -> None:
    signature = _sign(_BODY)

    assert verify_signature(_BODY, signature, _SECRET) is True


def test_tampered_body_rejects() -> None:
    signature = _sign(_BODY)
    tampered = _BODY + b"extra bytes appended by an attacker"

    assert verify_signature(tampered, signature, _SECRET) is False


def test_malformed_header_rejects() -> None:
    valid_digest = _sign(_BODY).removeprefix("sha256=")

    assert verify_signature(_BODY, valid_digest, _SECRET) is False
    assert verify_signature(_BODY, f"sha1={valid_digest}", _SECRET) is False
    assert verify_signature(_BODY, "", _SECRET) is False
    assert verify_signature(_BODY, "sha256=", _SECRET) is False

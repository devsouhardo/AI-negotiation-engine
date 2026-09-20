"""Unit tests for deterministic sender verification rules (issue #220).

These rules are pure, table-driven, and model-free (CLAUDE.md rule 2).
"""

from app.rules.sender import (
    Sender,
    SenderVerdict,
    _registrable_domain,
    check_sender,
)


def test_known_domain_authenticated_is_verified() -> None:
    sender = Sender(display_name="Bob", address="bob@apexpack.example")
    verdict = check_sender(sender, frozenset({"apexpack.example"}), headers_authenticated=True)
    assert verdict == SenderVerdict(
        status="verified",
        matched_domain="apexpack.example",
        reasons=(),
    )


def test_unknown_domain_no_claim_is_unknown() -> None:
    sender = Sender(display_name="New Vendor", address="hello@newvendor.example")
    verdict = check_sender(sender, frozenset({"apexpack.example"}), headers_authenticated=True)
    assert verdict == SenderVerdict(
        status="unknown",
        matched_domain=None,
        reasons=("domain_not_known",),
    )


def test_apex_pack_billing_is_lookalike_mismatch() -> None:
    sender = Sender(
        display_name="Apex Packaging Co Billing",
        address="ap@apex-pack-billing.example",
    )
    verdict = check_sender(sender, frozenset({"apexpack.example"}), headers_authenticated=True)
    assert verdict.status == "mismatch"
    assert verdict.matched_domain == "apexpack.example"
    assert "lookalike_domain" in verdict.reasons
    assert "display_name_claims_known_supplier" in verdict.reasons


def test_display_name_claim_with_foreign_domain_is_mismatch() -> None:
    sender = Sender(display_name="Meridian Supply", address="x@gmail.example")
    verdict = check_sender(
        sender, frozenset({"meridiansupplies.example"}), headers_authenticated=True
    )
    assert verdict.status == "mismatch"
    assert verdict.matched_domain == "meridiansupplies.example"
    assert "display_name_claims_known_supplier" in verdict.reasons


def test_cyrillic_confusable_is_mismatch() -> None:
    # Cyrillic small letter a (\u0430) used in the address
    sender = Sender(display_name="Billing", address="billing@apexp\u0430ck.example")
    verdict = check_sender(sender, frozenset({"apexpack.example"}), headers_authenticated=True)
    assert verdict.status == "mismatch"
    assert verdict.matched_domain == "apexpack.example"
    assert "lookalike_domain" in verdict.reasons


def test_edit_distance_two_on_long_label_is_mismatch() -> None:
    # crestlne is missing 'i' compared to crestline (edit distance 1, len 8 >= 6)
    sender = Sender(display_name="", address="x@crestlne.example")
    verdict = check_sender(sender, frozenset({"crestline.example"}), headers_authenticated=True)
    assert verdict.status == "mismatch"
    assert verdict.matched_domain == "crestline.example"
    assert "lookalike_domain" in verdict.reasons


def test_short_label_edit_distance_not_flagged() -> None:
    # abc vs abd is distance 1, but len is 3 (< 6), so edit distance must not fire
    sender = Sender(display_name="", address="x@abc.example")
    verdict = check_sender(sender, frozenset({"abd.example"}), headers_authenticated=True)
    assert verdict.status == "unknown"
    assert "lookalike_domain" not in verdict.reasons


def test_inline_forward_claiming_known_supplier_is_mismatch() -> None:
    sender = Sender(display_name="Apex Packaging", address="billing@apexpack.example")
    verdict = check_sender(sender, frozenset({"apexpack.example"}), headers_authenticated=False)
    assert verdict.status == "mismatch"
    assert "unauthenticated_headers" in verdict.reasons
    assert "display_name_claims_known_supplier" in verdict.reasons


def test_inline_forward_unknown_sender_is_unknown() -> None:
    sender = Sender(display_name="Random Person", address="person@random.example")
    verdict = check_sender(sender, frozenset({"apexpack.example"}), headers_authenticated=False)
    assert verdict.status == "unknown"
    assert verdict.reasons == ("domain_not_known",)


def test_verified_requires_authenticated_headers() -> None:
    # Exact known-domain match with headers_authenticated=False must NOT return verified
    sender = Sender(display_name="Bob", address="bob@apexpack.example")
    verdict = check_sender(sender, frozenset({"apexpack.example"}), headers_authenticated=False)
    assert verdict.status != "verified"
    assert verdict.status == "unknown"


def test_registrable_domain_idna_roundtrip() -> None:
    # Punycode form and Unicode confusable form normalize to the same registrable domain
    unicode_addr = "billing@apexp\u0430ck.example"
    punycode_addr = "billing@xn--apexpck-6fg.example"
    domain1 = _registrable_domain(unicode_addr)
    domain2 = _registrable_domain(punycode_addr)
    assert domain1 == domain2 == "apexp\u0430ck.example"


def test_prefix_rule_needs_min_known_label_length() -> None:
    # A short known label (len 3 < 6) must not trigger prefix match on sender label
    sender = Sender(display_name="", address="x@abcde.example")
    verdict = check_sender(sender, frozenset({"abc.example"}), headers_authenticated=True)
    assert verdict.status == "unknown"
    assert "lookalike_domain" not in verdict.reasons

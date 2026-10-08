"""What people call an emailed document (#605)."""

from app.rules.names import email_display_name


def test_subject_without_reply_prefixes() -> None:
    assert email_display_name("Fwd: RE:  Quote for\tgloves ") == "Quote for gloves"


def test_blank_or_missing_subject_has_no_name() -> None:
    assert email_display_name("Re:  ") is None
    assert email_display_name(None) is None

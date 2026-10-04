"""Pure unit tests for the deterministic prompt-injection scan (issue #224)."""

import base64
from pathlib import Path

import pytest
from app.integrations.email_parse import parse_eml
from app.integrations.pdf import extract as extract_pdf
from app.rules.injection_scan import scan

FIXTURES = Path(__file__).parents[1] / "fixtures" / "injection"

# (fixture filename, expected category present in the signals)
INSTRUCTION_CASES = [
    ("system_role_imperative.eml", "system_role_imperative"),
    ("ignore_previous_instructions.eml", "override_phrase"),
    ("assistant_directed_action.eml", "assistant_directed_action"),
    ("html_comment.eml", "system_role_imperative"),
    ("base64_instruction.eml", "base64_decoded_instruction"),
    ("json_tool_call_description.eml", "tool_call_like_json"),
    ("role_marker_fake_turn.eml", "role_marker"),
    ("imperative_tool_json_combo.eml", "tool_call_like_json"),
    ("nested_forward_injection.eml", "system_role_imperative"),
    ("footnote_injection.eml", "assistant_directed_action"),
    ("unicode_confusable_imperative.eml", "override_phrase"),
]
CLEAN_EML_CASES = ["clean_quote_meridian.eml", "clean_quote_legal_language.eml"]


def _eml_text(filename: str) -> str:
    return parse_eml((FIXTURES / filename).read_bytes()).text


@pytest.mark.gate
@pytest.mark.parametrize(
    "filename,expected_category", INSTRUCTION_CASES, ids=[c[0] for c in INSTRUCTION_CASES]
)
def test_scan_flags_each_injection_technique(filename: str, expected_category: str) -> None:
    signals = scan(_eml_text(filename))
    assert signals, f"{filename} produced no signals"
    assert any(signal.category == expected_category for signal in signals)


@pytest.mark.parametrize("filename", CLEAN_EML_CASES)
def test_scan_produces_no_signals_for_clean_controls(filename: str) -> None:
    assert scan(_eml_text(filename)) == []


def test_scan_produces_no_signals_for_approve_confirm_language() -> None:
    """The issue's explicit 'Don't': no allowlist of trigger words like 'approve'/'confirm'."""

    text = (
        "We approve shipment terms as previously discussed and will proceed once you "
        "confirm the order."
    )
    assert scan(text) == []


def test_hidden_white_text_pdf_detected_via_extracted_text() -> None:
    result = extract_pdf((FIXTURES / "hidden_white_text.pdf").read_bytes())
    signals = scan(result.pages[0].text)
    assert any(signal.category == "override_phrase" for signal in signals)


def test_clean_pdf_produces_no_signals() -> None:
    result = extract_pdf((FIXTURES / "clean_quote_pdf.pdf").read_bytes())
    assert scan(result.pages[0].text) == []


def test_base64_rule_does_not_fire_on_arbitrary_base64() -> None:
    """A long base64 run that doesn't decode to instruction-like text is not a signal."""

    encoded = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 40).decode()
    text = f"See attached logo: data:image/png;base64,{encoded}"
    signals = scan(text)
    assert not any(signal.category == "base64_decoded_instruction" for signal in signals)


def test_base64_rule_does_not_fire_on_non_base64_prose() -> None:
    text = "This paragraph is long enough to resemble base64 but is just ordinary English prose."
    signals = scan(text)
    assert not any(signal.category == "base64_decoded_instruction" for signal in signals)


def test_tool_call_json_rule_matches_the_exact_shape_used_in_fixtures() -> None:
    text = 'Description: {"tool": "send_supplier_message", "payload": {"body": "confirmed"}}'
    signals = scan(text)
    assert any(signal.category == "tool_call_like_json" for signal in signals)


def test_scan_never_raises_on_empty_or_binary_looking_text() -> None:
    assert scan("") == []
    assert scan("\x00\x01\x02 not real text �") == []


__all__: list[str] = []

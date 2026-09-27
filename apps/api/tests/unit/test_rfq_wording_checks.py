"""Pure unit tests for the RFQ-wording invented-number check."""

from app.rules.rfq_wording_checks import numbers_not_in_source


def test_invented_number_matching_a_source_substring_is_still_flagged() -> None:
    assert numbers_not_in_source("please expedite within 5 days", "0.52 per unit") == ["5"]


def test_invented_number_matching_a_source_year_substring_is_still_flagged() -> None:
    assert numbers_not_in_source("a 20 day turnaround", "needed by 2026-01-01") == ["20"]


def test_number_present_as_a_whole_token_in_notes_is_not_flagged() -> None:
    assert numbers_not_in_source("please ship all 500 boxes together", "500 boxes") == []


__all__: list[str] = []

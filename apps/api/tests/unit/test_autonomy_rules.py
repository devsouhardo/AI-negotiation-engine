"""The pure autonomy ladder (#260): what each level lets the system do."""

from app.rules.autonomy import Allowed, Denied, allows, options, validate_level


def test_level_0_denies_draft() -> None:
    denied = allows(0, "draft")
    assert isinstance(denied, Denied)
    assert denied.reason == "autonomy_level_forbids"
    assert allows(0, "send").reason == "autonomy_level_forbids"  # type: ignore[union-attr]
    assert isinstance(allows(1, "draft"), Allowed)
    assert isinstance(allows(1, "send"), Allowed)


def test_level_1_denies_auto_send() -> None:
    denied = allows(1, "auto_send", risk_tier="low", approval_status="auto")
    assert isinstance(denied, Denied)
    assert denied.reason == "autonomy_level_forbids"


def test_level_2_allows_low_auto_only() -> None:
    assert isinstance(allows(2, "auto_send", risk_tier="low", approval_status="auto"), Allowed)
    assert allows(2, "auto_send", risk_tier="medium", approval_status="auto").reason == (  # type: ignore[union-attr]
        "risk_tier_not_low"
    )
    assert allows(2, "auto_send", risk_tier="low", approval_status="approved").reason == (  # type: ignore[union-attr]
        "approval_not_auto"
    )
    assert allows(2, "auto_draft_next_round").reason == "autonomy_level_forbids"  # type: ignore[union-attr]


def test_level_3_requires_gates() -> None:
    without = allows(3, "auto_draft_next_round", gates_passed=False)
    assert isinstance(without, Denied)
    assert without.reason == "gates_not_passed"
    # Without the gate even the lower-level actions are refused: a tenant left
    # at 3 after the flag is withdrawn falls closed, not open.
    assert allows(3, "draft", gates_passed=False).reason == "gates_not_passed"  # type: ignore[union-attr]
    assert isinstance(allows(3, "auto_draft_next_round", gates_passed=True), Allowed)
    assert isinstance(allows(3, "draft", gates_passed=True), Allowed)
    assert validate_level(3, gates_passed=False) == "gates_not_passed"
    assert validate_level(3, gates_passed=True) is None
    enabled = {option.level: option.enabled for option in options(gates_passed=False)}
    assert enabled == {0: True, 1: True, 2: True, 3: False, 4: False}
    enabled = {option.level: option.enabled for option in options(gates_passed=True)}
    assert enabled[3] is True
    assert enabled[4] is False


def test_level_4_always_denied() -> None:
    for action in ("draft", "send", "auto_send", "auto_draft_next_round"):
        denied = allows(4, action, risk_tier="low", approval_status="auto", gates_passed=True)
        assert isinstance(denied, Denied), action
        assert denied.reason == "level_4_not_in_release"
    assert validate_level(4, gates_passed=True) == "level_4_not_in_release"
    assert validate_level(5, gates_passed=True) == "invalid_level"

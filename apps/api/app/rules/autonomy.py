"""The autonomy ladder, plan section 8, as pure rules (#260).

Levels: 0 copilot (recommend only), 1 draft (human sends), 2 bounded execution
(low-risk auto-send once a transport exists), 3 bounded negotiation (only
while the global ``GATES_PASSED`` platform flag is set), 4 never in this
release. Every send, draft and reassess path asks ``allows`` before acting;
settings validation asks ``validate_level`` before storing a level.
"""

from dataclasses import dataclass
from typing import Literal

type Action = Literal["draft", "send", "auto_send", "auto_draft_next_round"]

MAX_LEVEL = 4
MAX_LEVEL_WITHOUT_GATES = 2
GATED_LEVEL = 3

_MIN_LEVEL: dict[str, int] = {
    "draft": 1,
    "send": 1,  # the mailto handoff; a human still presses send
    "auto_send": 2,
    "auto_draft_next_round": 3,
}

LEVEL_LABELS: dict[int, str] = {
    0: "Copilot: the system only recommends",
    1: "Draft: AI drafts, a human sends",
    2: "Bounded execution: low-risk asks auto-send with an auto approval",
    3: "Bounded negotiation: may also draft the next round after a counter",
    4: "Autonomous: not available in this release",
}


@dataclass(frozen=True, slots=True)
class Allowed:
    pass


@dataclass(frozen=True, slots=True)
class Denied:
    reason: str


@dataclass(frozen=True, slots=True)
class AutonomyOption:
    """One selectable level for the policy screen, with why it is disabled."""

    level: int
    label: str
    enabled: bool
    reason: str | None


def validate_level(level: int, *, gates_passed: bool) -> str | None:
    """Why ``level`` may not be stored, or ``None`` when it may."""

    if level < 0 or level > MAX_LEVEL:
        return "invalid_level"
    if level == MAX_LEVEL:
        return "level_4_not_in_release"
    if level == GATED_LEVEL and not gates_passed:
        return "gates_not_passed"
    return None


def allows(
    level: int,
    action: Action,
    *,
    risk_tier: str | None = None,
    approval_status: str | None = None,
    gates_passed: bool = False,
) -> Allowed | Denied:
    """Decide whether a tenant at ``level`` may take ``action`` right now."""

    invalid = validate_level(level, gates_passed=gates_passed)
    if invalid is not None:
        return Denied(invalid)
    if level < _MIN_LEVEL[action]:
        return Denied("autonomy_level_forbids")
    if action == "auto_send":
        if risk_tier != "low":
            return Denied("risk_tier_not_low")
        if approval_status != "auto":
            return Denied("approval_not_auto")
    return Allowed()


def options(*, gates_passed: bool) -> list[AutonomyOption]:
    """Every level with whether it can be selected and why not."""

    result: list[AutonomyOption] = []
    for level in range(MAX_LEVEL + 1):
        reason = validate_level(level, gates_passed=gates_passed)
        result.append(
            AutonomyOption(
                level=level, label=LEVEL_LABELS[level], enabled=reason is None, reason=reason
            )
        )
    return result


__all__ = [
    "GATED_LEVEL",
    "LEVEL_LABELS",
    "MAX_LEVEL",
    "MAX_LEVEL_WITHOUT_GATES",
    "Action",
    "Allowed",
    "AutonomyOption",
    "Denied",
    "allows",
    "options",
    "validate_level",
]

"""Only transitions implemented by the simulated workflow are enabled."""

from app.schemas.contracts import State

TRANSITIONS = {
    "RECEIVED": {"QUALIFIED", "CLARIFICATION_REQUIRED"},
    "CLARIFICATION_REQUIRED": {"PENDING_APPROVAL"},
    "QUALIFIED": {"CREATOR_MATCHED", "PENDING_APPROVAL", "CLARIFICATION_REQUIRED"},
    "CREATOR_MATCHED": {"PENDING_APPROVAL", "CLARIFICATION_REQUIRED"},
    "PENDING_APPROVAL": {"AWAITING_CREATOR", "AWAITING_BRAND", "REJECTED", "CONFIRMED"},
    "AWAITING_CREATOR": {"NEGOTIATING", "PENDING_APPROVAL"},
    "AWAITING_BRAND": {"NEGOTIATING", "PENDING_APPROVAL"},
    "NEGOTIATING": {"PENDING_APPROVAL", "CLARIFICATION_REQUIRED"},
}


def check_transition(current: State, target: State) -> None:
    if target not in TRANSITIONS.get(current, ()):
        raise ValueError(f"Invalid transition {current} -> {target}")

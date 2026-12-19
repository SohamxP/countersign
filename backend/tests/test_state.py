import pytest
from app.orchestration.state import check_transition


def test_review_before_simulation():
    check_transition("CREATOR_MATCHED", "PENDING_APPROVAL")
    check_transition("PENDING_APPROVAL", "AWAITING_CREATOR")


@pytest.mark.parametrize(
    ("current", "target"),
    [
        ("CREATOR_MATCHED", "AWAITING_CREATOR"),
        ("RECEIVED", "CONFIRMED"),
        ("NEGOTIATING", "CONFIRMED"),
        ("REJECTED", "PENDING_APPROVAL"),
    ],
)
def test_illegal(current, target):
    with pytest.raises(ValueError):
        check_transition(current, target)

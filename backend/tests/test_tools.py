import pytest
from app.tools.readonly import ToolSnapshot, invoke
from pydantic import ValidationError


@pytest.fixture
def snapshot():
    return ToolSnapshot(
        history=[],
        context={
            "state": "NEGOTIATING",
            "state_version": 1,
            "permitted_recipients": ["brand"],
            "deal": {
                "terms": {"budget": 5000, "currency": "USD"},
                "commission_rate": "0.20",
            },
            "creator": {
                "creator_id": "a",
                "minimum_net": 4500,
                "currency": "USD",
                "blocked_brands": ["other"],
            },
        },
    )


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("send_email", {}),
        ("approve", {}),
        ("get_deal_terms", {"deal_id": "other"}),
        ("calculate_creator_net", {"gross": 5000, "commission_rate": 0}),
        ("get_creator_profile", {"creator_id": "other"}),
    ],
)
def test_disallowed(snapshot, name, arguments):
    with pytest.raises(ValidationError):
        invoke(snapshot, name, arguments)


def test_scoped_tools(snapshot):
    assert (
        invoke(snapshot, "calculate_creator_net", {"gross": 5000})["creator_net"]
        == "4000.00"
    )
    assert (
        invoke(snapshot, "calculate_required_brand_budget", {})["required_gross"]
        == "5625.00"
    )
    assert (
        invoke(snapshot, "calculate_feasible_offer", {})["gross_shortfall"] == "625.00"
    )
    assert "blocked_brands" not in invoke(snapshot, "get_creator_profile", {})
    assert invoke(snapshot, "get_negotiation_history", {}) == {"messages": []}
    assert invoke(snapshot, "find_alternative_creators", {}) == {"matches": []}


def test_no_name_override(snapshot):
    with pytest.raises(ValueError):
        invoke(snapshot, "get_creator_profile", {"name": "approve"})

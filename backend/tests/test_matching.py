import pytest
from app.engines.matching import (
    Candidate,
    Deal,
    find_alternative_creators,
    rank_creators,
)


@pytest.fixture
def deal():
    return Deal(
        terms={
            "budget": 5625,
            "currency": "USD",
            "deadline": "2027-02-01T12:00:00Z",
            "exclusivity_days": 30,
        },
        commission_rate="0.20",
        brand_id="brand",
        platform="Instagram",
        niche="Fitness",
        audience="sports",
    )


def candidate(creator_id="a", **changes):
    return Candidate(
        **(
            {
                "creator_id": creator_id,
                "available": True,
                "max_exclusivity_days": 30,
                "blocked_brands": (),
                "minimum_net": 4500,
                "currency": "USD",
                "niche": "fitness",
                "platforms": ["instagram"],
                "audience": ["Sports"],
                "engagement": "0.1",
                "preferred_niches": ["fitness"],
                "past_performance": 1,
            }
            | changes
        )
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"available": False},
        {"available_from": "2027-02-02T00:00:00Z"},
        {"max_exclusivity_days": 29},
        {"blocked_brands": ["brand"]},
        {"platforms": []},
    ],
)
def test_conflicts(deal, changes):
    assert rank_creators(deal, [candidate(**changes)]) == []


def test_order_and_weights(deal):
    creators = [candidate(i) for i in "dcba"]
    matches = rank_creators(deal, creators)
    assert [m.creator_id for m in matches] == list("abc")
    assert matches[0].score == 100
    assert list(matches[0].components.values()) == [30, 25, 20, 10, 10, 5]
    assert [
        m.creator_id for m in find_alternative_creators(deal, creators, "b")
    ] == list("acd")


def test_unknowns(deal):
    (match,) = rank_creators(deal, [Candidate(creator_id="a")])
    assert match.score == 0
    assert "availability" in match.clarification
    assert "minimum_net" in match.clarification
    assert match.financial.status == "unknown"
    assert match.financial.creator_net is None


def test_shortfall_and_limit(deal):
    creator = candidate(minimum_net=5000)
    (match,) = rank_creators(deal, [creator])
    assert match.score == 75
    assert match.financial.gross_shortfall == 625
    assert not rank_creators(deal.model_copy(update={"gross_limit": 6000}), [creator])


def test_currency_mismatch(deal):
    (match,) = rank_creators(deal, [candidate(currency="EUR")])
    assert "currency_alignment" in match.clarification
    assert match.financial.required_gross is None


def test_cap_below_campaign_budget_still_allows_cheaper_creators(deal):
    capped = deal.model_copy(update={"gross_limit": 5000})
    (match,) = rank_creators(capped, [candidate(minimum_net=4000), candidate("b")])
    assert match.creator_id == "a"
    assert match.financial.creator_net == 4000
    assert deal.terms.budget == 5625

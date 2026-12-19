import json
from pathlib import Path

import pytest
from app.engines.policy import (
    ReviewContext,
    validate_counteroffer,
    validate_proposed_action,
)
from app.schemas.contracts import Proposal


def proposal(**changes):
    data = json.loads(
        (Path(__file__).parents[1] / "fixtures/Proposal.json").read_text()
    )
    return Proposal.model_validate(data | changes)


def context(**changes):
    terms = {
        "budget": 5000,
        "currency": "USD",
        "deadline": "2027-02-01T00:00:00Z",
        "deliverables": ["Two Reels", "Three Stories"],
        "payment_terms": "Net 30",
        "usage_rights": "Organic only",
        "exclusivity_days": 30,
    }
    terms.update(changes.pop("terms", {}))
    deal = {
        "terms": terms,
        "commission_rate": "0.20",
        "platform": "Instagram",
        "brand_id": "brand",
    }
    deal.update(changes.pop("deal", {}))
    creator = {
        "creator_id": "creator",
        "minimum_net": 4500,
        "currency": "USD",
        "platforms": ["Instagram"],
        "blocked_brands": [],
        "available": True,
        "max_exclusivity_days": 30,
    }
    return ReviewContext(
        **(
            {
                "deal": deal,
                "creator": creator,
                "state": "NEGOTIATING",
                "state_version": 2,
                "permitted_recipients": ["brand", "creator"],
            }
            | changes
        )
    )


def test_budget_increase_requires_brand_first():
    assert validate_counteroffer(
        proposal(), context(), expected_version=2
    ).ready_for_review
    offer = proposal(recipient="creator")
    assert (
        "exceeds_brand_budget"
        in validate_counteroffer(offer, context(), expected_version=2).blockers
    )
    assert validate_counteroffer(
        offer, context(terms={"budget": 5625}), expected_version=2
    ).ready_for_review


@pytest.mark.parametrize(
    ("action", "facts", "error"),
    [
        ({"proposed_budget": "5624.99"}, {}, "financial_shortfall"),
        ({"currency": "EUR"}, {}, "currency_mismatch"),
        ({"max_exclusivity_days": 31}, {}, "unapproved_exclusivity_change"),
        ({"recipient": "manager"}, {}, "recipient_not_permitted"),
        ({"action": "pitch"}, {}, "recipient_not_permitted"),
        ({"action": "clarify"}, {}, "unexpected_offer_terms"),
        ({}, {"permitted_recipients": []}, "recipient_not_permitted"),
        ({}, {"state": "CONFIRMED"}, "state_not_reviewable"),
        ({}, {"state_version": 3}, "stale_version"),
        ({}, {"deal": {"gross_limit": 5500}}, "financial_over_limit"),
        ({}, {"deal": {"commission_rate": None}}, "financial_unknown"),
        ({}, {"terms": {"payment_terms": None}}, "missing_payment_terms"),
        ({}, {"terms": {"usage_rights": None}}, "missing_usage_rights"),
        ({}, {"terms": {"exclusivity_days": None}}, "missing_exclusivity_days"),
        ({}, {"terms": {"deliverables": []}}, "missing_deliverables"),
        ({}, {"creator": None}, "missing_creator"),
    ],
)
def test_blockers(action, facts, error):
    result = validate_proposed_action(
        proposal(**action), context(**facts), expected_version=2
    )
    assert error in result.blockers
    assert not result.ready_for_review


def test_clarification_without_financial_terms():
    ask = proposal(
        action="clarify",
        proposed_budget=None,
        currency=None,
        max_exclusivity_days=None,
        draft_message="What are the payment terms?",
    )
    facts = context(creator=None, terms={"payment_terms": None}, state="QUALIFIED")
    assert validate_proposed_action(ask, facts, expected_version=2).ready_for_review
    assert not validate_counteroffer(ask, facts, expected_version=2).ready_for_review

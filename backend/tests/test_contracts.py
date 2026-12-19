from pathlib import Path

import pytest
from app.main import app
from app.schemas.contracts import (
    IncomingEmail,
    IngestAccepted,
    NegotiationContext,
    Proposal,
)
from pydantic import ValidationError

fixtures = Path(__file__).parents[1] / "fixtures"


@pytest.mark.parametrize(
    "model", [IncomingEmail, IngestAccepted, NegotiationContext, Proposal]
)
def test_handoff(model):
    data = model.model_validate_json((fixtures / f"{model.__name__}.json").read_text())
    assert model.__name__ in app.openapi()["components"]["schemas"]
    if model is NegotiationContext:
        assert data.campaign_terms.budget is None
    if model is Proposal:
        assert data.model_dump(mode="json")["proposed_budget"] == "5625"


@pytest.mark.parametrize(
    "change",
    [
        {"requires_approval": False},
        {"requires_approval": 1},
        {"currency": None},
        {"proposed_budget": 1.1},
        {"proposed_budget": "1.123"},
        {"send": True},
        {"recipient": "someone"},
    ],
)
def test_invalid_proposal(change):
    proposal = Proposal.model_validate_json((fixtures / "Proposal.json").read_text())
    with pytest.raises(ValidationError):
        Proposal.model_validate(proposal.model_dump() | change)

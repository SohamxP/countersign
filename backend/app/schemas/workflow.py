from typing import Literal

from pydantic import AwareDatetime, Field

from app.schemas.contracts import (
    CampaignTerms,
    Contract,
    Currency,
    Money,
    Proposal,
    State,
    Text,
)


class DemoSession(Contract):
    access_token: Text
    token_type: Literal["bearer"] = "bearer"
    simulated: Literal[True] = True


class Reply(Contract):
    event_id: Text
    sender_role: Literal["brand", "creator"]
    body: Text
    received_at: AwareDatetime


class Message(Contract):
    event_id: Text
    sender_role: Literal["brand", "creator", "manager"]
    direction: Literal["incoming", "outgoing"]
    content: Text
    occurred_at: AwareDatetime
    simulated: bool


class Confirmation(Contract):
    """Internal decision only. Never returned by the negotiation agent."""

    action: Literal["confirm"] = "confirm"
    offer_version: int
    creator_id: Text
    brand_event_id: Text
    creator_event_id: Text
    requires_approval: Literal[True] = True


class Action(Contract):
    id: Text
    status: Literal["pending", "approved", "rejected", "stale"]
    deal_version: int
    proposal: Proposal | Confirmation


class Offer(Contract):
    version: int
    status: Literal["proposed", "superseded", "confirmed", "rejected"]
    amount: Money
    currency: Currency
    terms: CampaignTerms


class DealView(Contract):
    id: Text
    state: State
    state_version: int
    creator_id: Text | None
    stalled_at: AwareDatetime | None
    campaign_terms: CampaignTerms
    messages: list[Message]
    actions: list[Action]
    offers: list[Offer]
    simulated: Literal[True] = True


class Decision(Contract):
    state_version: int = Field(ge=1, strict=True)
    notes: Text | None = None


class Approval(Decision):
    edited_draft: Text | None = None


class DealSummary(Contract):
    id: Text
    state: State
    state_version: int
    creator_id: Text | None
    stalled_at: AwareDatetime | None
    last_activity: AwareDatetime


class InboxMessage(Message):
    deal_id: Text
    sender: Text | None
    subject: str | None


class Dashboard(Contract):
    deals: int
    pending_actions: int
    creators: int
    simulated: Literal[True] = True

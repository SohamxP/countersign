from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]


def reject_float(value):
    if isinstance(value, float):
        raise ValueError("Send fractional money as a decimal string")  # noqa: TRY004 - Pydantic catches ValueError
    return value


Money = Annotated[
    Decimal, Field(ge=0, max_digits=14, decimal_places=2), BeforeValidator(reject_float)
]
Role = Literal["brand", "creator", "manager"]
State = Literal[
    "RECEIVED",
    "QUALIFIED",
    "CREATOR_MATCHED",
    "PENDING_APPROVAL",
    "AWAITING_CREATOR",
    "NEGOTIATING",
    "CONFIRMED",
    "COMPLETED",
    "REJECTED",
    "CLOSED",
    "LOST",
    "AWAITING_BRAND",
    "CLARIFICATION_REQUIRED",
]
Status = Literal["queued", "running", "completed", "failed"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class IncomingEmail(Contract):
    event_id: Text
    sender: Text
    subject: str
    body: Text
    received_at: AwareDatetime


class IngestAccepted(Contract):
    job_id: Text
    deal_id: Text
    status: Literal["queued"]


class CampaignTerms(Contract):
    budget: Money | None = None
    currency: Currency | None = None
    deliverables: tuple[Text, ...] | None = None
    deadline: AwareDatetime | None = None
    payment_terms: Text | None = None
    usage_rights: Text | None = None
    exclusivity_days: int | None = Field(None, ge=0)


class Evidence(Contract):
    field: Text
    source_event_id: Text
    excerpt: Text


class EmailAnalysis(Contract):
    classification: Literal["sponsorship", "spam", "suspicious", "other"]
    campaign_terms: CampaignTerms
    evidence: tuple[Evidence, ...]
    risks: tuple[Text, ...]
    missing_fields: tuple[Text, ...]
    acknowledgment_draft: Text | None = None


class ConversationMessage(Contract):
    event_id: Text
    sender_role: Role
    content: Text
    timestamp: AwareDatetime


class CreatorProfile(Contract):
    creator_id: Text | None = None
    name: Text | None = None
    niche: Text | None = None
    platforms: tuple[Text, ...] | None = None
    audience: Text | None = None
    preferences: tuple[Text, ...] | None = None
    availability: Text | None = None
    exclusivity: Text | None = None


class FinancialConstraints(Contract):
    minimum_net: Money | None = None
    gross_limit: Money | None = None
    currency: Currency | None = None


class AgencyPolicy(Contract):
    commission_rate: Decimal | None = Field(None, ge=0, lt=1)
    restrictions: tuple[Text, ...] = ()


class NegotiationContext(Contract):
    deal_id: Text
    state_version: int = Field(ge=1)
    campaign_terms: CampaignTerms
    creator_profile: CreatorProfile
    financial_constraints: FinancialConstraints
    conversation_history: tuple[ConversationMessage, ...]
    agency_policy: AgencyPolicy


class Interpretation(Contract):
    intent: Literal[
        "accept", "conditional_accept", "object", "clarify", "decline", "unknown"
    ]
    terms: CampaignTerms
    summary: Text


class Proposal(Contract):
    action: Literal[
        "pitch",
        "counteroffer",
        "clarify",
        "decline",
        "rematch",
        "escalate",
        "follow_up",
    ]
    recipient: Role
    proposed_budget: Money | None = None
    currency: Currency | None = None
    max_exclusivity_days: int | None = Field(None, ge=0)
    reason: Text
    draft_message: Text
    requires_approval: Literal[True]

    @field_validator("requires_approval", mode="before")
    @classmethod
    def require_true(cls, value):
        if value is not True:
            raise ValueError("Approval must be required")
        return value

    @model_validator(mode="after")
    def check_currency(self):
        if self.proposed_budget is not None and self.currency is None:
            raise ValueError("A proposal with a budget requires currency")
        return self


class Activity(Contract):
    provider: Text
    model: Text
    tools: tuple[Text, ...]
    latency_ms: int = Field(ge=0)
    input_tokens: int | None = Field(None, ge=0)
    output_tokens: int | None = Field(None, ge=0)
    summary: Text


class JobStatus(Contract):
    job_id: Text
    deal_id: Text
    status: Status
    activity: tuple[Activity, ...] = ()

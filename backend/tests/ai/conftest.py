"""Shared fixtures for DealPilot AI unit tests."""

from __future__ import annotations

import os
from decimal import Decimal

import pytest

os.environ.setdefault("AI_MODE", "scripted")
from app.ai.config import AIConfig
from app.schemas.contracts import (
    CampaignTerms,
    ConversationMessage,
    IncomingEmail,
    NegotiationContext,
)
from app.tools.readonly import ToolSnapshot


@pytest.fixture
def ai_config() -> AIConfig:
    return AIConfig(
        ai_mode="test",
        openrouter_api_key="sk-or-test-key-1234567890",
        primary_model="nvidia/nemotron-3.5-super-vl:free",
        fallback_model="nvidia/nemotron-3.5-lightning:free",
        negotiation_mode="agentic",
        recovery_mode="agentic",
        timeout=30,
        max_retries=2,
        max_tool_iterations=4,
        max_tool_calls=6,
        daily_request_budget=45,
        requests_per_minute=15,
        dev_cache=False,
    )


@pytest.fixture
def sample_email() -> IncomingEmail:
    return IncomingEmail(
        event_id="evt-001",
        sender="partnerships@acme-fit.example",
        subject="Fitness campaign",
        body=(
            "USD 6000 gross for two Instagram Reels by 2030-06-01 UTC. "
            "Net 30. Organic only. No exclusivity."
        ),
        received_at="2026-12-19T18:00:00Z",
    )


@pytest.fixture
def sample_context() -> NegotiationContext:
    return NegotiationContext(
        deal_id="deal-001",
        state_version=2,
        campaign_terms=CampaignTerms(
            budget=Decimal("5000.00"),
            currency="USD",
            deliverables=("Two Reels", "Three Stories"),
            deadline="2030-06-01T00:00:00Z",
            payment_terms="Net 30",
            usage_rights="Organic only",
            exclusivity_days=30,
        ),
        creator_profile={
            "creator_id": "creator-a",
            "niche": "fitness",
            "platforms": ("Instagram",),
        },
        financial_constraints={
            "minimum_net": Decimal("4500.00"),
            "gross_limit": Decimal("7000.00"),
            "currency": "USD",
        },
        conversation_history=(
            ConversationMessage(
                event_id="evt-001",
                sender_role="brand",
                content="We offer USD 5000 gross for two Reels and three Stories.",
                timestamp="2026-12-19T18:00:00Z",
            ),
        ),
        agency_policy={"commission_rate": Decimal("0.20")},
    )


@pytest.fixture
def sample_snapshot() -> ToolSnapshot:
    return ToolSnapshot(
        context={
            "state": "NEGOTIATING",
            "state_version": 2,
            "permitted_recipients": ["brand", "creator", "manager"],
            "deal": {
                "brand_id": "brand-fit",
                "commission_rate": "0.20",
                "gross_limit": "7000.00",
                "platform": "Instagram",
                "niche": "fitness",
                "terms": {
                    "budget": "5000.00",
                    "currency": "USD",
                    "deliverables": ["Two Reels", "Three Stories"],
                    "deadline": "2030-06-01T00:00:00Z",
                    "payment_terms": "Net 30",
                    "usage_rights": "Organic only",
                    "exclusivity_days": 30,
                },
            },
            "creator": {
                "creator_id": "creator-a",
                "minimum_net": "4500.00",
                "currency": "USD",
                "niche": "fitness",
                "platforms": ["Instagram"],
                "available": True,
                "max_exclusivity_days": 30,
                "blocked_brands": [],
            },
        },
        history=(
            ConversationMessage(
                event_id="evt-001",
                sender_role="brand",
                content="We offer USD 5000 gross for two Reels and three Stories.",
                timestamp="2026-12-19T18:00:00Z",
            ),
        ),
    )

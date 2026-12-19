"""Tests for exact-substring evidence validation."""

from __future__ import annotations

from app.ai.validation import (
    evidence_matches_email,
    strip_unverified_evidence,
    validate_evidence,
)
from app.schemas.contracts import EmailAnalysis, Evidence


def test_exact_match_passes_and_variants_fail():
    source = "We offer USD 6000 gross for two Instagram Reels."
    assert validate_evidence(source, "USD 6000 gross") is True
    assert validate_evidence(source, "usd 6000 gross") is False  # case mismatch
    assert validate_evidence(source, "USD  6000 gross") is False  # whitespace mismatch
    assert validate_evidence(source, "budget of $6000") is False  # paraphrase
    assert validate_evidence(source, "") is False


def test_evidence_checks_source_event_id(sample_email):
    good = Evidence(field="budget", source_event_id=sample_email.event_id, excerpt="USD 6000")
    wrong_id = Evidence(field="budget", source_event_id="wrong", excerpt="USD 6000")
    assert evidence_matches_email(sample_email, good) is True
    assert evidence_matches_email(sample_email, wrong_id) is False


def test_strip_unverified_drops_evidence_and_clears_unsupported_field(sample_email):
    analysis = EmailAnalysis(
        classification="sponsorship",
        campaign_terms={"budget": "6000", "currency": "USD", "payment_terms": "Net 30"},
        evidence=(
            Evidence(field="budget", source_event_id=sample_email.event_id, excerpt="USD 6000"),
            Evidence(field="currency", source_event_id=sample_email.event_id, excerpt="USD"),
            Evidence(field="payment_terms", source_event_id=sample_email.event_id, excerpt="Net thirty"),
        ),
        risks=(),
        missing_fields=(),
    )
    cleaned = strip_unverified_evidence(sample_email, analysis)
    assert cleaned.campaign_terms.budget == 6000
    assert cleaned.campaign_terms.currency == "USD"
    assert cleaned.campaign_terms.payment_terms is None
    assert "payment_terms" in cleaned.missing_fields
    assert len(cleaned.evidence) == 2

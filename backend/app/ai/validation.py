"""Pydantic validation, bounded single-retry JSON repair, and exact-excerpt evidence checks."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.ai.errors import AIOutputInvalid
from app.ai.providers.base import BaseLLMProvider, extract_json_text
from app.schemas.contracts import CampaignTerms, EmailAnalysis, Evidence, IncomingEmail

T = TypeVar("T", bound=BaseModel)

_MONEY_KEYS = frozenset(
    {"budget", "proposed_budget", "minimum_net", "gross_limit", "gross"}
)


def normalize_money_fields(value: Any, *, _key: str | None = None) -> Any:
    """Convert JSON float money values into decimal strings without losing precision.

    ``contracts.Money`` rejects Python floats, while ``json.loads`` parses numbers
    like ``5625.0`` as float. Converting floats to ``str(Decimal(str(x)))`` keeps
    exact decimals (so invalid precision like ``1.123`` still fails Pydantic).
    """
    if isinstance(value, float) and _key in _MONEY_KEYS:
        return str(Decimal(str(value)))
    if isinstance(value, dict):
        return {k: normalize_money_fields(v, _key=k) for k, v in value.items()}
    if isinstance(value, list):
        return [normalize_money_fields(item, _key=_key) for item in value]
    return value


def parse_and_validate(raw: str | dict[str, Any] | BaseModel, schema: type[T]) -> T:
    """Extract JSON, normalize float money values, and validate against ``schema``."""
    if isinstance(raw, schema):
        return raw
    if isinstance(raw, BaseModel):
        return schema.model_validate(raw.model_dump(mode="python"))
    if isinstance(raw, dict):
        normalized = normalize_money_fields(raw)
        return schema.model_validate(normalized)

    json_text = extract_json_text(str(raw))
    if not json_text:
        raise ValueError("Model returned empty output")
    parsed = json.loads(json_text)
    normalized = normalize_money_fields(parsed)
    return schema.model_validate(normalized)


async def validate_or_repair(
    raw: str | dict[str, Any] | BaseModel,
    schema: type[T],
    provider: BaseLLMProvider,
    messages: list[dict[str, Any]],
) -> T:
    """Validate model output against ``schema``; make at most ONE repair call on failure."""
    try:
        return parse_and_validate(raw, schema)
    except (ValidationError, json.JSONDecodeError, ValueError) as first_error:
        error_summary = str(first_error)[:1500]
        raw_preview = str(raw)[:2000]
        repair_messages = list(messages) + [
            {"role": "assistant", "content": raw_preview},
            {
                "role": "user",
                "content": (
                    "Your previous output was invalid and failed schema validation.\n"
                    f"Validation error:\n{error_summary}\n\n"
                    "Return ONLY a single corrected JSON object matching the required schema. "
                    "No markdown fences, no commentary, no extra fields. "
                    "Use decimal strings (e.g. \"5000.00\") for money amounts and timezone-aware "
                    "ISO-8601 timestamps (e.g. \"2030-06-01T00:00:00Z\")."
                ),
            },
        ]
        repaired_raw = await provider.generate(repair_messages)
        try:
            return parse_and_validate(repaired_raw, schema)
        except (ValidationError, json.JSONDecodeError, ValueError) as second_error:
            raise AIOutputInvalid(
                f"{schema.__name__} validation failed after 1 repair attempt: {second_error}"
            ) from None


def validate_evidence(source_text: str, excerpt: str) -> bool:
    """Exact case-sensitive substring check. No fuzzy matching or whitespace folding."""
    if not source_text or not excerpt:
        return False
    return excerpt in source_text


def evidence_matches_email(email: IncomingEmail, item: Evidence) -> bool:
    """Verify an Evidence item matches Gateway.analyze_email's exact provenance rule."""
    if item.source_event_id != email.event_id:
        return False
    return any(
        validate_evidence(field_text, item.excerpt)
        for field_text in (email.body, email.subject, email.sender)
    )


def partition_email_evidence(
    email: IncomingEmail, analysis: EmailAnalysis
) -> tuple[list[Evidence], list[Evidence]]:
    """Split analysis.evidence into (verified, invalid) items."""
    verified: list[Evidence] = []
    invalid: list[Evidence] = []
    for item in analysis.evidence:
        if evidence_matches_email(email, item):
            verified.append(item)
        else:
            invalid.append(item)
    return verified, invalid


def strip_unverified_evidence(
    email: IncomingEmail, analysis: EmailAnalysis
) -> EmailAnalysis:
    """Drop unverified evidence and clear any campaign term lacking verified evidence."""
    verified, invalid = partition_email_evidence(email, analysis)
    if not invalid:
        return analysis

    verified_fields = {
        item.field.removeprefix("campaign_terms.") for item in verified
    }
    term_updates: dict[str, Any] = {}
    dropped_fields: list[str] = []
    for field_name in CampaignTerms.model_fields:
        if getattr(analysis.campaign_terms, field_name) is not None and field_name not in verified_fields:
            term_updates[field_name] = None
            dropped_fields.append(field_name)

    missing = list(dict.fromkeys([*analysis.missing_fields, *dropped_fields]))
    risks = list(analysis.risks)
    if dropped_fields:
        risks.append(
            "Dropped unverified extracted field(s): " + ", ".join(dropped_fields)
        )
    else:
        risks.append("Removed one or more unverified evidence excerpts.")

    updated_terms = analysis.campaign_terms.model_copy(update=term_updates)
    return analysis.model_copy(
        update={
            "campaign_terms": updated_terms,
            "evidence": tuple(verified),
            "missing_fields": tuple(missing),
            "risks": tuple(dict.fromkeys(risks)),
        }
    )

"""Deterministic matching over trusted, workspace-scoped inputs."""

from collections.abc import Iterable
from decimal import Decimal
from typing import Annotated, Literal

from app.engines.finance import Feasibility, Rate, calculate_feasible_offer
from app.schemas.contracts import CampaignTerms, Contract, Currency, Money, Text
from pydantic import AwareDatetime, Field, StrictBool

Unit = Annotated[Decimal, Field(ge=0, le=1)]
Check = Literal["pass", "conflict", "unknown"]


class Deal(Contract):
    terms: CampaignTerms
    commission_rate: Rate | None = None
    gross_limit: Money | None = None
    niche: Text | None = None
    platform: Text | None = None
    audience: Text | None = None
    brand_id: Text | None = None


class Candidate(Contract):
    creator_id: Text
    minimum_net: Money | None = None
    currency: Currency | None = None
    niche: Text | None = None
    platforms: tuple[Text, ...] | None = None
    audience: tuple[Text, ...] | None = None
    engagement: Unit | None = None
    preferred_niches: tuple[Text, ...] | None = None
    past_performance: Unit | None = None
    available_from: AwareDatetime | None = None
    max_exclusivity_days: int | None = Field(None, ge=0, strict=True)
    blocked_brands: tuple[Text, ...] | None = None
    available: StrictBool | None = None


class Match(Contract):
    creator_id: Text
    score: Decimal
    components: dict[str, Decimal]
    checks: dict[str, Check]
    financial: Feasibility
    evidence: tuple[str, ...]
    clarification: tuple[str, ...]


def check_availability(deal: Deal, creator: Candidate) -> Check:
    if creator.available is False:
        return "conflict"
    if deal.terms.deadline is None:
        return "unknown"
    if creator.available_from is not None:
        return "pass" if creator.available_from <= deal.terms.deadline else "conflict"
    return "pass" if creator.available else "unknown"


def check_exclusivity(deal: Deal, creator: Candidate) -> Check:
    days = deal.terms.exclusivity_days
    if days == 0:
        return "pass"
    if days is None or creator.max_exclusivity_days is None:
        return "unknown"
    return "pass" if days <= creator.max_exclusivity_days else "conflict"


def contains(target, values):
    if target is None or values is None:
        return None
    return target.casefold() in {v.casefold() for v in values}


def constraints(deal: Deal, creator: Candidate) -> dict[str, Check]:
    blocked = creator.blocked_brands
    brand: Check = "unknown"
    if deal.brand_id and blocked is not None:
        brand = "conflict" if deal.brand_id in blocked else "pass"
    platform = contains(deal.platform, creator.platforms)
    return {
        "availability": check_availability(deal, creator),
        "exclusivity": check_exclusivity(deal, creator),
        "brand": brand,
        "platform": "unknown"
        if platform is None
        else "pass"
        if platform
        else "conflict",
    }


def assess_finances(deal: Deal, creator: Candidate) -> Feasibility:
    return calculate_feasible_offer(
        budget=deal.terms.budget,
        currency=deal.terms.currency,
        minimum_net=creator.minimum_net,
        creator_currency=creator.currency,
        commission_rate=deal.commission_rate,
        gross_limit=deal.gross_limit,
    )


def rank_creators(deal: Deal, creators: Iterable[Candidate]) -> list[Match]:
    matches = []
    seen = set()
    for creator in creators:
        if creator.creator_id in seen:
            raise ValueError("Duplicate creator ID")
        seen.add(creator.creator_id)
        checks = constraints(deal, creator)
        if "conflict" in checks.values():
            continue
        # A campaign budget is an upper bound, not an offer to pay that amount.
        budget = deal.terms.budget
        effective = deal
        if (
            budget is not None
            and deal.gross_limit is not None
            and budget > deal.gross_limit
        ):
            capped = deal.terms.model_copy(update={"budget": deal.gross_limit})
            effective = deal.model_copy(update={"terms": capped})
        financial = assess_finances(effective, creator)
        if financial.status == "over_limit":
            continue
        signals = {
            "niche": (
                30,
                contains(deal.niche, (creator.niche,) if creator.niche else None),
            ),
            "financial": (
                25,
                None
                if financial.status == "unknown"
                else financial.status == "feasible",
            ),
            "audience": (20, contains(deal.audience, creator.audience)),
            "engagement": (
                10,
                min(creator.engagement * 10, 1)
                if creator.engagement is not None
                else None,
            ),
            "preferences": (10, contains(deal.niche, creator.preferred_niches)),
            "past_performance": (5, creator.past_performance),
        }
        components = {
            k: Decimal(weight) * (value or 0) for k, (weight, value) in signals.items()
        }
        missing = [key for key, check in checks.items() if check == "unknown"]
        missing.extend(financial.missing)
        evidence = tuple(
            f"{k}: {value}" for k, (_, value) in signals.items() if value is not None
        )
        if deal.niche and creator.niche:
            evidence += (f"Campaign niche {deal.niche}, creator niche {creator.niche}",)
        if creator.engagement is not None:
            evidence += (f"Engagement rate {creator.engagement:.2%}",)
        if financial.creator_net is not None:
            evidence += (
                f"{financial.currency} net {financial.creator_net} at gross {effective.terms.budget}, minimum {creator.minimum_net}",
            )
        matches.append(
            Match(
                creator_id=creator.creator_id,
                score=sum(components.values()),
                components=components,
                checks=checks,
                financial=financial,
                evidence=evidence,
                clarification=tuple(missing),
            )
        )
    return sorted(matches, key=lambda m: (-m.score, m.creator_id))[:3]


def find_alternative_creators(
    deal: Deal, creators: Iterable[Candidate], current_id: str
) -> list[Match]:
    return rank_creators(deal, (c for c in creators if c.creator_id != current_id))

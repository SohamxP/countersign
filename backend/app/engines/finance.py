"""Commission on gross. All amounts use the same two-decimal currency."""

from decimal import ROUND_CEILING, ROUND_DOWN, Decimal
from typing import Annotated, Literal

from app.schemas.contracts import Contract, Currency, Money, reject_float
from pydantic import BeforeValidator, Field, validate_call

Rate = Annotated[
    Decimal,
    Field(ge=0, lt=1, max_digits=11, decimal_places=10),
    BeforeValidator(reject_float),
]
CENT = Decimal("0.01")


class Feasibility(Contract):
    status: Literal["feasible", "shortfall", "unknown", "over_limit"]
    currency: Currency | None
    creator_net: Money | None = None
    required_gross: Money | None = None
    gross_shortfall: Money | None = None
    missing: tuple[str, ...] = ()


@validate_call(validate_return=True)
def calculate_creator_net(
    gross: Money, commission_rate: Rate, *, currency: Currency
) -> Money:
    return (gross * (1 - commission_rate)).quantize(CENT, rounding=ROUND_DOWN)


@validate_call(validate_return=True)
def calculate_required_brand_budget(
    minimum_net: Money, commission_rate: Rate, *, currency: Currency
) -> Money:
    return (minimum_net / (1 - commission_rate)).quantize(CENT, rounding=ROUND_CEILING)


@validate_call
def calculate_feasible_offer(
    *,
    budget: Money | None,
    currency: Currency | None,
    minimum_net: Money | None,
    creator_currency: Currency | None,
    commission_rate: Rate | None,
    gross_limit: Money | None = None,
) -> Feasibility:
    """gross_limit is a hard policy ceiling in the campaign currency."""
    facts = {
        "budget": budget,
        "currency": currency,
        "minimum_net": minimum_net,
        "creator_currency": creator_currency,
        "commission_rate": commission_rate,
    }
    missing = tuple(key for key, value in facts.items() if value is None)
    if currency and creator_currency and currency != creator_currency:
        missing += ("currency_alignment",)
    if missing:
        return Feasibility(status="unknown", currency=currency, missing=missing)
    net = calculate_creator_net(budget, commission_rate, currency=currency)
    required = calculate_required_brand_budget(
        minimum_net, commission_rate, currency=currency
    )
    gap = max(required - budget, Decimal("0.00"))
    status = "shortfall" if gap else "feasible"
    if gross_limit is not None and max(budget, required) > gross_limit:
        status = "over_limit"
    return Feasibility(
        status=status,
        currency=currency,
        creator_net=net,
        required_gross=required,
        gross_shortfall=gap,
    )

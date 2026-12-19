from decimal import Decimal

import pytest
from app.engines.finance import (
    calculate_creator_net,
    calculate_feasible_offer,
    calculate_required_brand_budget,
)
from pydantic import ValidationError


def test_handoff():
    result = calculate_feasible_offer(
        budget=5000,
        currency="USD",
        minimum_net=4500,
        creator_currency="USD",
        commission_rate="0.20",
    )
    assert result.status == "shortfall"
    assert result.creator_net == 4000
    assert result.required_gross == 5625
    assert result.gross_shortfall == 625


@pytest.mark.parametrize("rate", ["0", "0.2", "0.3333333333", "0.99"])
def test_smallest_sufficient_cent(rate):
    minimum = Decimal("125.01")
    gross = calculate_required_brand_budget(minimum, rate, currency="USD")
    assert calculate_creator_net(gross, rate, currency="USD") >= minimum
    assert (
        calculate_creator_net(gross - Decimal("0.01"), rate, currency="USD") < minimum
    )


@pytest.mark.parametrize(
    ("amount", "rate"),
    [
        (-1, 0),
        ("1.001", 0),
        (1, 1),
        (1, "-0.1"),
        (1, 0.1),
        (1.2, 0),
        ("NaN", 0),
        ("999999999999.99", "0.5"),
    ],
)
def test_invalid_money_or_rate(amount, rate):
    with pytest.raises(ValidationError):
        calculate_required_brand_budget(amount, rate, currency="USD")

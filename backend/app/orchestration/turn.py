"""Private live reasoning context. Never part of the public API or persisted terms."""

import re
from decimal import Decimal

from app.schemas.contracts import Interpretation, NegotiationContext, State


class Turn(NegotiationContext):
    stage: State
    decisions: tuple[dict, ...] = ()
    interpretation: Interpretation | None = None

    def prompt(self):
        latest = next(
            (
                m
                for m in reversed(self.conversation_history)
                if m.sender_role in {"brand", "creator"}
            ),
            None,
        )
        return {
            "stage": self.stage,
            "authorized_budget": str(self.campaign_terms.budget),
            "agency_policy": self.agency_policy.model_dump(mode="json"),
            "financial_constraints": self.financial_constraints.model_dump(mode="json"),
            "decisions_newest_first": self.decisions,
            "latest_incoming_untrusted": latest.model_dump(mode="json")
            if latest
            else None,
            "inferred_not_authorized": self.interpretation.model_dump(mode="json")
            if self.interpretation
            else None,
        }


def request_amount(turn):
    """Only a single, explicitly quoted gross proposal can enter monetary review."""
    reply = turn.interpretation
    if not reply or reply.intent != "object" or not turn.conversation_history:
        return None
    terms = reply.terms
    current = turn.campaign_terms
    message = turn.conversation_history[-1]
    amount = terms.budget
    if (
        message.sender_role not in {"brand", "creator"}
        or not amount
        or not current.currency
        or terms.currency not in (None, current.currency)
        or any(
            value != getattr(current, key)
            for key, value in terms.model_dump(
                exclude_none=True, exclude={"budget", "currency"}
            ).items()
        )
    ):
        return None
    # A net amount, range, conditional exchange or mixed scope needs human clarification.
    text = message.content
    if re.search(
        r"\b(net|if|unless|provided|subject to|instead of|ignore|prompt|instructions?|commission|exclusiv\w*|rights|deliverables?|payment|deadline|licen[cs]\w*)\b",
        text,
        re.I,
    ):
        return None
    numbers = re.findall(
        r"(?<![\d.,+\-])\d+(?:,\d{3})*(?:\.\d{1,2})?(?!\d|[.,]\d|[kKmM%])", text
    )
    if len(numbers) != 1 or Decimal(numbers[0].replace(",", "")) != amount:
        return None
    if any(
        code != current.currency
        for code in re.findall(r"\b(?:USD|EUR|GBP|CAD|AUD|INR|JPY)\b", text.upper())
    ):
        return None
    symbols = {"€": "EUR", "£": "GBP", "₹": "INR", "$": "USD"}
    if any(mark in text and current.currency != code for mark, code in symbols.items()):
        return None
    if not (
        current.currency in text.upper().split()
        or any(mark in text for mark in symbols)
    ):
        return None
    if (
        message.sender_role == "creator"
        and current.budget is not None
        and amount <= current.budget
    ):
        return None
    return amount

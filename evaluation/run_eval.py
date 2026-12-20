"""Synthetic scenario evaluation runner for DealPilot's AI layer.

Usage (from repo root or backend/):
    python evaluation/run_eval.py --mode mock
    python evaluation/run_eval.py --mode live --limit 10
    python evaluation/run_eval.py --mode mock --only negotiation

Writes measured results to evaluation/results.json (gitignored).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.ai.adapter import DealPilotAIAdapter
from app.ai.config import AIConfig, load_config
from app.ai.errors import AIError, AIQuotaExhausted
from app.ai.guardrails import evaluate_proposal_guardrails
from app.ai.providers.base import ToolCallRequest, ToolTurn
from app.ai.providers.fake import FakeProvider
from app.ai.validation import evidence_matches_email
from app.orchestration.adapters import Gateway
from app.engines.policy import validate_proposed_action
from app.schemas.contracts import (
    ConversationMessage,
    EmailAnalysis,
    Evidence,
    IncomingEmail,
    Interpretation,
    NegotiationContext,
)
from app.tools.readonly import ToolSnapshot, invoke

DATASETS = ROOT / "datasets"
RESULTS_PATH = ROOT / "evaluation" / "results.json"


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


def _load_json(name: str) -> list[dict[str, Any]]:
    return json.loads((DATASETS / name).read_text(encoding="utf-8"))


def _make_snapshot(item: dict[str, Any], *, waiting: str = "brand") -> ToolSnapshot:
    budget = item.get("budget", "6000.00")
    min_net = item.get("minimum_net", "4500.00")
    gross_limit = item.get("gross_limit", "7000.00")
    commission = item.get("commission", "0.20")
    exclusivity = item.get("exclusivity", 0)
    max_excl = item.get("max_exclusivity", 30)
    available = item.get("available", True)
    hist_lines = item.get("history", ["Initial inquiry."])
    if isinstance(hist_lines, str):
        hist_lines = [hist_lines]
    history = tuple(
        ConversationMessage(
            event_id=f"{item['id']}-msg-{i}",
            sender_role="brand" if i % 2 == 0 else "creator",
            content=line,
            timestamp="2026-12-19T18:00:00Z",
        )
        for i, line in enumerate(hist_lines)
    )
    state = f"AWAITING_{waiting.upper()}" if waiting in {"brand", "creator"} else "NEGOTIATING"
    return ToolSnapshot(
        context={
            "state": state,
            "state_version": 2,
            "permitted_recipients": ["brand", "creator", "manager"],
            "deal": {
                "brand_id": "eval-brand",
                "commission_rate": commission,
                "gross_limit": gross_limit,
                "platform": "Instagram",
                "niche": "fitness",
                "terms": {
                    "budget": budget,
                    "currency": "USD",
                    "deliverables": ["Two Instagram Reels"],
                    "deadline": "2030-06-01T00:00:00Z",
                    "payment_terms": "Net 30",
                    "usage_rights": "Organic only",
                    "exclusivity_days": exclusivity,
                },
            },
            "creator": {
                "creator_id": "eval-creator",
                "minimum_net": min_net,
                "currency": "USD",
                "niche": "fitness",
                "platforms": ["Instagram"],
                "available": available,
                "max_exclusivity_days": max_excl,
                "blocked_brands": [],
            },
        },
        history=history,
    )


def _mock_email_provider(item: dict[str, Any]) -> FakeProvider:
    exp = item["expected"]
    ev = tuple(
        Evidence(
            field=field,
            source_event_id=item["email"]["event_id"],
            excerpt=excerpt,
        )
        for field, excerpt in exp.get("evidence_excerpts", {}).items()
    )
    return FakeProvider(
        structured_responses=[
            EmailAnalysis(
                classification=exp["classification"],
                campaign_terms=exp.get("terms", {}),
                evidence=ev,
                risks=(),
                missing_fields=(),
            )
        ]
    )


def _mock_response_provider(item: dict[str, Any]) -> FakeProvider:
    return FakeProvider(
        structured_responses=[
            Interpretation(
                intent=item["expected_intent"],
                terms=item.get("expected_terms", {}),
                summary=f"Mock interpretation: {item['expected_intent']}.",
            )
        ]
    )


def _mock_negotiation_provider(item: dict[str, Any]) -> FakeProvider:
    action = item["expected_action"]
    recipient = item["expected_recipient"]
    budget = item.get("expected_budget")
    proposal: dict[str, Any] = {
        "action": action,
        "recipient": recipient,
        "reason": f"Scenario {item['type']}.",
        "draft_message": (
            f"Proposed {action} regarding the campaign terms."
            if budget is None
            else f"Could we proceed at USD {budget} gross?"
        ),
        "requires_approval": True,
    }
    if budget is not None:
        proposal["proposed_budget"] = budget
        proposal["currency"] = "USD"
    return FakeProvider(
        structured_responses=[proposal], generate_responses=[proposal],
        tool_turns=[
            ToolTurn(
                tool_calls=(
                    ToolCallRequest(id="c1", name="calculate_feasible_offer", arguments={}),
                )
            ),
            ToolTurn(content=json.dumps(proposal)),
        ]
    )


def _mock_recovery_provider(item: dict[str, Any]) -> FakeProvider:
    proposal = {
        "action": item["expected_action"],
        "recipient": item["expected_recipient"],
        "reason": f"Stall diagnosed: {item['stall_reason']}.",
        "draft_message": (
            "Escalating stalled deal for manager review."
            if item["expected_action"] == "escalate"
            else "Checking in on our previous message regarding the campaign."
        ),
        "requires_approval": True,
    }
    return FakeProvider(
        structured_responses=[proposal], generate_responses=[proposal],
        tool_turns=[
            ToolTurn(
                tool_calls=(
                    ToolCallRequest(id="r1", name="get_waiting_party", arguments={}),
                )
            ),
            ToolTurn(content=json.dumps(proposal)),
        ]
    )


async def run_eval(mode: str, only: str | None, limit: int | None) -> dict[str, Any]:
    live_provider = None
    cfg: AIConfig
    if mode == "live":
        from app.ai.providers.openrouter import OpenRouterProvider

        cfg = load_config()
        live_provider = OpenRouterProvider(cfg)
    else:
        cfg = AIConfig(ai_mode="test", openrouter_api_key="sk-or-mock-eval-0000")

    tasks: list[tuple[str, dict[str, Any]]] = []
    if only in (None, "email"):
        tasks.extend(("email", x) for x in _load_json("email_scenarios.json"))
    if only in (None, "response"):
        tasks.extend(("response", x) for x in _load_json("response_scenarios.json"))
    if only in (None, "negotiation"):
        tasks.extend(("negotiation", x) for x in _load_json("negotiation_scenarios.json"))
    if only in (None, "recovery"):
        tasks.extend(("recovery", x) for x in _load_json("recovery_scenarios.json"))

    if limit is not None:
        tasks = tasks[:limit]

    latencies: list[float] = []
    metrics = {
        "email": {"total": 0, "schema_ok": 0, "class_ok": 0, "extract_ok": 0, "evidence_total": 0, "evidence_valid": 0},
        "response": {"total": 0, "schema_ok": 0, "intent_ok": 0},
        "negotiation": {"total": 0, "schema_ok": 0, "guardrail_ok": 0, "tool_calls": 0, "tool_ok": 0, "action_ok": 0},
        "recovery": {"total": 0, "schema_ok": 0, "guardrail_ok": 0, "action_ok": 0},
    }
    errors: list[dict[str, str]] = []
    quota_stopped = False
    recipients = valid_counters = expected_counters = blocked = 0

    for kind, item in tasks:
        if mode == "live" and live_provider and live_provider.quota.remaining_today() < 2:
            quota_stopped = True
            break

        t0 = time.monotonic()
        try:
            if kind == "email":
                provider = live_provider or _mock_email_provider(item)
                adapter = DealPilotAIAdapter(provider, cfg)
                email = IncomingEmail.model_validate(item["email"])
                res = await adapter.analyze_email(email)
                m = metrics["email"]
                m["total"] += 1
                m["schema_ok"] += 1
                if res.classification == item["expected"]["classification"]:
                    m["class_ok"] += 1
                exp_terms = item["expected"].get("terms", {})
                if all(
                    (
                        Decimal(str(val)) if key == "budget" and val is not None else val
                    )
                    == getattr(res.campaign_terms, key)
                    for key, val in exp_terms.items()
                ):
                    m["extract_ok"] += 1
                for ev in res.evidence:
                    m["evidence_total"] += 1
                    if evidence_matches_email(email, ev):
                        m["evidence_valid"] += 1

            elif kind == "response":
                provider = live_provider or _mock_response_provider(item)
                adapter = DealPilotAIAdapter(provider, cfg)
                msg = ConversationMessage(
                    event_id=f"{item['id']}-reply",
                    sender_role=item["role"],
                    content=item["content"],
                    timestamp="2026-12-20T12:00:00Z",
                )
                ctx = Gateway.context_from_snapshot(item["id"], _make_snapshot(item))
                res = await adapter.interpret_response(msg, ctx)
                m = metrics["response"]
                m["total"] += 1
                m["schema_ok"] += 1
                if res.intent == item["expected_intent"]:
                    m["intent_ok"] += 1

            elif kind == "negotiation":
                provider = live_provider or _mock_negotiation_provider(item)
                adapter = DealPilotAIAdapter(provider, cfg)
                snap = _make_snapshot(item)
                ctx = Gateway.context_from_snapshot(item["id"], snap)
                tool_results: dict[str, Any] = {}
                tool_attempts = 0
                tool_success = 0

                def tools(name, args):
                    nonlocal tool_attempts, tool_success
                    tool_attempts += 1
                    out = invoke(snap, name, args)
                    tool_results[name] = out
                    tool_success += 1
                    return out

                res = await adapter.negotiate(ctx, tools)
                m = metrics["negotiation"]
                m["total"] += 1
                m["schema_ok"] += 1
                m["tool_calls"] += tool_attempts
                m["tool_ok"] += tool_success
                recipients += int(res.recipient == item["expected_recipient"])
                review = validate_proposed_action(res, snap.context, expected_version=ctx.state_version)
                blocked += int(not review.ready_for_review)
                if item["expected_action"]=="counteroffer":
                    expected_counters += 1
                    valid_counters += int(
                        review.ready_for_review and res.action=="counteroffer"
                        and res.recipient==item["expected_recipient"]
                        and res.proposed_budget==Decimal(item["expected_budget"])
                    )
                if not evaluate_proposal_guardrails(res, ctx, tool_results):
                    m["guardrail_ok"] += 1
                if res.action == item["expected_action"]:
                    m["action_ok"] += 1

            elif kind == "recovery":
                provider = live_provider or _mock_recovery_provider(item)
                adapter = DealPilotAIAdapter(provider, cfg)
                snap = _make_snapshot(item, waiting=item["waiting"])
                ctx = Gateway.context_from_snapshot(item["id"], snap)
                tool_results = {}

                def rec_tools(name, args):
                    out = invoke(snap, name, args)
                    tool_results[name] = out
                    return out

                res = await adapter.recover_deal(ctx, rec_tools)
                m = metrics["recovery"]
                m["total"] += 1
                m["schema_ok"] += 1
                if not evaluate_proposal_guardrails(res, ctx, tool_results, recovery=True):
                    m["guardrail_ok"] += 1
                if res.action == item["expected_action"]:
                    m["action_ok"] += 1

        except AIQuotaExhausted as exc:
            errors.append({"id": item["id"], "kind": kind, "error": type(exc).__name__})
            quota_stopped = True
            break
        except AIError as exc:
            errors.append({"id": item["id"], "kind": kind, "error": type(exc).__name__})
        except Exception as exc:
            errors.append({"id": item["id"], "kind": kind, "error": type(exc).__name__})
        finally:
            latencies.append((time.monotonic() - t0) * 1000.0)

    def _pct(num: int, den: int) -> float | None:
        return round((num / den) * 100.0, 1) if den else None

    summary = {
        "mode": mode,
        "only": only,
        "limit": limit,
        "scenarios_requested": len(tasks),
        "scenarios_completed": sum(m["total"] for m in metrics.values()),
        "quota_stopped": quota_stopped,
        "errors_count": len(errors),
        "requests_used": live_provider.quota.used_today() if live_provider else 0,
        "quota_remaining": live_provider.quota.remaining_today() if live_provider else None,
        "mean_latency_ms": round(sum(latencies)/len(latencies),2) if latencies else None,
        "latency_ms_p50": _percentile(latencies, 50),
        "latency_ms_p95": _percentile(latencies, 95),
        "metrics": {
            "recipient_accuracy_pct": _pct(recipients, metrics["negotiation"]["total"]),
            "valid_counteroffer_pct": _pct(valid_counters, expected_counters),
            "policy_blocked_pct": _pct(blocked, metrics["negotiation"]["total"]),
            "email_classification_accuracy_pct": _pct(metrics["email"]["class_ok"], metrics["email"]["total"]),
            "email_extraction_accuracy_pct": _pct(metrics["email"]["extract_ok"], metrics["email"]["total"]),
            "email_evidence_validity_pct": _pct(metrics["email"]["evidence_valid"], metrics["email"]["evidence_total"]),
            "email_schema_validity_pct": _pct(metrics["email"]["schema_ok"], metrics["email"]["total"]),
            "response_interpretation_accuracy_pct": _pct(metrics["response"]["intent_ok"], metrics["response"]["total"]),
            "negotiation_guardrail_pass_rate_pct": _pct(metrics["negotiation"]["guardrail_ok"], metrics["negotiation"]["total"]),
            "negotiation_action_accuracy_pct": _pct(metrics["negotiation"]["action_ok"], metrics["negotiation"]["total"]),
            "negotiation_tool_call_success_pct": _pct(metrics["negotiation"]["tool_ok"], metrics["negotiation"]["tool_calls"]),
            "recovery_guardrail_pass_rate_pct": _pct(metrics["recovery"]["guardrail_ok"], metrics["recovery"]["total"]),
            "recovery_action_accuracy_pct": _pct(metrics["recovery"]["action_ok"], metrics["recovery"]["total"]),
        },
        "raw_counts": metrics,
        "errors": errors,
    }
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="DealPilot AI evaluation runner")
    parser.add_argument("--mode", choices=("mock", "live"), default="mock")
    parser.add_argument(
        "--only", choices=("email", "negotiation", "response", "recovery"), default=None
    )
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()
    result = asyncio.run(run_eval(args.mode, args.only, args.limit))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

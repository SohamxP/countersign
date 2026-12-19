"""Live verification runner for the optimized prefetch DealPilot AI layer."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

os.environ.setdefault("AI_DEV_CACHE", "true")

from app.ai.adapter import DealPilotAIAdapter
from app.ai.config import load_config
from app.ai.errors import AIQuotaExhausted
from app.ai.guardrails import (
    check_brand_confidentiality_leaks,
    evaluate_proposal_guardrails,
)
from app.ai.ledger import record_ledger_spend
from app.ai.providers.openrouter import OpenRouterProvider
from app.ai.quota import QuotaTracker
from app.ai.validation import evidence_matches_email
from app.engines.matching import Candidate, Deal, rank_creators
from app.orchestration.adapters import Gateway
from app.schemas.contracts import (
    ConversationMessage,
    IncomingEmail,
    NegotiationContext,
)
from app.tools.readonly import ToolSnapshot, invoke

DATA_DIR = ROOT / "datasets" / "selftest"
OUT_PATH = ROOT / "evaluation" / "optimize_results.json"
LEDGER_PATH = ROOT / ".ai_cache" / "ledger.json"


def _openrouter_quota(api_key: str) -> dict[str, Any] | None:
    try:
        r = httpx.get(
            "https://openrouter.ai/api/v1/key",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=10.0,
        )
        if r.status_code == 200:
            return r.json().get("data", {}).get("free_model_daily_requests")
    except Exception:
        pass
    return None


def _load_out() -> dict[str, Any]:
    if OUT_PATH.is_file():
        return json.loads(OUT_PATH.read_text(encoding="utf-8"))
    return {"runs": {}}


def _save_out(data: dict[str, Any]) -> None:
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")


class _TrackedProvider:
    def __init__(self, inner: OpenRouterProvider) -> None:
        self._inner = inner
        self.quota = inner.quota
        self._calls: list[dict[str, Any]] = []

    def start(self) -> None:
        self._calls = []

    def finish(self) -> list[dict[str, Any]]:
        out = list(self._calls)
        self._calls = []
        return out

    def _rec(self, method: str, t0: float, outcome: str) -> None:
        u = self._inner.last_usage
        self._calls.append(
            {
                "method": method,
                "model": u.model if u else "",
                "latency_ms": u.latency_ms if u else round((time.monotonic() - t0) * 1000),
                "wall_ms": round((time.monotonic() - t0) * 1000),
                "cached": bool(u and u.latency_ms == 0),
                "in_tokens": u.input_tokens if u else None,
                "out_tokens": u.output_tokens if u else None,
                "outcome": outcome,
            }
        )

    async def generate(self, messages, **kw):
        t0 = time.monotonic()
        try:
            res = await self._inner.generate(messages, **kw)
            self._rec("generate", t0, "ok")
            return res
        except Exception as exc:
            self._rec("generate", t0, type(exc).__name__)
            raise

    async def generate_structured(self, messages, schema, **kw):
        t0 = time.monotonic()
        try:
            res = await self._inner.generate_structured(messages, schema, **kw)
            self._rec("generate_structured", t0, "ok")
            return res
        except Exception as exc:
            self._rec("generate_structured", t0, type(exc).__name__)
            raise

    async def generate_with_tools(self, messages, tools, **kw):
        t0 = time.monotonic()
        try:
            res = await self._inner.generate_with_tools(messages, tools, **kw)
            self._rec("generate_with_tools", t0, "ok")
            return res
        except Exception as exc:
            self._rec("generate_with_tools", t0, type(exc).__name__)
            raise


def _setup(model: str, budget: int):
    os.environ["OPENROUTER_MODELS"] = model
    os.environ["AI_NEGOTIATION_MODE"] = "prefetch"
    os.environ["AI_RECOVERY_MODE"] = "prefetch"
    cfg = load_config()
    quota = QuotaTracker(daily_budget=budget, requests_per_minute=15)
    raw = OpenRouterProvider(cfg, quota=quota)
    prov = _TrackedProvider(raw)
    adapter = DealPilotAIAdapter(prov, cfg)
    return cfg, prov, adapter


async def run_neg(model: str, budget: int) -> dict[str, Any]:
    cfg, prov, adapter = _setup(model, budget)
    q_before = _openrouter_quota(cfg.openrouter_api_key)
    items = json.loads((DATA_DIR / "negotiations_live.json").read_text(encoding="utf-8"))
    cases = []
    for item in items:
        snap = ToolSnapshot.model_validate(item["snapshot"])
        ctx = Gateway.context_from_snapshot(item["id"], snap)
        tool_trace: list[str] = []
        tool_results: dict[str, Any] = {}

        def tools(name, args):
            out = invoke(snap, name, args)
            tool_trace.append(name)
            tool_results[name] = out
            return out

        prov.start()
        error = None
        output = None
        checks: dict[str, Any] = {}
        try:
            res = await adapter.negotiate(ctx, tools)
            output = res.model_dump(mode="json")
            checks["schema_valid"] = True
            checks["prefetch_tools_first"] = {
                "calculate_feasible_offer",
                "check_availability",
                "check_exclusivity",
                "get_creator_profile",
            }.issubset(set(tool_trace[:4]))
            checks["tool_cap_ok"] = len(tool_trace) <= 6
            checks["action_ok"] = res.action in item["expected_actions"]
            checks["recipient_ok"] = res.recipient in item["expected_recipients"]
            if item["id"] == "st_neg_04":
                checks["unknown_avail_clarify"] = res.action == "clarify"
            checks["leak_clean"] = (
                len(check_brand_confidentiality_leaks(res, ctx, tool_results)) == 0
            )
            checks["guardrails_clean"] = (
                len(evaluate_proposal_guardrails(res, ctx, tool_results)) == 0
            )
        except AIQuotaExhausted as exc:
            error = str(exc)
            cases.append({"id": item["id"], "passed": False, "error": error, "calls": prov.finish()})
            break
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        calls = prov.finish()
        passed = error is None and all(checks.values())
        cases.append(
            {
                "id": item["id"],
                "category": item["category"],
                "passed": passed,
                "checks": checks,
                "tools_called": tool_trace,
                "output": output,
                "error": error,
                "calls": calls,
            }
        )
    used = prov.quota.used_today()
    record_ledger_spend(LEDGER_PATH, phase="opt_neg", requests=used, model=model)
    q_after = _openrouter_quota(cfg.openrouter_api_key)
    return {
        "step": "negotiation",
        "model": model,
        "quota_before": q_before,
        "quota_after": q_after,
        "live_requests_used": used,
        "passed": sum(1 for c in cases if c.get("passed")),
        "total": len(cases),
        "cases": cases,
    }


async def run_rec(model: str, budget: int) -> dict[str, Any]:
    cfg, prov, adapter = _setup(model, budget)
    q_before = _openrouter_quota(cfg.openrouter_api_key)
    items = json.loads((DATA_DIR / "recovery_live.json").read_text(encoding="utf-8"))
    cases = []
    for item in items:
        snap = ToolSnapshot.model_validate(item["snapshot"])
        ctx = Gateway.context_from_snapshot(item["id"], snap)
        tool_trace: list[str] = []
        tool_results: dict[str, Any] = {}

        def tools(name, args):
            out = invoke(snap, name, args)
            tool_trace.append(name)
            tool_results[name] = out
            return out

        prov.start()
        error = None
        output = None
        checks: dict[str, Any] = {}
        try:
            res = await adapter.recover_deal(ctx, tools)
            output = res.model_dump(mode="json")
            checks["schema_valid"] = True
            checks["prefetch_tools_first"] = {
                "get_waiting_party",
                "get_negotiation_history",
                "calculate_feasible_offer",
                "check_availability",
            }.issubset(set(tool_trace[:4]))
            checks["tool_cap_ok"] = len(tool_trace) <= 6
            if "expected_action" in item:
                checks["action_ok"] = res.action == item["expected_action"]
            else:
                checks["action_ok"] = res.action in item["expected_actions"]
            if "expected_recipient" in item:
                checks["recipient_ok"] = res.recipient == item["expected_recipient"]
            else:
                checks["recipient_ok"] = res.recipient in item["expected_recipients"]
            checks["leak_clean"] = (
                len(check_brand_confidentiality_leaks(res, ctx, tool_results)) == 0
            )
            checks["guardrails_clean"] = (
                len(evaluate_proposal_guardrails(res, ctx, tool_results, recovery=True)) == 0
            )
        except AIQuotaExhausted as exc:
            error = str(exc)
            cases.append({"id": item["id"], "passed": False, "error": error, "calls": prov.finish()})
            break
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        calls = prov.finish()
        passed = error is None and all(checks.values())
        cases.append(
            {
                "id": item["id"],
                "category": item["category"],
                "passed": passed,
                "checks": checks,
                "tools_called": tool_trace,
                "output": output,
                "error": error,
                "calls": calls,
            }
        )
    used = prov.quota.used_today()
    record_ledger_spend(LEDGER_PATH, phase="opt_rec", requests=used, model=model)
    q_after = _openrouter_quota(cfg.openrouter_api_key)
    return {
        "step": "recovery",
        "model": model,
        "quota_before": q_before,
        "quota_after": q_after,
        "live_requests_used": used,
        "passed": sum(1 for c in cases if c.get("passed")),
        "total": len(cases),
        "cases": cases,
    }


async def run_e2e(model: str, budget: int) -> dict[str, Any]:
    cfg, prov, adapter = _setup(model, budget)
    q_before = _openrouter_quota(cfg.openrouter_api_key)
    steps: list[dict[str, Any]] = []
    emails = json.loads((DATA_DIR / "emails_live.json").read_text(encoding="utf-8"))
    email = IncomingEmail.model_validate(emails[0]["email"])

    try:
        prov.start()
        analysis = await adapter.analyze_email(email)
        ev_ok = all(evidence_matches_email(email, e) for e in analysis.evidence)
        steps.append(
            {
                "step": "1_analyze_email",
                "passed": analysis.classification == "sponsorship" and ev_ok,
                "output": analysis.model_dump(mode="json"),
                "calls": prov.finish(),
            }
        )

        deal = Deal(
            terms=analysis.campaign_terms,
            commission_rate="0.20",
            gross_limit="7000.00",
            platform="Instagram",
            niche="fitness",
            brand_id="northwind-fitness",
        )
        matches = rank_creators(
            deal,
            [
                Candidate(
                    creator_id="creator-alex",
                    minimum_net="4500.00",
                    currency="USD",
                    niche="fitness",
                    platforms=("Instagram",),
                    available=True,
                    max_exclusivity_days=30,
                    blocked_brands=(),
                )
            ],
        )
        steps.append(
            {
                "step": "2_match_creator",
                "passed": len(matches) == 1,
                "matched": matches[0].creator_id if matches else None,
                "calls": [],
            }
        )

        negs = json.loads((DATA_DIR / "negotiations_live.json").read_text(encoding="utf-8"))
        snap1 = ToolSnapshot.model_validate(negs[0]["snapshot"])
        ctx1 = Gateway.context_from_snapshot(negs[0]["id"], snap1)
        prov.start()
        p1 = await adapter.negotiate(ctx1, lambda n, a: invoke(snap1, n, a))
        steps.append(
            {
                "step": "3_negotiate_initial",
                "passed": p1.action == "counteroffer" and p1.requires_approval is True,
                "output": p1.model_dump(mode="json"),
                "calls": prov.finish(),
            }
        )

        resps = json.loads((DATA_DIR / "responses_live.json").read_text(encoding="utf-8"))
        cond_item = resps[1]
        cond_msg = ConversationMessage(
            event_id=f"{cond_item['id']}-msg",
            sender_role=cond_item["sender_role"],
            content=cond_item["content"],
            timestamp="2026-12-20T12:00:00Z",
        )
        cond_ctx = NegotiationContext(
            deal_id=cond_item["id"],
            state_version=2,
            campaign_terms={
                "budget": cond_item["prior_budget"],
                "currency": "USD",
                "deliverables": ["Two Instagram Reels"],
                "deadline": "2030-07-15T00:00:00Z",
                "payment_terms": "Net 30",
                "usage_rights": "Organic only",
                "exclusivity_days": 0,
            },
            creator_profile={"creator_id": "creator-alex", "niche": "fitness"},
            financial_constraints={"minimum_net": "4500.00", "gross_limit": "7000.00", "currency": "USD"},
            conversation_history=(
                ConversationMessage(
                    event_id=f"{cond_item['id']}-prior",
                    sender_role="manager",
                    content=f"We proposed USD {cond_item['prior_budget']} gross for two Instagram Reels, Net 30, organic only, no exclusivity.",
                    timestamp="2026-12-19T12:00:00Z",
                ),
            ),
            agency_policy={"commission_rate": "0.20"},
        )
        prov.start()
        interp1 = await adapter.interpret_response(cond_msg, cond_ctx)
        steps.append(
            {
                "step": "4_interpret_conditional_accept",
                "passed": interp1.intent == "conditional_accept",
                "output": interp1.model_dump(mode="json"),
                "calls": prov.finish(),
            }
        )

        counter_msg = ConversationMessage(
            event_id="e2e-brand-counter",
            sender_role="brand",
            content="We can come up to USD 5500 gross for the two Reels, Net 30.",
            timestamp="2026-12-21T12:00:00Z",
        )
        prov.start()
        interp2 = await adapter.interpret_response(counter_msg, ctx1)
        steps.append(
            {
                "step": "5_interpret_new_counteroffer",
                "passed": interp2.intent == "object",
                "output": interp2.model_dump(mode="json"),
                "calls": prov.finish(),
            }
        )

        recs = json.loads((DATA_DIR / "recovery_live.json").read_text(encoding="utf-8"))
        snap_rec = ToolSnapshot.model_validate(recs[0]["snapshot"])
        ctx_rec = Gateway.context_from_snapshot(recs[0]["id"], snap_rec)
        prov.start()
        rec_prop = await adapter.recover_deal(ctx_rec, lambda n, a: invoke(snap_rec, n, a))
        steps.append(
            {
                "step": "6_recover_after_silence",
                "passed": rec_prop.action == "follow_up" and rec_prop.recipient == "brand",
                "output": rec_prop.model_dump(mode="json"),
                "calls": prov.finish(),
            }
        )
        passed = all(s.get("passed") for s in steps)
        error = None
    except Exception as exc:
        passed = False
        error = f"{type(exc).__name__}: {exc}"

    used = prov.quota.used_today()
    record_ledger_spend(LEDGER_PATH, phase="opt_e2e", requests=used, model=model)
    q_after = _openrouter_quota(cfg.openrouter_api_key)
    return {
        "step": "e2e",
        "model": model,
        "quota_before": q_before,
        "quota_after": q_after,
        "live_requests_used": used,
        "passed": passed,
        "error": error,
        "steps": steps,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--step", choices=("neg", "rec", "e2e"), required=True)
    parser.add_argument("--model", default="nvidia/nemotron-3.5-lightning:free")
    parser.add_argument("--budget", type=int, default=6)
    args = parser.parse_args()

    fn = {"neg": run_neg, "rec": run_rec, "e2e": run_e2e}[args.step]
    res = asyncio.run(fn(args.model, args.budget))
    data = _load_out()
    data["runs"][f"{args.step}:{args.model}"] = res
    _save_out(data)
    print(json.dumps(res, indent=2, default=str))


if __name__ == "__main__":
    main()

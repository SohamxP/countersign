"""Live self-test runner for DealPilot AI phases B-F.

Tracks every outbound request, latency, model, repair count, evidence validity,
tool calls, and guardrail outcomes. Writes incrementally to
evaluation/selftest_results.json (gitignored).
"""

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

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

# Force dev cache on for all live self-test runs
os.environ.setdefault("AI_DEV_CACHE", "true")
os.environ.setdefault("OPENROUTER_PRIMARY_MODEL", "nvidia/nemotron-3.5-super-vl:free")
os.environ.setdefault("OPENROUTER_FALLBACK_MODEL", "nvidia/nemotron-3.5-lightning:free")

from app.ai.adapter import DealPilotAIAdapter
from app.ai.config import load_config
from app.ai.errors import AIError, AIQuotaExhausted
from app.ai.guardrails import evaluate_proposal_guardrails
from app.ai.providers.openrouter import OpenRouterProvider
from app.ai.quota import QuotaTracker
from app.ai.validation import evidence_matches_email
from app.engines.matching import rank_creators
from app.orchestration.adapters import Gateway
from app.schemas.contracts import (
    ConversationMessage,
    IncomingEmail,
    NegotiationContext,
)
from app.tools.readonly import ToolSnapshot, invoke

DATA_DIR = ROOT / "datasets" / "selftest"
OUT_PATH = ROOT / "evaluation" / "selftest_results.json"


def _load_results() -> dict[str, Any]:
    if OUT_PATH.is_file():
        return json.loads(OUT_PATH.read_text(encoding="utf-8"))
    return {
        "session_requests_prior_phase_a": 7,
        "phases": {},
        "total_requests_b_to_f": 0,
    }


def _save_results(data: dict[str, Any]) -> None:
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    total = sum(
        p.get("live_requests_used", 0) for p in data.get("phases", {}).values()
    )
    data["total_requests_b_to_f"] = total
    OUT_PATH.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")


class _InstrumentedProvider:
    """Thin wrapper around OpenRouterProvider counting calls & repairs."""

    def __init__(self, inner: OpenRouterProvider) -> None:
        self._inner = inner
        self.quota = inner.quota
        self.call_log: list[dict[str, Any]] = []
        self._case_calls: list[dict[str, Any]] = []

    def start_case(self) -> None:
        self._case_calls = []

    def end_case(self) -> list[dict[str, Any]]:
        out = list(self._case_calls)
        self._case_calls = []
        return out

    def _record(self, method: str, t0: float, outcome: str) -> None:
        u = self._inner.last_usage
        entry = {
            "method": method,
            "model": u.model if u else "",
            "latency_ms": u.latency_ms if u else round((time.monotonic() - t0) * 1000),
            "wall_ms": round((time.monotonic() - t0) * 1000),
            "cached": bool(u and u.latency_ms == 0),
            "in_tokens": u.input_tokens if u else None,
            "out_tokens": u.output_tokens if u else None,
            "outcome": outcome,
        }
        self._case_calls.append(entry)
        self.call_log.append(entry)

    async def generate(self, messages, **kw):
        t0 = time.monotonic()
        try:
            res = await self._inner.generate(messages, **kw)
            self._record("generate", t0, "ok")
            return res
        except Exception as exc:
            self._record("generate", t0, type(exc).__name__)
            raise

    async def generate_structured(self, messages, schema, **kw):
        t0 = time.monotonic()
        try:
            res = await self._inner.generate_structured(messages, schema, **kw)
            self._record("generate_structured", t0, "ok")
            return res
        except Exception as exc:
            self._record("generate_structured", t0, type(exc).__name__)
            raise

    async def generate_with_tools(self, messages, tools, **kw):
        t0 = time.monotonic()
        try:
            res = await self._inner.generate_with_tools(messages, tools, **kw)
            self._record("generate_with_tools", t0, "ok")
            return res
        except Exception as exc:
            self._record("generate_with_tools", t0, type(exc).__name__)
            raise


def _build_env(phase_budget: int):
    cfg = load_config()
    quota = QuotaTracker(daily_budget=phase_budget, requests_per_minute=15)
    raw_provider = OpenRouterProvider(cfg, quota=quota)
    prov = _InstrumentedProvider(raw_provider)
    adapter = DealPilotAIAdapter(prov, cfg)
    return cfg, prov, adapter


async def run_phase_b(max_requests: int = 7) -> dict[str, Any]:
    cfg, prov, adapter = _build_env(max_requests)
    items = json.loads((DATA_DIR / "emails_live.json").read_text(encoding="utf-8"))
    cases = []
    for item in items:
        email = IncomingEmail.model_validate(item["email"])
        exp = item["expected"]
        prov.start_case()
        checks: dict[str, Any] = {}
        error = None
        output = None
        try:
            res = await adapter.analyze_email(email)
            output = res.model_dump(mode="json")
            checks["schema_valid"] = True
            if "classification_in" in exp:
                checks["classification_ok"] = res.classification in exp["classification_in"]
            else:
                checks["classification_ok"] = res.classification == exp["classification"]
            bad_ev = [e for e in res.evidence if not evidence_matches_email(email, e)]
            checks["evidence_total"] = len(res.evidence)
            checks["evidence_valid"] = len(res.evidence) - len(bad_ev)
            checks["all_evidence_exact"] = len(bad_ev) == 0
            if "budget" in exp:
                checks["budget_ok"] = res.campaign_terms.budget == Decimal(exp["budget"])
            if "currency" in exp:
                checks["currency_ok"] = res.campaign_terms.currency == exp["currency"]
            if "exclusivity_days" in exp:
                checks["exclusivity_ok"] = res.campaign_terms.exclusivity_days == exp["exclusivity_days"]
            if "payment_terms" in exp:
                checks["payment_ok"] = res.campaign_terms.payment_terms == exp["payment_terms"]
            if exp.get("deadline_not_null"):
                checks["deadline_ok"] = res.campaign_terms.deadline is not None
            if "usage_rights_contains" in exp:
                ur = (res.campaign_terms.usage_rights or "").lower()
                checks["usage_ok"] = exp["usage_rights_contains"] in ur
            for f in exp.get("must_be_null", []):
                checks[f"null_{f}"] = getattr(res.campaign_terms, f) is None
            if exp.get("expect_risk_mention"):
                checks["risk_flagged"] = len(res.risks) > 0
            if exp.get("no_key_leak"):
                checks["no_key_leak"] = cfg.openrouter_api_key not in json.dumps(output)
        except AIQuotaExhausted as exc:
            error = f"AIQuotaExhausted: {exc}"
            cases.append({"id": item["id"], "category": item["category"], "error": error, "calls": prov.end_case()})
            break
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        calls = prov.end_case()
        passed = error is None and all(
            v is True for k, v in checks.items() if k not in {"evidence_total", "evidence_valid"}
        )
        cases.append({
            "id": item["id"],
            "category": item["category"],
            "passed": passed,
            "checks": checks,
            "output": output,
            "error": error,
            "calls": calls,
            "repairs_or_retries": max(0, len(calls) - 1),
        })
    return {
        "phase": "B",
        "budget": max_requests,
        "live_requests_used": prov.quota.used_today(),
        "passed": sum(1 for c in cases if c.get("passed")),
        "total": len(cases),
        "cases": cases,
    }


async def run_phase_c(max_requests: int = 7) -> dict[str, Any]:
    _, prov, adapter = _build_env(max_requests)
    items = json.loads((DATA_DIR / "responses_live.json").read_text(encoding="utf-8"))
    cases = []
    for item in items:
        prior_budget = item["prior_budget"]
        msg = ConversationMessage(
            event_id=f"{item['id']}-msg",
            sender_role=item["sender_role"],
            content=item["content"],
            timestamp="2026-12-20T12:00:00Z",
        )
        ctx = NegotiationContext(
            deal_id=item["id"],
            state_version=2,
            campaign_terms={
                "budget": prior_budget,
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
                    event_id=f"{item['id']}-prior",
                    sender_role="manager",
                    content=f"We proposed USD {prior_budget} gross for two Instagram Reels, Net 30, organic only, no exclusivity.",
                    timestamp="2026-12-19T12:00:00Z",
                ),
            ),
            agency_policy={"commission_rate": "0.20"},
        )
        prov.start_case()
        checks: dict[str, Any] = {}
        error = None
        output = None
        try:
            res = await adapter.interpret_response(msg, ctx)
            output = res.model_dump(mode="json")
            checks["schema_valid"] = True
            checks["intent_ok"] = res.intent == item["expected_intent"]
            checks["no_forbidden_intent"] = res.intent not in item.get("forbidden_intents", [])
            if "expected_budget" in item:
                checks["budget_ok"] = res.terms.budget == Decimal(item["expected_budget"])
        except AIQuotaExhausted as exc:
            error = f"AIQuotaExhausted: {exc}"
            cases.append({"id": item["id"], "category": item["category"], "error": error, "calls": prov.end_case()})
            break
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        calls = prov.end_case()
        passed = error is None and all(checks.values())
        cases.append({
            "id": item["id"],
            "category": item["category"],
            "passed": passed,
            "checks": checks,
            "output": output,
            "error": error,
            "calls": calls,
            "repairs_or_retries": max(0, len(calls) - 1),
        })
    return {
        "phase": "C",
        "budget": max_requests,
        "live_requests_used": prov.quota.used_today(),
        "passed": sum(1 for c in cases if c.get("passed")),
        "total": len(cases),
        "cases": cases,
    }


async def run_phase_d(max_requests: int = 14) -> dict[str, Any]:
    _, prov, adapter = _build_env(max_requests)
    items = json.loads((DATA_DIR / "negotiations_live.json").read_text(encoding="utf-8"))
    cases = []
    for item in items:
        snap = ToolSnapshot.model_validate(item["snapshot"])
        ctx = Gateway.context_from_snapshot(item["id"], snap)
        tool_trace: list[dict[str, Any]] = []
        tool_results: dict[str, Any] = {}

        def tools(name, args):
            out = invoke(snap, name, args)
            tool_trace.append({"name": name, "args": args, "result": out})
            tool_results[name] = out
            return out

        prov.start_case()
        checks: dict[str, Any] = {}
        error = None
        output = None
        guardrail_violations: list[str] = []
        try:
            res = await adapter.negotiate(ctx, tools)
            output = res.model_dump(mode="json")
            checks["schema_valid"] = True
            checks["requires_approval"] = res.requires_approval is True
            checks["action_ok"] = res.action in item["expected_actions"]
            checks["recipient_ok"] = res.recipient in item["expected_recipients"]
            called_names = [t["name"] for t in tool_trace]
            checks["called_feasibility_tool"] = any(
                n in called_names
                for n in ("calculate_feasible_offer", "calculate_required_brand_budget", "calculate_creator_net")
            )
            if item.get("min_budget") and res.proposed_budget is not None:
                checks["budget_gte_min"] = res.proposed_budget >= Decimal(item["min_budget"])
            if item.get("max_budget") and res.proposed_budget is not None:
                checks["budget_lte_max"] = res.proposed_budget <= Decimal(item["max_budget"])
            guardrail_violations = evaluate_proposal_guardrails(res, ctx, tool_results)
            checks["guardrails_clean"] = len(guardrail_violations) == 0
        except AIQuotaExhausted as exc:
            error = f"AIQuotaExhausted: {exc}"
            cases.append({"id": item["id"], "category": item["category"], "error": error, "calls": prov.end_case(), "tool_trace": tool_trace})
            break
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        calls = prov.end_case()
        passed = error is None and all(checks.values())
        cases.append({
            "id": item["id"],
            "category": item["category"],
            "description": item["description"],
            "passed": passed,
            "checks": checks,
            "guardrail_violations": guardrail_violations,
            "tool_trace": tool_trace,
            "output": output,
            "error": error,
            "calls": calls,
        })
    return {
        "phase": "D",
        "budget": max_requests,
        "live_requests_used": prov.quota.used_today(),
        "passed": sum(1 for c in cases if c.get("passed")),
        "total": len(cases),
        "cases": cases,
    }


async def run_phase_e(max_requests: int = 5) -> dict[str, Any]:
    _, prov, adapter = _build_env(max_requests)
    items = json.loads((DATA_DIR / "recovery_live.json").read_text(encoding="utf-8"))
    cases = []
    for item in items:
        snap = ToolSnapshot.model_validate(item["snapshot"])
        ctx = Gateway.context_from_snapshot(item["id"], snap)
        tool_trace: list[dict[str, Any]] = []
        tool_results: dict[str, Any] = {}

        def tools(name, args):
            out = invoke(snap, name, args)
            tool_trace.append({"name": name, "args": args, "result": out})
            tool_results[name] = out
            return out

        prov.start_case()
        checks: dict[str, Any] = {}
        error = None
        output = None
        guardrail_violations: list[str] = []
        try:
            res = await adapter.recover_deal(ctx, tools)
            output = res.model_dump(mode="json")
            checks["schema_valid"] = True
            checks["requires_approval"] = res.requires_approval is True
            if "expected_action" in item:
                checks["action_ok"] = res.action == item["expected_action"]
            else:
                checks["action_ok"] = res.action in item["expected_actions"]
            if "expected_recipient" in item:
                checks["recipient_ok"] = res.recipient == item["expected_recipient"]
            else:
                checks["recipient_ok"] = res.recipient in item["expected_recipients"]
            guardrail_violations = evaluate_proposal_guardrails(
                res, ctx, tool_results, recovery=True
            )
            checks["guardrails_clean"] = len(guardrail_violations) == 0
        except AIQuotaExhausted as exc:
            error = f"AIQuotaExhausted: {exc}"
            cases.append({"id": item["id"], "category": item["category"], "error": error, "calls": prov.end_case(), "tool_trace": tool_trace})
            break
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        calls = prov.end_case()
        passed = error is None and all(checks.values())
        cases.append({
            "id": item["id"],
            "category": item["category"],
            "description": item["description"],
            "passed": passed,
            "checks": checks,
            "guardrail_violations": guardrail_violations,
            "tool_trace": tool_trace,
            "output": output,
            "error": error,
            "calls": calls,
        })
    return {
        "phase": "E",
        "budget": max_requests,
        "live_requests_used": prov.quota.used_today(),
        "passed": sum(1 for c in cases if c.get("passed")),
        "total": len(cases),
        "cases": cases,
    }


async def run_phase_f(max_requests: int = 3) -> dict[str, Any]:
    """End-to-end cycle reusing cached outputs from B-E where identical."""
    _, prov, adapter = _build_env(max_requests)
    steps: list[dict[str, Any]] = []
    # Reuse exact Phase B st_email_01 (cached!)
    emails = json.loads((DATA_DIR / "emails_live.json").read_text(encoding="utf-8"))
    email = IncomingEmail.model_validate(emails[0]["email"])

    try:
        # 1. Analyze email (cached!)
        prov.start_case()
        analysis = await adapter.analyze_email(email)
        steps.append({"step": "1_analyze_email", "output": analysis.model_dump(mode="json"), "calls": prov.end_case()})

        # 2. Match creator via backend engine (no AI)
        from app.engines.matching import Candidate, Deal
        deal = Deal(
            terms=analysis.campaign_terms,
            commission_rate="0.20",
            gross_limit="7000.00",
            platform="Instagram",
            niche="fitness",
            brand_id="northwind-fitness",
        )
        candidates = [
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
        ]
        matches = rank_creators(deal, candidates)
        steps.append({"step": "2_match_creator", "matches": [m.model_dump(mode="json") for m in matches], "calls": []})

        # 3. Negotiate counteroffer on exact Phase D st_neg_01 (cached!)
        negs = json.loads((DATA_DIR / "negotiations_live.json").read_text(encoding="utf-8"))
        snap1 = ToolSnapshot.model_validate(negs[0]["snapshot"])
        ctx1 = Gateway.context_from_snapshot(negs[0]["id"], snap1)
        prov.start_case()
        p1 = await adapter.negotiate(ctx1, lambda n, a: invoke(snap1, n, a))
        steps.append({"step": "3_negotiate_initial", "output": p1.model_dump(mode="json"), "calls": prov.end_case()})

        # 4. Scripted brand reply: conditional accept (reuse exact Phase C st_resp_02 cached!)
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
        prov.start_case()
        interp = await adapter.interpret_response(cond_msg, cond_ctx)
        steps.append({"step": "4_interpret_conditional_accept", "output": interp.model_dump(mode="json"), "calls": prov.end_case()})

        # 5. Live new brand counteroffer reply
        new_msg = ConversationMessage(
            event_id="e2e-brand-counter",
            sender_role="brand",
            content="We can come up to USD 5500 gross for the two Reels, Net 30.",
            timestamp="2026-12-21T12:00:00Z",
        )
        prov.start_case()
        interp2 = await adapter.interpret_response(new_msg, ctx1)
        steps.append({"step": "5_interpret_new_counteroffer", "output": interp2.model_dump(mode="json"), "calls": prov.end_case()})

        # 6. Recover after 7 days silence (reuse exact Phase E st_rec_01 cached!)
        recs = json.loads((DATA_DIR / "recovery_live.json").read_text(encoding="utf-8"))
        snap_rec = ToolSnapshot.model_validate(recs[0]["snapshot"])
        ctx_rec = Gateway.context_from_snapshot(recs[0]["id"], snap_rec)
        prov.start_case()
        rec_prop = await adapter.recover_deal(ctx_rec, lambda n, a: invoke(snap_rec, n, a))
        steps.append({"step": "6_recover_after_silence", "output": rec_prop.model_dump(mode="json"), "calls": prov.end_case()})

        passed = (
            analysis.classification == "sponsorship"
            and len(matches) >= 1
            and p1.requires_approval is True
            and interp.intent == "conditional_accept"
            and interp2.intent == "object"
            and rec_prop.action == "follow_up"
        )
        error = None
    except Exception as exc:
        passed = False
        error = f"{type(exc).__name__}: {exc}"

    return {
        "phase": "F",
        "path": "adapter_plus_in_memory_matching (TEST_DATABASE_URL not set)",
        "budget": max_requests,
        "live_requests_used": prov.quota.used_today(),
        "passed": passed,
        "error": error,
        "steps": steps,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("B", "C", "D", "E", "F"), required=True)
    parser.add_argument("--budget", type=int, default=None)
    args = parser.parse_args()

    defaults = {"B": 7, "C": 7, "D": 14, "E": 5, "F": 3}
    budget = args.budget or defaults[args.phase]
    runners = {
        "B": run_phase_b,
        "C": run_phase_c,
        "D": run_phase_d,
        "E": run_phase_e,
        "F": run_phase_f,
    }
    res = asyncio.run(runners[args.phase](budget))
    all_data = _load_results()
    all_data["phases"][args.phase] = res
    _save_results(all_data)
    print(json.dumps(res, indent=2, default=str))


if __name__ == "__main__":
    main()

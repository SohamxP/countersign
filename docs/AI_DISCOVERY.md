# DealPilot AI Layer — Discovery Report (Step 0)

> Baseline commit: `7cd85f2` (`feature/backend` and `feature/agent` both point to this commit).

## 1. Adapter Boundary & Four Async Method Signatures

Source of truth: [`backend/app/orchestration/adapters.py`](../backend/app/orchestration/adapters.py) and [`backend/app/orchestration/startup.py`](../backend/app/orchestration/startup.py).

`startup.load_live_adapter(settings)` dynamically imports `AI_ADAPTER_FACTORY` (must match `app.<module>:<factory>`), verifies the factory is **synchronous**, takes **no arguments**, makes **no network calls**, and returns an object where all four methods are coroutine functions (`inspect.iscoroutinefunction`):

| Method | Signature | Pydantic Return Model |
|---|---|---|
| `analyze_email` | `async def analyze_email(self, email: IncomingEmail) -> EmailAnalysis` | `EmailAnalysis` |
| `interpret_response` | `async def interpret_response(self, message: ConversationMessage, context: NegotiationContext) -> Interpretation` | `Interpretation` |
| `negotiate` | `async def negotiate(self, context: NegotiationContext, tools: ToolCall) -> Proposal` | `Proposal` |
| `recover_deal` | `async def recover_deal(self, context: NegotiationContext, tools: ToolCall) -> Proposal` | `Proposal` |

Where `ToolCall = Callable[[str, dict], dict]` (a **synchronous** callable provided by `Gateway.propose`).

All contract models inherit from `Contract(BaseModel)` with `ConfigDict(extra="forbid", frozen=True)`.
- `Money = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2), BeforeValidator(reject_float)]` — **Python floats are rejected**; pass decimal strings (e.g. `"6000.00"`) or integers.
- `Currency`: `^[A-Z]{3}$`.
- `AwareDatetime`: timezone-aware ISO-8601 timestamps required.
- `Text`: stripped non-empty string (`min_length=1`).

### Exact Enum Values (Contracts Win Over Prompt Prose)

- `EmailAnalysis.classification`: `Literal["sponsorship", "spam", "suspicious", "other"]`
  - Prompt prose mentions 7 labels (sponsorship inquiry, existing negotiation, acceptance, rejection, counteroffer, general inquiry, spam/irrelevant) — these must map into the 4 contract values.
- `Interpretation.intent`: `Literal["accept", "conditional_accept", "object", "clarify", "decline", "unknown"]`
  - Prompt prose says "counteroffer / rejection / clarification request / unclear" — mapped to `"object"`, `"decline"`, `"clarify"`, `"unknown"`.
- `Proposal.action`: `Literal["pitch", "counteroffer", "clarify", "decline", "rematch", "escalate", "follow_up"]`
  - `Proposal.recipient`: `Literal["brand", "creator", "manager"]`
  - `Proposal.requires_approval`: `Literal[True]` (validated `mode="before"`, must be literal boolean `True`).
  - If `proposed_budget is not None`, `currency` is **required**.
  - **Policy constraint**: `validate_proposed_action` in `backend/app/engines/policy.py` rejects `proposed_budget`, `currency`, or `max_exclusivity_days` on any action other than `"pitch"` and `"counteroffer"` (`unexpected_offer_terms`).
  - **Policy constraint**: `RECIPIENTS` map strictly limits valid recipients per action:
    - `pitch`: `{"creator"}`
    - `counteroffer`, `clarify`, `decline`, `follow_up`: `{"brand", "creator"}`
    - `escalate`, `rematch`: `{"manager"}`
  - **No `confirm` action** can ever be returned by the AI adapter (`Confirmation` is internal-only in `workflow.py`).

### `live.py` Integration Constraints

In [`backend/app/orchestration/live.py`](../backend/app/orchestration/live.py):
- `grounded_terms(analysis)` strips any `CampaignTerms` field not cited in `analysis.evidence` (normalizing `field.removeprefix("campaign_terms.")`).
- `supported_proposal(proposal, terms, initial=...)`:
  - Rejects proposals where `max_exclusivity_days is not None` and `max_exclusivity_days != terms.exclusivity_days`.
  - When `initial=True` (after `analyze_email`), only `("pitch", "creator")` or `("clarify", "brand")` is accepted.
  - Otherwise (after `interpret_response`), only `"counteroffer"` or `"clarify"` is accepted.
  - If `interpretation.intent in {"unknown", "clarify"}`, only `"clarify"` is accepted.
  - If `interpretation.intent in {"accept", "decline"}`, `live.prepare` does not call `negotiate` at all.
- `dispatch.py` (for manual `recover` / `negotiate` jobs):
  - For `recovery=True`, asserts `proposal.action == "follow_up"` and `proposal.recipient == state.removeprefix("AWAITING_").lower()`.
  - For `recovery=False`, asserts `proposal.action == "clarify"` and `proposal.recipient == history[-1].sender_role`.

## 2. Email Evidence Fields & Exact-Excerpt Requirement

Model `Evidence`:
```python
class Evidence(Contract):
    field: Text            # e.g. "budget", "currency", "deliverables", "deadline",
                           # "payment_terms", "usage_rights", "exclusivity_days"
    source_event_id: Text  # MUST equal email.event_id
    excerpt: Text          # MUST be exact substring of email.body, email.subject, or email.sender
```

`Gateway.analyze_email` enforces:
```python
item.source_event_id == email.event_id
and any(item.excerpt in value for value in (email.body, email.subject, email.sender))
```
Otherwise it raises `ValueError("Evidence must quote the source email")`.

Our AI layer will verify every evidence excerpt against `(email.body, email.subject, email.sender)` with exact case-sensitive substring matching and `source_event_id == email.event_id`. Unverified excerpts trigger at most one corrective retry; if still unverified, the unverified evidence entry and corresponding `campaign_terms` field are dropped (`None`) and listed in `missing_fields` (or flagged in `risks`).

## 3. Available Read-Only Tools

Source of truth: [`backend/app/tools/readonly.py`](../backend/app/tools/readonly.py).

`tools(name: str, arguments: dict) -> dict` is synchronous. **Hard cap in `Gateway.propose`: 6 tool calls per proposal** (`attempts > 6` raises `ValueError("Tool call limit reached")`). Argument objects must NOT include `"name"`.

| Tool Name | Arguments Schema | Return Shape (JSON dict) |
|---|---|---|
| `get_deal_terms` | `{}` | `CampaignTerms` dict |
| `get_waiting_party` | `{}` | `{"recipient": "brand" \| "creator" \| null}` |
| `get_creator_profile` | `{}` | `Candidate` dict excluding `blocked_brands` (or `{"status": "missing_creator"}`) |
| `get_negotiation_history` | `{}` | `{"messages": [ConversationMessage dict, ...]}` |
| `check_availability` | `{}` | `{"status": "pass" \| "conflict" \| "unknown" \| "missing_creator"}` |
| `check_exclusivity` | `{}` | `{"status": "pass" \| "conflict" \| "unknown" \| "missing_creator"}` |
| `calculate_feasible_offer` | `{}` | `Feasibility` dict (`status`, `currency`, `creator_net`, `required_gross`, `gross_shortfall`, `missing`) or `{"status": "missing_creator"}` |
| `calculate_required_brand_budget` | `{}` | `{"required_gross": "5625.00", "currency": "USD"}` or `{"status": "unknown" \| "missing_creator"}` |
| `find_alternative_creators` | `{}` | `{"matches": [Match dict, ...]}` or `{"status": "missing_creator"}` |
| `calculate_creator_net` | `{"gross": Money}` (decimal string or int, no float) | `{"creator_net": "4000.00", "currency": "USD"}` or `{"status": "unknown"}` |
| `validate_counteroffer` | `{"proposal": Proposal}` | `{"blockers": [...], "ready_for_review": bool}` |

**Important**: Because `Gateway.propose` caps total tool invocations at **6**, our negotiation and recovery loops must budget tool calls strictly within `min(AI_MAX_TOOL_ITERATIONS, ...)` and avoid exceeding 6 total calls per proposal.

## 4. Failure Expectations

- At startup (`startup.load_live_adapter`): any exception raised during import or `create_adapter()` is caught and replaced with a sanitized `RuntimeError("Live AI adapter initialization failed")` with `__suppress_context__`. Config validation should still raise `ValueError` / `AIConfigError` clearly without leaking secrets.
- At runtime (`Gateway._call`):
  - Enforces `asyncio.timeout(15)` by default (NOTE: see contradiction #2 below).
  - Validates the returned object against the Pydantic contract (`EmailAnalysis`, `Interpretation`, or `Proposal`); `ValidationError` fails the call.
  - Enforces `evidence` check in `analyze_email`; mismatch raises `ValueError`.
- In `workers/queue.py`:
  - `finish()` catches `Exception` around `dispatch` and `live.prepare`, logs only `type(exc).__name__`, leaves `proposal`/`prepared` as `None`, then rolls back and schedules up to `MAX_ATTEMPTS = 3` retries (or marks the job `"failed"` with `error_code="processing_error"`).
  - `live.prepare` is wrapped in `async with asyncio.timeout(25):` to stay inside the 30-second job lease.

## 5. Repo Conventions (Dependencies, Tests, Run Commands)

- **Python**: `Dockerfile` uses `python:3.12-slim`; local machine currently has Python 3.15 in `venv/`.
- **Dependencies**:
  - `backend/runtime.txt`: production pins (`alembic`, `fastapi`, `psycopg[binary]`, `pydantic`, `pydantic-settings`, `SQLAlchemy[asyncio]`, `uvicorn`).
  - `backend/requirements.txt`: `-r runtime.txt`, `httpx2==2.18.1`, `pytest==9.2.0`.
  - Will add only missing runtime/dev dependencies (`openai>=1.40`, `python-dotenv>=1.0`, `httpx>=0.27`, `pytest-asyncio>=0.23`) without altering existing pins.
- **Tests**: `pytest.ini` sets `pythonpath = backend` and `testpaths = backend/tests`. Run from repo root with `python -m pytest -q` (or from `backend/` with `pytest -q`). PostgreSQL integration tests skip automatically when `TEST_DATABASE_URL` is unset.
- **Env file**: Root `.env.example` exists (with legacy keys `GROQ_API_KEY`, `ADAPTION_API_KEY`, `FAST_MODEL`, etc. — we will add the OpenRouter AI variables to `backend/.env.example` as well).
- **Start command**: `python -m uvicorn app.main:app --app-dir backend --reload` (with `AI_MODE=live`, `AI_ADAPTER_FACTORY=app.ai.adapter:create_adapter`, `OPENROUTER_API_KEY=...`, `ZERO_COST_MODE=true`).

## 6. Contradictions / Notes vs. Master Prompt

1. **Contract Enums vs. Prompt Enums**:
   - `EmailAnalysis.classification`: 4 values (`sponsorship`, `spam`, `suspicious`, `other`), not 7.
   - `Interpretation.intent`: 6 values (`accept`, `conditional_accept`, `object`, `clarify`, `decline`, `unknown`).
   - `Proposal` has **no** separate `stall_reason`, `evidence`, `next_action`, or `requires_human_intervention` fields; `recover_deal` returns a standard `Proposal` (typically `action="follow_up"` or `"escalate"` to `"manager"`, with `reason`, `draft_message`, and `requires_approval=True`). Diagnosis details go into `reason` (concise, grounded in history).
   - `EmailAnalysis` has no per-field confidence score or ambiguity flag; contradictory/ambiguous terms are surfaced in `risks` and `missing_fields` (with the field left `None` if ambiguous).
2. **Gateway Timeout (15s) vs. Prompt `AI_TIMEOUT=60`**:
   - `Gateway.__init__` defaults to `timeout: float = 15`, and `workers/queue.py` wraps `live.prepare` in `asyncio.timeout(25)`. Free-tier OpenRouter models may exceed 15s on multi-turn tool calls. **Requested change for backend owner**: expose `AI_GATEWAY_TIMEOUT` or increase `Gateway` default timeout and worker lease when `AI_MODE=live`. Meanwhile, our adapter keeps prompts concise, limits tool iterations, and minimizes calls.
3. **Tool Call Budget (6 in `Gateway`)**:
   - `Gateway.propose` hard-limits total tool calls to **6** per proposal (not per iteration). Our negotiation/recovery loops enforce a hard cap of `min(6, cfg.max_tool_calls)` across the entire run.
4. **`live.py` & `dispatch.py` Stricter Action Checks**:
   - `dispatch.py` requires `recovery` to return `action="follow_up"` and `recipient == waiting_party`, and manual `negotiate` to return `action="clarify"` and `recipient == last_sender`.
   - `live.py` rejects `max_exclusivity_days != terms.exclusivity_days` on `Proposal`.
   - We follow the contracts for general `DealPilotAIAdapter` calls while ensuring prompts respect `policy.py` rules (e.g., never putting `proposed_budget` on `clarify`/`follow_up`/`escalate`/`decline`).
5. **`Proposal.requires_approval`**:
   - Must always be `True` (enforced by contract validator).
6. **Branch Name**:
   - Repo currently had `feature/agent` and `feature/backend` at the same commit (`7cd85f2`). Working on a new `feature/ai` branch branched from `feature/backend`.
7. **Legacy `.env.example` keys**:
   - Root `.env.example` lists `EMERGENCY_MODEL=openrouter/free` and non-`:free` model IDs from earlier experimentation. Our AI layer strictly enforces the `:free` allowlist and never uses `openrouter/free`.
8. **Baseline `Money` float rejection**:
   - JSON parsed by `json.loads` turns `5625.0` into Python `float`, which `contracts.Money` rejects. Our `validation.py` / `providers` layer converts numeric JSON values for money fields to decimal strings safely without changing precision before Pydantic validation.

## 7. Prefetch Design (Step 5.2)

### Why Prefetch Is Required
- In `Gateway.propose` (`backend/app/orchestration/adapters.py`), `context_from_snapshot()` constructs `NegotiationContext` with only partial creator/deal info (`creator_profile` omits `available`, `available_from`, and `max_exclusivity_days`; `financial_constraints` omits `commission_rate`-derived `creator_net`, `required_gross`, `gross_shortfall`, and `status`).
- Therefore, `negotiate` and `recover_deal` **must** invoke the backend's `tools(name, arguments)` closure to obtain authoritative facts.
- `Gateway.propose` tracks every `invoke(snapshot, name, arguments)` call in `calls: list[str]`, enforces a **hard cap of 6 calls per proposal** (`attempts > 6` raises `ValueError("Tool call limit reached")`), and returns `tuple(calls)` so `workers/queue.py` logs them to `agent_runs.tools`.
- All prefetch tool calls **must** go through that exact `tools` callable (never reimplementing tool math/checks locally).

### Tool Inventory & Execution Plan (Max 6 Calls)

#### `negotiate` (`AI_NEGOTIATION_MODE=prefetch`)
1. **Always-needed independent calls (4 calls, run concurrently via `asyncio.gather`):**
   - `calculate_feasible_offer({})` → `status` (`feasible|shortfall|unknown|over_limit`), `creator_net`, `required_gross`, `gross_shortfall`, `missing`.
   - `check_availability({})` → `{"status": "pass|conflict|unknown|missing_creator"}`.
   - `check_exclusivity({})` → `{"status": "pass|conflict|unknown|missing_creator"}`.
   - `get_creator_profile({})` → `max_exclusivity_days`, `available_from`, `minimum_net`, `platforms`, `niche` (or `{"status": "missing_creator"}`).
2. **Dependent call (0–1 call, only when `availability == "conflict"` or `feasible.status == "over_limit"`):**
   - `find_alternative_creators({})` → up to 3 alternative matched creators for `rematch`.
3. **Single LLM call (`generate_structured(..., Proposal)`):**
   - Receives `NegotiationContext`, compact `ToolFacts`, and code-derived `allowed_actions` (validated against `app.engines.policy`).
4. **Post-generation verification (0–1 call, if `proposal.action == "counteroffer"` and remaining tool budget > 0):**
   - `validate_counteroffer({"proposal": proposal.model_dump(mode="json")})` → `{"blockers": [...], "ready_for_review": bool}`.
   - If blockers or guardrail violations are found, regenerate at most once with the exact feedback, then re-verify or fall back to a safe `clarify`/`escalate` proposal.
   - Total tool calls: **4–6** (always `<= 6`).

#### `recover_deal` (`AI_RECOVERY_MODE=prefetch`)
1. **Always-needed independent calls (4 calls, run concurrently via `asyncio.gather`):**
   - `get_waiting_party({})` → `{"recipient": "brand" | "creator" | null}`.
   - `get_negotiation_history({})` → chronological `messages`.
   - `calculate_feasible_offer({})` → financial feasibility of current deal.
   - `check_availability({})` → detects deadline/availability conflicts.
2. **Deterministic stall diagnosis in code:**
   - Counts rejections in history (`>= 3` consecutive rejections forces `escalate` to `manager` with human-intervention rationale in code), detects silence/waiting party, budget shortfall, and deadline/availability conflicts.
3. **Single LLM call (`generate_structured(..., Proposal)`):**
   - Writes the concise `follow_up` or `escalate` draft once, followed by deterministic guardrails (including brand-facing leak protection).


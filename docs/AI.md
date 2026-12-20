# DealPilot AI Intelligence Layer

The AI layer plugs into DealPilot's existing backend via a synchronous factory `app.ai.adapter:create_adapter` returning `DealPilotAIAdapter`, which implements the four async methods expected by [`backend/app/orchestration/adapters.py`](../backend/app/orchestration/adapters.py):

1. `analyze_email(email)` — classifies an incoming brand email (`sponsorship`, `spam`, `suspicious`, `other`), extracts `CampaignTerms`, and verifies **exact substring evidence excerpts** against the source email.
2. `interpret_response(message, context)` — interprets a brand/creator reply (`accept`, `conditional_accept`, `object`, `clarify`, `decline`, `unknown`) without ever treating conditional language as acceptance.
3. `negotiate(context, tools)` — **prefetch** negotiation strategist (default): runs independent backend read-only tools concurrently in code (`asyncio.gather`), derives policy-permitted actions, calls the LLM **once** for a structured `Proposal`, enforces deterministic guardrails (including brand-facing confidentiality leak checks), and verifies counteroffers via `validate_counteroffer`. (Legacy multi-turn tool-loop preserved via `AI_NEGOTIATION_MODE=agentic`.)
4. `recover_deal(context, tools)` — **prefetch** stalled-deal recovery analyst (default): gathers waiting party, history, feasibility, and availability via backend tools, deterministically forces human manager escalation after `>= 3` rejections, and calls the LLM **once** for a concise follow-up or escalation draft.

> **Principle:** The AI proposes; the backend validates; a human approves. The AI never writes to the database, never sends external messages, and never performs financial math itself.

```mermaid
flowchart LR
    Backend["Backend Gateway (adapters.py)"] --> Adapter["DealPilotAIAdapter (adapter.py)"]
    Adapter --> Email["email_agent (1 call)"]
    Adapter --> Resp["response_agent (1 call)"]
    Adapter --> Prefetch["context_builder (concurrent tools via Gateway)"]
    Prefetch --> Neg["negotiation_agent (1 call + verify)"]
    Prefetch --> Rec["recovery_agent (1 call + 3x rejection rule)"]
    Email & Resp & Neg & Rec --> Val["validation.py (repair + exact evidence)"]
    Neg & Rec --> Guard["guardrails.py (bounds + policy + leak protection)"]
    Email & Resp & Neg & Rec --> Prov["OpenRouterProvider / FakeProvider"]
    Prov --> Quota["QuotaTracker (RPM + UTC daily + ledger)"]
    Prov --> OR["OpenRouter API (:free ordered model list)"]
```

## Setup

1. Switch to the AI branch:
   ```bash
   git fetch origin
   git checkout feature/ai
   ```
2. Install dependencies into your virtual environment:
   ```bash
   python -m pip install -r backend/requirements.txt
   ```
3. Copy `backend/.env.example` to `.env` (gitignored) and set `OPENROUTER_API_KEY` from [OpenRouter Keys](https://openrouter.ai/keys) (no credits needed for `:free` models).

## Environment Variables

| Variable | Default | Purpose |
|---|---|---|
| `AI_MODE` | `live` | Set to `live` to load `create_adapter()` (`scripted` disables live AI) |
| `AI_ADAPTER_FACTORY` | `app.ai.adapter:create_adapter` | Backend loader path (`app.<module>:<factory>`) |
| `OPENROUTER_API_KEY` | *(required in live mode)* | OpenRouter API key (server-side only; never commit or log) |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | Must remain on `https://openrouter.ai/` |
| `OPENROUTER_MODELS` | `nvidia/nemotron-3.5-lightning:free` | Ordered fallback list of allowlisted `:free` models |
| `OPENROUTER_PRIMARY_MODEL` | `nvidia/nemotron-3.5-lightning:free` | Legacy primary key (used only if `OPENROUTER_MODELS` is unset) |
| `OPENROUTER_FALLBACK_MODEL` | `nvidia/nemotron-3.5-lightning:free` | Legacy fallback key (used only if `OPENROUTER_MODELS` is unset) |
| `AI_NEGOTIATION_MODE` | `prefetch` | `prefetch` (1 LLM call, tool prefetch) or `agentic` (multi-turn tool loop) |
| `AI_RECOVERY_MODE` | `prefetch` | `prefetch` (1 LLM call, tool prefetch) or `agentic` |
| `AI_TIMEOUT` | `11` | Per-request OpenAI client timeout (seconds) |
| `AI_MAX_RETRIES` | `1` | Bounded retries for timeout/connection/5xx (each consumes quota) |
| `AI_MAX_TOOL_ITERATIONS` | `4` | Max LLM tool turns when running in `agentic` mode |
| `AI_MAX_TOOL_CALLS` | `6` | Hard tool call cap (clamped to `Gateway.propose`'s limit of 6) |
| `AI_DAILY_REQUEST_BUDGET` | `45` | UTC daily request budget (leaves headroom under 50/day free cap) |
| `AI_REQUESTS_PER_MINUTE` | `15` | Per-minute sliding-window throttle |
| `AI_DEV_CACHE` | `false` | Local dev disk cache in `.ai_cache/` (keep `false` in production) |

## Model Discovery, Allowlist & Switching Models

Run the zero-quota model probe to inspect live OpenRouter `:free` models, endpoint uptime, parameter support, and reasoning controls:

```bash
python evaluation/probe_models.py
# or from backend/:
python -m app.ai.probe
```

Every model ID must end in `:free` and exist in `ALLOWED_FREE_MODELS` in [`backend/app/ai/config.py`](../backend/app/ai/config.py). Each entry specifies `tools`, `json_schema`, `json_object`, `reasoning_control`, `max_output_tokens`, and `extra_params` (e.g. `{"reasoning": {"enabled": False, "exclude": True}}`).

- `openrouter/free` (random routing) and any non-`:free` model are **rejected at startup AND before every outbound request**.
- To add or swap a model, run the probe, verify capabilities, add it deliberately to `ALLOWED_FREE_MODELS`, and update `OPENROUTER_MODELS` in `.env`.

## Free-Only & Quota Guarantees

- `QuotaTracker` tracks requests in memory using a 60-second sliding window (`AI_REQUESTS_PER_MINUTE`) and a UTC daily budget (`AI_DAILY_REQUEST_BUDGET`).
- Failed attempts and retries call `quota.acquire()` before sending, matching OpenRouter's accounting.
- HTTP `429` immediately raises `AIQuotaExhausted` with **zero retries**.
- On `404` / no endpoints / repeated `5xx`, the provider remembers the dead model for the session and advances to the next model in `OPENROUTER_MODELS`.
- `.ai_cache/ledger.json` records local live request spend per UTC date and phase for development runs.
- In-memory counters reset on process restart (e.g. Render redeploy).

## Running Tests, Smoke, Evaluation & Live Backend

```bash
# Unit + integration tests (no network, no quota; tests default AI_MODE=scripted)
python -m pytest backend/tests/ai -q

# Full test suite + regression guard
python -m pytest -q -rA > evaluation/current_results.txt
python evaluation/compare_tests.py

# Live OpenRouter connectivity smoke check (uses ~3 free requests)
cd backend
python -m app.ai.smoke

# Evaluation harness
python evaluation/run_eval.py --mode mock
python evaluation/run_eval.py --mode live --limit 10

# Start backend in live AI mode
python -m uvicorn app.main:app --app-dir backend --reload
```

(Windows PowerShell: `$env:AI_MODE="live"; $env:AI_ADAPTER_FACTORY="app.ai.adapter:create_adapter"; python -m uvicorn app.main:app --app-dir backend --reload`)

## Render Deployment

Set these server-side environment variables in the Render dashboard (never commit `.env`):
- `ZERO_COST_MODE=true`
- `DEMO_MODE=true`
- `DEMO_WORKER=true`
- `DEMO_ACCESS_KEY=<random 32+ chars>`
- `DATABASE_URL=<postgres connection string>`
- `AI_MODE=live`
- `AI_ADAPTER_FACTORY=app.ai.adapter:create_adapter`
- `AI_NEGOTIATION_MODE=prefetch`
- `AI_RECOVERY_MODE=prefetch`
- `OPENROUTER_API_KEY=<your key>`
- `OPENROUTER_MODELS=nvidia/nemotron-3.5-lightning:free`

## Troubleshooting

- **401 / auth error:** Check `OPENROUTER_API_KEY` is set and valid; keys are redacted from logs/errors.
- **429 / `AIQuotaExhausted`:** Free-tier daily or per-minute limit reached; wait for UTC reset or reduce test volume.
- **Model unavailable (404/503):** Run `python evaluation/probe_models.py`, update `ALLOWED_FREE_MODELS`, and adjust `OPENROUTER_MODELS`.
- **Invalid JSON (`AIOutputInvalid`):** Model failed schema validation even after 1 repair attempt; verify `json_schema` / `json_object` capability flags.
- **Evidence mismatches:** Paraphrased excerpts are retried once and then dropped cleanly (clearing unsupported fields into `missing_fields`).

## Privacy Note

Free OpenRouter endpoints may log prompts. **Use synthetic data only** for all development, testing, smoke checks, and evaluations.

## Integrated live negotiation handoff

The original database recorded an objection, a completed job and four prefetch tools. A controlled repeated pitch reproduced that exact failure pattern. The strategist previously saw the original budget and allowed pitch even after a reply. The orchestration layer discarded a repeated pitch, then staged no proposal. The historical model output was unavailable, so other rejected actions remain possible.

The private Turn context carries the latest sender, message, inferred terms, current stage, recent decisions and latest approved offer. It preserves the public API. Prefetch reads independent snapshot facts concurrently. A single, currency-grounded monetary objection within constraints can request brand approval. A revised brand quote also goes back to the brand for explicit authorization. Unsupported scope, ambiguous amounts, mixed changes and conditions require clarification. A creator-facing raise requires verified brand acceptance. Both original acceptance records and manager approval remain mandatory for confirmation. See the exact acceptance grammar in backend/app/orchestration/acceptance.py. The seeded demo still uses fitness and Instagram. It has no separate agency gross cap unless configured in deal facts.

Activity uses the existing provider, model, token, latency, tools and summary fields. The summary reports request attempts, retries, switches, intent, proposed action and recipient, blockers and fallback codes when available. Missing model metadata remains unreported. No UI changes required. Time limits in seconds are 11 per request, 25 per gateway call, 52 per message job and 60 per lease. One transient retry is allowed. A 429 or exhausted quota stops the live job. Check the provider's remaining free allowance independently because the local process counters reset on restart. Never restart to evade a limit.

### Reproduce locally

Use a fresh local PostgreSQL database with no competing worker. Run from the repository root with the virtual environment activated. Put OPENROUTER_API_KEY only in the ignored local .env. Check the available quota before each live run.

```sh
createdb dealpilot_ai_verify
export DATABASE_URL=postgresql:///dealpilot_ai_verify
alembic upgrade head
export AI_MODE=live AI_ADAPTER_FACTORY=app.ai.adapter:create_adapter
export OPENROUTER_MODELS=nvidia/nemotron-3.5-lightning:free
export ZERO_COST_MODE=true AI_DEV_CACHE=false AI_TIMEOUT=11 AI_MAX_RETRIES=1
export AI_NEGOTIATION_MODE=prefetch AI_RECOVERY_MODE=prefetch
export DEMO_MODE=true DEMO_WORKER=true DEMO_ACCESS_KEY='' RENDER=false
export AI_DAILY_REQUEST_BUDGET=10 RECOVERY_IDLE_HOURS=99999
PYTHONPATH=backend python evaluation/live_workflow.py
# Optional second scenario with manual recovery, only with remaining quota
UNSEEN=1 PYTHONPATH=backend python evaluation/live_workflow.py
```

The runner prompts for every simulated manager decision. Inspect the draft, amount and recipient before typing approve. It leaves synthetic records in place. Use the existing database without recreating it for subsequent tests. Never use this runner on Supabase.

### Evidence and limits

- The isolated Nemotron run extracted all seven brief fields and produced a creator pitch in 8,081 ms using two requests. The reply was interpreted as object. A 25,862 ms attempt timed out and the next stopped after 1,221 ms with quota_exhausted. Five requests recorded overall. This was before adding the hard provider deadline and preventing replay after a terminal adapter error. Live counteroffer, confirmation, held-out scenario and recovery remain unverified. No external 429 was established.
- Two local PostgreSQL workflows with mocked inference confirmed USD 6,500 and USD 6,734.25 after repeated-pitch repair, policy checks, explicit acceptances and manager decisions.
- Run `python -m pytest -q backend/tests/ai/test_turns.py` for seven development and eleven held-out policy cases. These supply interpretations explicitly. They do not score model language understanding.
- `python evaluation/run_eval.py --mode mock` uses expected labels to construct mock replies. Across 65 fixtures, extraction and intent each matched 15/15, recipient 25/25, negotiation action 23/25, valid counteroffer 6/7, policy blocked 0/25 and recovery action 10/10. This is an orchestration check with zero provider requests. No model weights were changed.

# Countersign

**OVO Hack 48 · Negotiation track** · [Open the live demo](https://dealpilot-1lgi.onrender.com/) · [Release evidence](docs/RELEASE.md)

Countersign helps a talent manager negotiate sponsorships between brands and creators. When a creator asks for USD 6,500 on a USD 6,000 brief, the manager can see who requested the increase, what the brand authorized and which terms still need approval. The same workspace handles missing information and stalled conversations.

*Your agent drafts. You countersign.* The agent prepares every message, and nothing is sent until the manager approves it. The project was first called DealPilot. The deployed URL and some internal names still use that name.

**The deployed app runs in scripted mode.** Sign in with the separately supplied demo key. Use the sample emails and replies for repeatable results. The hosted worker makes no model calls. All messages, offers and agreements stay inside the simulation. The free service may take a moment to wake up.

The organizers confirmed that no starter kit was provided.

## Judge walkthrough

Use the demo key provided separately. The workspace label shows the configured mode before any job runs. Scripted mode uses fixed examples. Live mode uses a pretrained OpenRouter model with deterministic checks. All messages and agreements are simulated.

1. In Inbox, submit **Complete brief**. Inspect the matched creator and review the USD 6,000 pitch in Approvals.
2. Approve the pitch. Simulate the creator requesting USD 6,500. Inspect the brand-facing proposal and the tools in Agent activity. The authorized budget stays at USD 6,000.
3. Approve the counteroffer. Choose the brand's explicit approval, then approve the revised message to the creator.
4. Choose creator acceptance. Verify both parties' evidence and review the final confirmation. Only the manager's last approval produces `CONFIRMED`.
5. Try **Incomplete brief** for clarification. To try recovery, approve a fresh pitch and request a follow-up while waiting. A new reply cancels a pending follow-up.

## Architecture and tech stack

| Layer | Responsibility |
| --- | --- |
| Vue 3, TypeScript, Vite, Frappe UI, Tailwind CSS and TanStack Vue Query | Show the inbox, ranked creators, approval queue, negotiation history, recovery and agent activity. The browser calls only the FastAPI backend. |
| Python 3.12, FastAPI and Pydantic | Validate requests, isolate demo workspaces and enforce approval rules. |
| PostgreSQL, SQLAlchemy, psycopg and Alembic | Persist conversations, offers, approvals and worker jobs. Supabase hosts the deployed database. |
| Docker on Render Free | Serve the built Vue app and API from one service. An in-process worker claims database jobs and records results. |

The optional [Frappe CRM bridge](integrations/frappe/README.md) runs separately. The hosted app uses Frappe UI without running a CRM server.

## Local Frappe CRM email integration

A received email in the configured account becomes a Frappe Communication. The bridge submits its text to Countersign, waits for the worker, then links the Communication to a CRM Deal. The manager reviews drafts in the portal and selects **Sync from Countersign** to refresh the CRM stage, approval status and budget snapshot. A proposed amount can differ from the authorized budget. Only a confirmed offer moves a confirmed deal to **Won**.

1. Start the [scripted backend and Vue client](#local-setup). Use synthetic mail only. Follow the [Frappe CRM installation](integrations/frappe/README.md#local-installation) (develop branch) on a disposable site. For an existing installation, run `bench --site crm.localhost migrate`.
2. Set `DEALPILOT_URL=http://127.0.0.1:8000` and `DEALPILOT_PORTAL_URL=http://localhost:5173` in the Bench process environment. Restart Bench. Configure the [loopback test mailbox and manager](integrations/frappe/README.md#inbound-email-and-portal-review) with outgoing mail disabled.
3. Send the default synthetic brief and run `bench --site crm.localhost execute dealpilot_bridge.inbox.pull`. As the configured manager, open the linked deal, choose **Review in Countersign** and confirm the workspace change. Never share the temporary link. It carries a workspace bearer in its fragment, which the portal removes before prompting.

**Verified locally.** With a simulated Frappe interface and real FastAPI and PostgreSQL, replaying the same email produced one linked deal at USD 6,000 pending approval. The manager could request its portal link. A second workspace was denied. The bridge suite covers approval and confirmed snapshot updates with mocked services. The new mail fetch and buttons have not been verified end to end in a running Frappe browser session.

**Limits.** This integration is local only and absent from Render. Scripted mode recognizes fixture bodies. Other text triggers clarification. Duplicate protection depends on a stable Message-ID and unchanged event data. Without Message-ID the bridge uses the Communication name, so separately imported copies can create separate deals. CRM refresh after review is manual.

## AI workflow

1. **Interpret the email.** The configured adapter extracts terms or identifies missing details. A partial brief leads to a clarification draft.
2. **Evaluate the deal.** Backend tools rank eligible creators, calculate commission and check proposed amounts against policy. The agent has read-only access to these tools.
3. **Review the proposal.** A manager checks the draft and recipient. Asking a brand for a higher budget does not authorize an increased creator offer.
4. **Track replies.** The worker interprets replies and can draft a follow-up for a stalled deal. Confirmation requires matching acceptance evidence and a final manager decision.

### Verified live AI testing

Separate local trials used the pretrained OpenRouter model `nvidia/nemotron-3.5-lightning:free`. Across 27 requests including retries, the team confirmed the USD 6,000 → 6,500 scenario with manager review, staged an incomplete-email clarification and drafted recovery follow-ups.

**Limitations.** The USD 6,180 → 6,725 trial did not reach confirmation. A reviewer caught a draft that attributed the increase to the wrong party. Later attempts stopped on validation checks. The successful live run preceded the final prompt and validation edits, which received deterministic testing only. Free inference can time out or hit quotas. See [AI setup and evaluation](docs/AI.md).

## Local setup

Use Python 3.12, Node.js 22, npm and a running PostgreSQL server with database creation privileges. Run from the repository root. Scripted mode needs no provider account. Keep this keyless development server on loopback.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
createdb dealpilot_dev
export DATABASE_URL=postgresql:///dealpilot_dev
export AI_MODE=scripted ZERO_COST_MODE=true DEMO_MODE=true DEMO_WORKER=true DEMO_ACCESS_KEY=''
alembic upgrade head
alembic check
python -m uvicorn app.main:app --app-dir backend --reload
```

In a second terminal, start the [frontend](frontend/README.md).

```sh
cd frontend
npm ci
npm run dev
```

Open the URL printed by Vite and leave the local demo key blank. The default proxy targets port 8000. Check [health](http://127.0.0.1:8000/api/health) for the active mode and [readiness](http://127.0.0.1:8000/api/ready) for database access.

## Release test results

The CRM email review passed **308 automated tests** across backend and AI (252), bridge (23) and frontend (33), plus a separate local HTTP replay check. Vue type checking passed. One opt-in provider test was deselected.

### Original hosted release

**294 tests passed** on [application release eecd258](https://github.com/SohamxP/dealpilot/commit/eecd258ec2e5d985f2e3ee064cdb564e9de0739d).

| Suite | Passed |
| --- | ---: |
| Backend and AI | 252 |
| Frappe bridge | 13 |
| Vue, including eight connected scripted tests | 29 |

One optional provider test was deselected. Type checking, the production build, migration checks and Docker restart persistence passed. Hosted scripted verification covered login, ingestion, matching, recovery, clarification and final confirmation. The npm audit found five moderate development tooling issues and none in production dependencies.

For [repeatable checks](docs/RELEASE.md#local-results), prepare a separate disposable local database in the activated environment. Never run tests against hosted data.

```sh
createdb dealpilot_test
DATABASE_URL=postgresql:///dealpilot_test alembic upgrade head
```

## Team contributions

| Contributor | Work |
| --- | --- |
| Soham Panchal | Backend and system architecture, database, matching and finance rules, approval workflow, integration and deployment |
| Soham Pashilkar | AI and agent engineering, model evaluation, provider adapters, prompts, tool selection, email interpretation and recovery |
| Arya Dharmadhikari | Frontend and product experience, Vue screens, API integration, CRM inbox ingestion, portal handoff and interactive demo workflow |

<details>
<summary>Developer reference · database, contracts, API walkthrough and hosting</summary>

For persistent local configuration copy `.env.example` to an untracked root `.env`
and set `DATABASE_URL` there. Environment variables take precedence. The migration
role must be able to create the private `dealpilot` schema. Use a separate runtime
role with only the needed schema and table permissions. Keep this schema outside
the Supabase Data API. For an existing free project see the
[Supabase connection guide](https://supabase.com/docs/guides/database/connecting-to-postgres).
Prefer direct PostgreSQL where IPv6 works or the shared session pooler on IPv4.
Use the project's TLS settings and percent-encode credentials. Keep all secrets
server-side. No service-role key is needed.

## Integration contracts

The [synthetic fixtures](backend/fixtures) match the handoff examples. See the [shared contracts](backend/app/schemas/contracts.py). Send fractional money as decimal strings with at most two decimal
places. Integer amounts are accepted. Missing terms stay null. Timestamps need
a timezone. A proposal always requires approval and grants no authority to send.
Stalls use a separate timestamp so the negotiation state is retained.

The migration includes workspace-scoped foreign keys. Demo routes scope data to the session that created it.

## Matching, finance and policy

The [engines](backend/app/engines) run in memory. Use backend-supplied, workspace-scoped
facts for `Deal`, `Candidate` and `ReviewContext`. Run the focused tests with
`python -m pytest -q backend/tests/test_{finance,matching,policy,tools}.py` in Bash or Zsh.

- Commission is a fraction of gross. Round net down and required gross up to cents.
  At 20%, a $5,000 budget nets $4,000. A $4,500 minimum needs $5,625 gross.
  Missing inputs and currency mismatches require clarification. No FX conversion.
- Ranking excludes confirmed conflicts and applies the tighter of the campaign
  budget and policy ceiling. A negotiable shortfall earns zero finance points.
  Score weights are niche 30, finance 25, audience 20, engagement 10, preference
  10 and past performance 5. Tags use case-insensitive exact matches. Engagement
  earns full points at 10%. Past performance is a fraction from 0 to 1. Unknown
  signals earn zero. The top three sort by score then creator ID.
- Review checks structured fields only. A brand request can exceed the current
  campaign budget within policy. Creator offers cannot. A manager still needs to
  check the draft against the terms. Revalidate against live facts and the stored
  version before any future approval.
- [Read-only tools](backend/app/tools/readonly.py) accept a backend-built snapshot,
  a tool name and an argument object. Only the last two come from the agent.
  No tool writes to the database, approves an offer or sends a message.

## Run the simulated workflow

With the API running locally on port 8000 and the virtual environment active,
run `python backend/demo.py` in another terminal from the repository root.
The walkthrough creates its own demo workspace and acts as the simulated manager
for five approvals. It ends at `CONFIRMED` for USD 6,500.00. Each run leaves its
synthetic records in the local database. No external messages are delivered.

### Manual walkthrough

Use a local migrated database and the Uvicorn command above. Open
[Swagger UI](http://127.0.0.1:8000/docs). All messages and proposals are simulated.
The adapter matches exact fixture bodies. It makes no provider calls.

1. Call `POST /api/demo/sessions` to seed an isolated synthetic manager workspace.
   Use the returned access token in Swagger's Authorize dialog. Treat it as a
   secret. It grants manager access to that demo until the workspace is deleted.
2. Submit [CompleteEmail.json](backend/fixtures/CompleteEmail.json) to
   `POST /api/inbox/ingest`. Save the returned job and deal IDs. Replaying the
   same event returns the original 202 receipt. Poll `GET /api/jobs/{job_id}`
   for current status. Changed content under the same event ID returns 409.
3. On completion, inspect `GET /api/deals/{deal_id}/matches` and
   `GET /api/deals/{deal_id}`. Review the pitch in `actions`. The scripted demo
   assumes a 20% commission on the $6,000 gross campaign.
4. Call `POST /api/actions/{action_id}/approve` with the current version, e.g.
   `{"state_version":4}` for the initial complete fixture. An optional
   `edited_draft` changes wording only. Managers must check the text against the
   structured terms. The backend validates structured fields and versions, and
   does not parse edits. Use `/reject` with the version to close without sending.
5. Submit [CreatorReply.json](backend/fixtures/CreatorReply.json) to
   `POST /api/deals/{deal_id}/reply`. Poll the new job, then review the $6,500
   brand request. Approving records one simulated message and moves the deal to
   `AWAITING_BRAND`. The authorized budget remains unchanged.
6. Submit [BrandAcceptance.json](backend/fixtures/BrandAcceptance.json) to the
   same reply endpoint. Poll again and approve the revised creator offer.
7. Submit [CreatorAcceptance.json](backend/fixtures/CreatorAcceptance.json).
   The new `confirm` action requires a separate manager decision. Approval
   rechecks both messages, the offer and financial policy. It records the
   agreement without sending another message. To test a direct acceptance,
   submit [InitialAcceptance.json](backend/fixtures/InitialAcceptance.json)
   immediately after the original pitch instead of steps 5–7.

[IncomingEmail.json](backend/fixtures/IncomingEmail.json) produces a clarification
draft. Unrecognized text stops at `CLARIFICATION_REQUIRED`. There is no automatic
confirmation. Use `GET /api/dashboard`, `/api/creators`, `/api/messages` and
`/api/deals` for session data. The latter two support limit and offset.

The in-process worker processes demo jobs with a 60-second lease and up to
three attempts. Set `DEMO_WORKER=false` to pause it and `DEMO_MODE=false` to
disable the demo. This is a local demo with open session creation, no session
expiry and no production identity system. Keep it off public networks.

### Negotiation and recovery

- For unresolved replies on identified campaigns,
  `POST /api/deals/{deal_id}/negotiate` requests a clarification draft. Initial
  pitches and counteroffers already run through ingestion and reply jobs.
- `POST /api/deals/{deal_id}/recover` simulates a stall for a waiting deal.
  `GET /api/recovery` lists stalled deals. The active worker also scans once a
  minute in batches of 25 after `RECOVERY_IDLE_HOURS` of inactivity (default 48).
  No scan runs while the app sleeps. No external scheduler is configured.
- A follow-up enters the same approval queue. Approval and rejection both resume
  the prior waiting state. A reply invalidates an outstanding follow-up.
  Use distinct event IDs for each new message in one workspace.

### Agent integration boundary

The [async interface](backend/app/orchestration/adapters.py) defines
`analyze_email`, `interpret_response`, `negotiate` and `recover_deal`.
Email evidence uses exact excerpts from the originating event. The gateway
validates returned schemas and applies a 25-second deadline and a six-call
read-only tool budget per proposal. The default concurrency is two.

Live calls run outside database transactions. The worker rechecks the lease and deal version before writeback. Agent activity returns provider, reported model, latency, tools, available token usage and sanitized blockers. Scripted jobs use local fixtures and no model. Neither mode sends external messages.

### AI Intelligence Layer

The OpenRouter free-only AI adapter (`app.ai.adapter:create_adapter`) plugs into `Gateway` when `AI_MODE=live`. All AI proposals require human manager approval; the AI never writes to the database, never sends external messages, and never computes financial math itself (it calls the backend's read-only tools).

- **Architecture (`backend/app/ai/`):**
  - `analyze_email(email)` classifies incoming brand emails (`sponsorship`, `spam`, `suspicious`, `other`), extracts `CampaignTerms`, and verifies **exact verbatim substring excerpts** from the source email (`validation.py`).
  - `interpret_response(message, context)` classifies brand/creator replies (`accept`, `conditional_accept`, `object`, `clarify`, `decline`, `unknown`) without ever treating conditional language as acceptance.
  - `negotiate(context, tools)` defaults to **prefetch mode** (`AI_NEGOTIATION_MODE=prefetch`): code concurrently prefetches backend tool facts (`calculate_feasible_offer`, `check_availability`, `check_exclusivity`, `get_creator_profile`, and `find_alternative_creators` when needed) via `Gateway`, derives policy-permitted actions, requests one structured proposal with bounded repair, enforces guardrails (including brand-facing commission/floor leak checks), and verifies counteroffers with `validate_counteroffer`. (Legacy multi-turn tool loop is preserved via `AI_NEGOTIATION_MODE=agentic`.)
  - `recover_deal(context, tools)` defaults to **prefetch mode** (`AI_RECOVERY_MODE=prefetch`): gathers waiting party, history, feasibility, and availability via backend tools, deterministically forces manager escalation after `>= 3` rejections, and drafts a concise follow-up or escalation.
- **Free-only & quota safety:** Only `:free` models on `ALLOWED_FREE_MODELS` (`backend/app/ai/config.py`) are permitted (`openrouter/free` and paid models are rejected). `QuotaTracker` enforces `AI_REQUESTS_PER_MINUTE` (default `15`) and `AI_DAILY_REQUEST_BUDGET` (default `45`), stopping immediately on `429`.
- **Setup & running locally:**
  1. Copy `.env.example` (or `backend/.env.example`) to `.env` (gitignored) and set `OPENROUTER_API_KEY` (no credits required for `:free` models), `DATABASE_URL`, and `AI_MODE=live`.
  2. Install dependencies: `python -m pip install -r backend/requirements.txt`.
  3. Discover live free OpenRouter models (consumes zero completion quota):
     `python evaluation/probe_models.py`
  4. Run AI unit tests (no network/quota): `python -m pytest backend/tests/ai -q`.
  5. Run full test suite + regression guard:
     `python -m pytest -q -rA > evaluation/current_results.txt` and `python evaluation/compare_tests.py`.
  6. Run live smoke test (consumes ~3 free requests): `cd backend && python -m app.ai.smoke`.
  7. Run evaluation: `python evaluation/run_eval.py --mode mock` (or `--mode live --limit 10`).
  8. Start API with live AI:
     - Bash: `AI_MODE=live AI_ADAPTER_FACTORY=app.ai.adapter:create_adapter python -m uvicorn app.main:app --app-dir backend --reload`
     - PowerShell: `$env:AI_MODE="live"; $env:AI_ADAPTER_FACTORY="app.ai.adapter:create_adapter"; python -m uvicorn app.main:app --app-dir backend --reload`
- **Privacy note:** Free OpenRouter endpoints may log prompts. Use synthetic data only.
- See [docs/AI.md](docs/AI.md) for the complete environment variable table, Render deployment checklist, and troubleshooting, and [docs/AI_DISCOVERY.md](docs/AI_DISCOVERY.md) for contract and prefetch design details.

## Docker and hosted setup

From the repo root, run `scripts/docker-smoke.sh` with Docker running. It builds
`dealpilot:local`, starts disposable PostgreSQL on an internal network, migrates
it, runs the synthetic walkthrough, then checks the confirmed deal after a new
API container starts on port 10000. It publishes no ports and cleans up its
containers and network. To try liveness alone after the build, run
`docker run --rm -p 127.0.0.1:8000:8000 dealpilot:local`.

The image runs as a non-root user. If `frontend/package.json` exists, the Node
stage expects an npm lockfile and `npm run build` producing `dist/index.html`.
Otherwise the image serves only FastAPI. No server credentials belong in Vite
variables, build arguments or the image.

### Supabase

1. Use a dedicated Free project. From Connect, select the direct PostgreSQL
   connection when reachable, or the shared **Session pooler** on port 5432
   for IPv4. See [Supabase connection options](https://supabase.com/docs/guides/database/connecting-to-postgres).
   Avoid the transaction pooler for this setup.
2. For migrations, put the URI in the ignored root `.env` as `DATABASE_URL`.
   Percent-encode special characters in credentials and configure TLS using
   the project certificate. Check for shell overrides before running Alembic.
   Keep credentials out of chat, Git and screenshots.
3. With the virtual environment active and the target verified, run
   `alembic upgrade head` and `alembic check`. These operate on the selected
   database. Never point `TEST_DATABASE_URL` at this project. Leave the
   `dealpilot` schema outside the Data API's exposed schemas.
4. Use a separate restricted login for the web service, with schema usage
   and SELECT, INSERT and UPDATE on the app tables. The runtime does not
   run migrations. Neither an inference key nor a service-role key is needed.

### Render

The [Blueprint](render.yaml) describes a single free Docker web service with
automatic deploys switched off. Select a branch containing the deployment files
and verify the Free instance and workspace billing settings before applying.
No Render database or paid worker is required. Check the
[Blueprint reference](https://render.com/docs/blueprint-spec) and
[free service limits](https://render.com/docs/free) before deployment.

- The initial deployment is health-only. Check `/api/health`. A 503 from
  `/api/ready` is expected until the migrated Postgres connection is configured.
- Set the runtime `DATABASE_URL` only in Render's server environment. Check
  `/api/ready` before enabling a demo. Use it as the service health check once
  database connectivity is required.
- For a private synthetic demo, set a random `DEMO_ACCESS_KEY` of at least 32
  characters and `DEMO_MODE=true`. Render sets [RENDER=true](https://render.com/docs/environment-variables).
  Supply the key in the `X-Demo-Key` header only to create a session, then use
  its bearer token. Never embed the key in a frontend bundle. The invitation
  gate does not expire existing sessions or replace production authentication.

</details>

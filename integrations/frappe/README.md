# Countersign Bridge for Frappe CRM

Frappe CRM → authenticated Frappe POST → FastAPI → PostgreSQL. FastAPI owns negotiation, matching, money, jobs and decisions. CRM owns contacts, organizations, presentation, the inbound mailbox and a refreshable deal snapshot. The Vue portal is where the manager decides. No outgoing email, inbound webhook, background sync or new backend route. Use synthetic data only.

## Local installation

Use [official CRM](https://github.com/frappe/crm) and [Bench installation guidance](https://docs.frappe.io/crm/introduction/installation). Match both branches to version-15. Tested the server on native Apple Silicon Linux ARM64 in Docker with frappe/erpnext:v15 (Frappe 15.131.1, Python 3.11), CRM 15.1.3 at 08b7c75, MariaDB 10.11 and Redis. ERPNext isn't required on the site. Browser assets and dashboards remain unverified.

On a fresh development machine with Bench, Python 3.11, MariaDB, Redis, Node and Yarn available, run the following from outside the Countersign repository. Skip site creation and CRM installation on an existing compatible development site. Use a separate disposable site for smoke tests. Keep outgoing mail disabled and avoid connecting mail accounts or automations.

```sh
bench init --frappe-branch version-15 --python python3.11 crm-bench
cd crm-bench
bench get-app --branch version-15 https://github.com/frappe/crm.git
bench new-site crm.localhost
bench --site crm.localhost set-config mute_emails 1
bench --site crm.localhost install-app crm
bench build --app crm
ln -s "$HOME/dealpilot/integrations/frappe" apps/dealpilot_bridge
env/bin/pip install -e apps/dealpilot_bridge
grep -qxF dealpilot_bridge sites/apps.txt || printf '\ndealpilot_bridge\n' >> sites/apps.txt
bench --site crm.localhost install-app dealpilot_bridge
bench --site crm.localhost list-apps
```

For Docker, mount the integration directory at apps/dealpilot_bridge instead of linking it. Run Bench commands inside the container. After updates run `bench --site crm.localhost migrate` and restart web processes. Installation and migration create the fields below. Reserve their names.

### Server configuration

Set these only in the Frappe server process environment before startup.

- `DEALPILOT_URL` is the origin without /api. Use `http://127.0.0.1:8000` on the same machine or `http://dp-api:8000` on an isolated Docker network. Hosted requests require HTTPS. The existing scripted fallback is `https://dealpilot-1lgi.onrender.com`.
- `DEALPILOT_DEMO_KEY` must match FastAPI's DEMO_ACCESS_KEY when protected. Supply through server secrets. Omit for an unprotected isolated backend. Never copy provider secrets, database URLs or tokens into CRM fields or scripts.

For local FastAPI follow the [backend setup](../../README.md). In the repo's activated environment use a fresh local database and override any hosted .env values.

```sh
createdb dealpilot_bridge_dev
export DATABASE_URL=postgresql:///dealpilot_bridge_dev
export DEMO_MODE=true DEMO_WORKER=true AI_MODE=scripted ZERO_COST_MODE=true RENDER=false DEMO_ACCESS_KEY=''
alembic upgrade head
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

In another terminal in crm-bench, run the development processes with a separate CRM port (or use the isolated Docker network). Keep these services local.

```sh
export DEALPILOT_URL=http://127.0.0.1:8000
bench set-config -g webserver_port 8001
bench setup procfile
bench start
```

Use crm.localhost:8001/crm. The server-only alternative with Redis already running is `bench --site crm.localhost serve --port 8001 --noreload`. Do not deploy CRM into the existing Render container. Local development requires no public host or subscription. Keep Render and Supabase unchanged.

## Arya's interface contract

Use [CRM custom actions](https://docs.frappe.io/crm/custom-actions) and [custom fields](https://docs.frappe.io/crm/custom-fields). In this CRM version check CRM Form Script for CRM Deal and its setupForm actions. Use the authenticated same-origin [Frappe API](https://docs.frappe.io/framework/user/en/api/rest) with CSRF protection. POST JSON to `/api/method/dealpilot_bridge.api.<method>`. Read the Frappe response's `message`. Handle non-2xx responses, refresh on conflicts and show generic errors. Escape message and activity text.

| Method | Arguments | Result or use |
|---|---|---|
| start_session | none | ready flag, reuses encrypted server session |
| ingest | event object from backend/fixtures/CompleteEmail.json | job_id, deal_id, status |
| poll | job_id | status and activity with model, tools, timing, usage and summary |
| details | deal_id | state_version, campaign_terms, messages, actions with proposals, offers |
| matches | deal_id | ranked creator IDs, scores, checks, evidence, clarification |
| reply | deal_id, event with event_id, sender_role (brand or creator), body, received_at | simulated job |
| negotiate, recover | deal_id | job, subject to backend eligibility |
| approve, reject | deal_id, action_id, version (integer), optional notes | reviewed action ID, status and deal_version |
| sync | deal_id, optional brand_name | CRM name, state, version |

1. Provide session and synthetic inbox controls. Keep each event ID stable for identical deliveries. Retain job IDs for activity. Poll every 2 seconds for up to 30 calls, stop on completed or failed, allow manual refresh.
2. After completion or a decision call details and sync. Show pending actions alongside terms and conversation. Require explicit human review for each decision including confirmation. Pass the displayed state_version. Never approve on page load, sync or drag.
3. Arrange read-only fields, match and activity panels, simulated replies, recovery controls and dashboards. Manage native contact and organization links separately. Disable stage dragging for linked deals. Soham Panchal maintains this bridge. Soham Pashilkar owns agents and model adapters.

### CRM Deal fields

Prefix every suffix below with `custom_dealpilot_`. Data fields preserve decimal strings and timestamps. Version is an Int.

| Suffix | Source |
|---|---|
| id | Unique Countersign deal ID used for upsert |
| brand | Optional CRM label supplied on sync, absent from DealView |
| creator | Selected creator_id |
| gross, currency | Latest proposed or confirmed offer, otherwise campaign budget and currency |
| state, version | Exact state and state_version |
| offer | Latest active offer version, amount, currency and status |
| approval | Most recent action status |
| stalled_at | Stall timestamp, recovery progress via poll |
| activity | last_activity from the first 1,000 deal summaries, otherwise blank |

Native stage is Won for CONFIRMED or COMPLETED with a confirmed offer, Ready to Close for pending confirmation, Negotiation for active negotiation, approval or replies, otherwise Qualification. Group dashboard totals by exact state and currency. Closed and rejected records use the fallback stage because native Lost requires additional CRM data. Native deal_value is independent. Campaign terms, messages and agent activity stay in authenticated views.

### Inbound email and portal review

Optional. An email that arrives in one configured CRM Email Account starts the Countersign workflow:

1. Frappe fetches the email and saves a Communication.
2. `dealpilot_bridge.inbox.received` sends the plain-text body to `/api/inbox/ingest` as the inbox user, waits for the job, and syncs a CRM Deal.
3. The bridge links the deal to a CRM Organization (the one whose website matches the sender's domain, else a new one) and to the sender's Contact (matched by email, else new). It copies the contact's email and mobile number and sets the deal value and currency from Countersign's terms. The email is linked to the deal, so it shows in the deal's timeline.
4. On the CRM Deal, **Review in Countersign** opens the portal on the same deal and workspace. **Sync from Countersign** refreshes the snapshot after a decision.

Only a manager with access to the backend deal can request a link. The portal removes the token fragment before asking to use the workspace in this tab. Never share links or log responses. Use a local API on port 8000 (localhost, 127.0.0.1 or dp-api) and a trusted HTTP portal on localhost or 127.0.0.1, port 5173 or 8000. Sign in as the configured inbox manager.

Set these in site config:

```sh
bench --site crm.localhost set-config mute_emails 1
bench --site crm.localhost set-config dealpilot_inbox "DealPilot Inbox"
bench --site crm.localhost set-config dealpilot_inbox_user Administrator  # optional, the default
```

Set `DEALPILOT_PORTAL_URL` in the Frappe server environment, for example `http://localhost:5173` for the Vite dev server. Without it the portal link uses `DEALPILOT_URL` if that is a permitted loopback portal serving the Vue app.

For a local test mailbox with no external account, run `tools/local_mail.py`. It accepts SMTP on 127.0.0.1:2525 and serves the same messages over POP3 on 127.0.0.1:2110. Messages stay in memory.

```sh
env/bin/python apps/dealpilot_bridge/tools/local_mail.py serve
```

Create an Email Account named `DealPilot Inbox` with POP3, server `127.0.0.1`, port `2110`, no SSL, incoming enabled and outgoing disabled. Any password works. Then send a brand email and fetch it:

```sh
python3 apps/dealpilot_bridge/tools/local_mail.py send --sender "PulseFit <partnerships@example.test>" --subject "Fitness campaign"
bench --site crm.localhost execute dealpilot_bridge.inbox.pull
```

In scripted mode the backend recognizes only the fixture bodies. The default `--body` is the CompleteEmail fixture. Other text gets a clarification request. If the ingest fails, the email is kept and an Error Log records the cause.

A bench with `maintenance_mode` set in common site config refuses every write from the web. Set `maintenance_mode 0` for the demo site.

### Access and limits

Sales User, Sales Manager or System Manager with CRM Deal write access required. Creation also requires create access. Only managers can decide or request portal links. Use a manager account throughout a complete demo. Each site, origin and Frappe user has a separate encrypted bearer in Frappe's password store. There is no cross-user approval delegation or session reset UI. Protect the site's encryption key. Keep the origin fixed per site. Linked records are owner-filtered through Frappe document and list hooks. Trusted administrators, raw SQL reports and custom sharing rules need separate review before multi-tenant use.

Reads get one retry on transport failure or transient gateway errors. Socket timeout is 12 seconds per attempt. POSTs are never retried automatically. After an uncertain outcome refresh before deciding again. A sync failure cannot roll back a backend decision. Ordinary linked stage and snapshot edits are blocked and never trigger a FastAPI transition.

## Verification

From repo root with the virtual environment activated, run against a fresh disposable PostgreSQL database only.

```sh
createdb dealpilot_bridge_test
export DATABASE_URL=postgresql:///dealpilot_bridge_test
export TEST_DATABASE_URL="$DATABASE_URL" AI_MODE=scripted ZERO_COST_MODE=true RENDER=false DEMO_ACCESS_KEY=''
alembic upgrade head
python -m pytest -q
(cd integrations/frappe && python -m pytest -q)
ruff check integrations/frappe
```

The bridge suite mocks HTTP and Frappe, including manager decisions. For real local HTTP verification with the scripted development backend and fresh site above, run the following from the repo root using Bench's Python with requests installed.

```sh
"$HOME/crm-bench/env/bin/python" integrations/frappe/tests/local_smoke.py
```

The smoke test prompts for the disposable local Administrator password, checks guest denial, ingests CompleteEmail, polls, retrieves matches, syncs twice and verifies that forcing Won fails. It leaves one pending synthetic deal. No approval is sent.

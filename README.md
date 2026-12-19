# dealpilot
An agentic AI platform for creator sponsorship negotiation, intelligent email management, and stalled deal recovery.

## Phase 1 backend

Run from the repository root with Python 3.12. No API keys, hosted database or
inference calls are needed for the health check or contract tests.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
python -m pytest -q
python -m uvicorn app.main:app --app-dir backend --reload
```

- [Liveness](http://127.0.0.1:8000/api/health) returns `{"status":"ok"}`.
- [Readiness](http://127.0.0.1:8000/api/ready) returns 503 until the app can read the migrated workspaces table.
- [API docs](http://127.0.0.1:8000/docs) and [OpenAPI](http://127.0.0.1:8000/openapi.json) expose the two implemented routes and proposed shared schemas.

## PostgreSQL

For local development with a running PostgreSQL server and permission to create a
database, stop Uvicorn and run the following in the activated shell.

```sh
createdb dealpilot_dev
export DATABASE_URL=postgresql:///dealpilot_dev
alembic upgrade head
alembic check
PYTHONPATH=backend python -m app.seed
TEST_DATABASE_URL="$DATABASE_URL" python -m pytest -q
python -m uvicorn app.main:app --app-dir backend --reload
```

The seed is optional. It inserts a simulated workspace, manager, brand and creator.
Integration tests use a migrated disposable database and roll back their records.
Without `TEST_DATABASE_URL` they skip. Never point tests at a hosted or shared database.

For persistent local configuration copy `.env.example` to an untracked root `.env`
and set `DATABASE_URL` there. Environment variables take precedence. The migration
role must be able to create the private `dealpilot` schema. Use a separate runtime
role with only the needed schema and table permissions. Keep this schema outside
the Supabase Data API. For an existing free project see the
[Supabase connection guide](https://supabase.com/docs/guides/database/connecting-to-postgres).
Prefer direct PostgreSQL where IPv6 works or the shared session pooler on IPv4.
Use the project's TLS settings and percent-encode credentials. Keep all secrets
server-side. No service-role key is needed.

## Integration status

The [synthetic fixtures](backend/fixtures) match the handoff examples. Review
[shared contracts](backend/app/schemas/contracts.py) with both teammates before
integration. Send fractional money as decimal strings with at most two decimal
places. Integer amounts are accepted. Missing terms stay null. Timestamps need
a timezone. A proposal always requires approval and grants no authority to send.
Stalls use a separate timestamp so the negotiation state is retained.

The migration includes workspace-scoped foreign keys. Future data routes must
authorize the workspace and scope every query. No user-data routes are enabled.
The next backend step is deterministic matching and financial policy tests,
followed by queued ingestion, approval and simulated messaging. Provider settings
are placeholders. There is no inference, delivery, worker or deployment yet.

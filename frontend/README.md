# Countersign frontend

Vue 3, TypeScript and Vite, with [Frappe UI](https://ui.frappe.io) components and Tailwind CSS.
The app calls the backend with relative `/api` URLs only.

## Run

```sh
cd frontend
npm ci
cp .env.example .env   # sets the backend that the dev server proxies to
npm run dev
```

Open the printed URL and type the demo access key on the sign-in screen.
The key goes to `POST /api/demo/sessions` once. The app does not store it.
Only the returned bearer token is kept, in `sessionStorage`, until the tab closes.
Do not put the key in `.env`, in a `VITE_` variable or in source code.

`DEALPILOT_API_TARGET` is read by `vite.config.ts` only and is not part of the bundle.
Without it the proxy uses `http://127.0.0.1:8000`.

## Check

```sh
npm run typecheck
npm test
npm run build
```

`npm test` skips the tests that need a backend. To run them, set the target.
Each run creates synthetic demo workspaces on that backend.

```sh
DEALPILOT_API_TARGET=http://127.0.0.1:8000 npm test
```

For a hosted backend also set `DEALPILOT_DEMO_KEY` in the shell for that command.

## Deploy

The root `Dockerfile` runs `npm ci` and `npm run build` when `frontend/package.json`
exists. FastAPI then serves `dist/` from the same origin as the API.

## Structure

| Path | Purpose |
| --- | --- |
| `src/api` | Typed client, response types and query composables |
| `src/session.ts` | Demo session and bearer token |
| `src/router.ts` | Routes, one per screen |
| `src/jobs` | Job tracking and polling |
| `src/lib` | Formatting, deal states and scripted demo messages |
| `src/components` | Shared interface parts built from Frappe UI |
| `src/pages` | One file per screen |

## Backend limits that the interface works around

- No job list endpoint. The app remembers the jobs it starts in `sessionStorage`.
  Jobs from another tab or from the background recovery scan do not appear in Agent activity.
- No pending action list. Approvals reads each deal in `PENDING_APPROVAL`.
- The dashboard endpoint returns three counts. The pipeline is grouped from `GET /api/deals`.
- Creators have an identifier and no display name.
- Deals have no title. The app shows the subject of the first email.
- Scripted mode matches the fixture bodies exactly. `src/lib/scenarios.ts` holds copies.
  Update them if `backend/fixtures` changes.
- The client reads `ai_mode` directly from `GET /api/health` before the first job. A missing field leaves the mode unknown.
- Agent activity displays the provider and model reported for that job, with missing metadata explicitly marked.
- A live backend records provider `injected-adapter` and model `unreported`.
  Agent activity shows "Live AI · model not reported" until the backend records real names.
- Reply suggestions come from the deal's approved proposals (`src/lib/replies.ts`).
  In scripted mode only suggestions that equal a fixture body are shown.

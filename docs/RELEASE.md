# Hackathon release verification

## Local results

On 2026-12-20 the release branch passed 252 backend and AI tests, 13 Frappe bridge tests and 29 Vue tests including eight against a fresh scripted backend. One opt-in provider test was deselected. The separate live workflow below used real inference. Vue type checking and production build passed. Alembic reported head 9481d18ff621 with no pending changes. Docker smoke covered migrations, readiness, manager review, recovery, confirmation and persistence after restart.

For repeatable checks, follow the [local database instructions](../README.md). Set both DATABASE_URL and TEST_DATABASE_URL to the disposable migrated test database for pytest. Run the frontend against another local development database. Do not use Supabase for these checks.

```sh
DATABASE_URL=postgresql:///dealpilot_test TEST_DATABASE_URL=postgresql:///dealpilot_test AI_MODE=scripted ZERO_COST_MODE=true python -m pytest -q
(cd integrations/frappe && python -m pytest -q)
(cd frontend && npm ci && npm run typecheck && DEALPILOT_API_TARGET=http://127.0.0.1:8000 npm test && npm run build)
bash scripts/docker-smoke.sh
```

## Live results

The isolated local release trials used 27 OpenRouter attempts, including retries, on `nvidia/nemotron-3.5-lightning:free`. No model training or external email delivery occurred. Job API responses and PostgreSQL records agreed on provider, model, tool calls, blocker codes, latency and token counts.

| Scenario | Requests | Observed result |
|---|---:|---|
| USD 6,000 to 6,500 | 7 | Confirmed after manager review of pitch, brand counter, creator offer and final agreement. Pitch origin repaired once. The counter passed validate_counteroffer. |
| Incomplete email | 1 | Brand clarification pending review |
| USD 6,180 to 6,725 | 19 across four trials | Creator matched, recovery follow-up staged and brand counter validated. Reviewer stopped the draft for misattributing the increase to the brand. Later trials stopped on origin or offer checks. No confirmation. |

The four successful main workflow jobs took 7.594, 2.240, 4.540 and 1.451 seconds respectively, excluding review time. Live recovery took 1.370 and 1.493 seconds. The successful workflow preceded the final prompt and validation edits. A later timeout recovered with one retry. The last draft failed the combined offer check. The exact rejected text was not retained. The final code distinguishes amount, currency and exclusivity failures and accepts numerically equivalent decimal formatting. Only deterministic tests cover the final changes. Use scripted mode for the public demo.

## Dependencies

The initial npm audit reported eight moderate findings. Three appeared under the production dependency tree via Frappe UI → Tailwind typography → postcss-selector-parser. The parser is used to process CSS during builds. A scoped override to 6.1.6 brought `npm audit --omit=dev` to zero.

Five moderate development findings remain under Vue Test Utils → js-beautify → glob and editorconfig → minimatch. Special file patterns can cause excess processing or incorrect ignore matching in tooling. The runtime image contains static assets and Python, without the npm dependency tree. Keep untrusted file patterns out of test tooling. A non-forced npm audit fix left the five findings. Recheck after upstream updates allow patched glob and minimatch versions.

## Publication and deployment

Fetch and check ancestry again before publication. Push the existing feature/ai branch and integration/release separately. The release contains the AI branch plus later release fixes. Fast-forward main only if it remains an ancestor and branch protections allow it. Otherwise use a reviewed pull request. Stop on divergent updates.

After authorization deploy the verified SHA manually on the existing free Render Docker service. Keep automatic deployment off and retain existing database credentials, certificate and protected demo key. Keep AI_MODE=scripted, ZERO_COST_MODE=true, DEMO_MODE=true and DEMO_WORKER=true. Check /api/health, /api/ready and the Vue landing page. Keep the prior deploy available for rollback. Switching the public service to live inference is a separate decision.

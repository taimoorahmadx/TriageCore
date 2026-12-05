# Saved API responses

Generated from real runs by `scripts/generate_api_mocks.py` (task S5, on the backend branch). They
replaced the hand mocks of checkpoint C1. Regenerate them there; do not edit by hand.

The UI uses them only with `VITE_API_MODE=mock` (`src/api/mock.ts`). POST requests return the saved
run closest to the request, and Slack sending is unavailable.

| File | Endpoint |
|---|---|
| `runs_inbox.json` | `GET /api/runs` (stages and engine omitted) |
| `run_*.json` | `GET /api/runs/{id}` and the POST run endpoints |
| `health.json` | `GET /health` |
| `policy.json` | `GET /api/policy` |
| `mutants_react.json` | `GET /api/qa/mutants?app=react` |
| `healer_runs_react.json` | `GET /api/healer/runs?app=react` |
| `ci_cases.json` | `GET /api/ci/cases` |

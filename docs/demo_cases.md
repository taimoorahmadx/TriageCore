# TriageCore Live Demo Cases (S7)

All demo cases below are selected from real benchmark runs and verified offline via `make demo-check`
(`python scripts/demo_check.py --mode replay`). Every LLM response is cached in
`results/qa_benchmark/relocation_cache/` (65 entries) and `results/ci_benchmark/facts_cache.json`
(202 entries), so the demo runs live under `TRIAGECORE_LLM_MODE=fallback` and falls back seamlessly
to recorded answers if Groq or Wi-Fi is unavailable.

## Verified Demo Matrix (Rehearsed 2026-12-05)

| # | Demo ID | Flow / Source | Case / Mutant / Healer Run ID | Risk Tier | Measured Cause | Confidence | Measured Action | Ground Truth (reveal after) |
|---|---|---|---|---|---|---:|---|---|
| 1 | `qa_rename_heal` | QA (`POST /api/qa/run`) | `react` · `add_first` · `rename` | `low` | `stale_selector` | `98%` | **`heal`** | `stale_selector` |
| 2 | `qa_regression_escalate` | QA (`POST /api/qa/run`) | `react` · `add_first` · `rename_throw` | `low` | `likely_regression` | `100%` | **`escalate`** | `likely_regression` |
| 3 | `qa_high_risk_escalate` | QA (`POST /api/qa/run`) | `react` · `add_first` · `rename` (`risk_tier_override: {"add_first": "high"}`) | `high` | `stale_selector` | `98%` | **`escalate`** | `stale_selector` *(same 98% evidence < 99% high-risk break-even)* |
| 4 | `ci_auto_fix` | CI (`POST /api/ci/run`) | `bump-17f2bcaaba4805b218743f575919360c5aec5da4` (`micycle1/PGS`) | `default` | `dependency` | `83%` | **`auto-fix`** | `dependency` (BUMP compilation failure from breaking dep update) |
| 5 | `ci_escalate` | CI (`POST /api/ci/run` & S9 webhook replay) | `fastapi-fastapi-40113062409` (`fastapi/fastapi #40113062409`) | `default` | `bug` | `44%` | **`escalate`** | `bug` *(also stored as `tests/fixtures/webhooks/demo_workflow_run.json`)* |
| 6 | `verify_masked_reject` | Verify (`POST /api/verify/run`) | `react__add_first__rename_persist_fail` | `medium` | `app_regression` | `96%` | **`reject`** | `masked` *(healer wrote an innocent `locator_only` diff; runtime save-API 500 exposed the hidden bug)* |
| 7 | `verify_heal_accept` | Verify (`POST /api/verify/run`) | `react__add_first__rename` | `medium` | `stale_test` | `96%` | **`accept`** | `correct_heal` *(genuine `locator_only` fix, clean trace, matching element kind)* |

## Webhook Replay Demo Command (S9)

With the API running (`make demo` or `make api`) and `GITHUB_WEBHOOK_SECRET` (plus optional
`TRIAGECORE_SLACK_WEBHOOK_URL`) set in `.env`:

```bash
python scripts/replay_webhook.py tests/fixtures/webhooks/demo_workflow_run.json
```

This signs the stored real `fastapi/fastapi` `workflow_run` payload (`#40113062409`) with
`X-Hub-Signature-256`, POSTs to `/api/ci/webhook` (`202 Accepted`), triages the failure in the
background (`trigger: "webhook"`), stores the `Run` in the inbox, and delivers the Slack Block Kit
alert when `TRIAGECORE_SLACK_WEBHOOK_URL` is configured.

## Pre-Flight Check Command (S6)

```bash
make demo-check
```

Verifies `/health` (`ok=True`, `chromium=True`, cached entries present) and replays all 7 demo cases
offline (`TRIAGECORE_LLM_MODE=replay`) to confirm every case matches its expected action.

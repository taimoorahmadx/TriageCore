# TriageCore

A shared decision engine for browser-test recovery, CI failure triage, and automated test-fix verification.
QA, CI, and fix-gate agents collect different evidence, then use the same **ConfidenceEngine**
(`src/core/`) to diagnose likely causes and choose an action or escalate to a person.

Final-year project at FAST School of Computing.

## How it works

The engine groups observed signals, estimates cause probabilities with semi-naive Bayes, then
chooses the action with the lowest expected loss for the configured risk tier. Missing evidence is
left out, hard safety blocks prevent ambiguous fixes, and escalation is always available. Groq
proposes selectors or extracts CI facts; no LLM ever makes the decision.

## Architecture

```mermaid
flowchart LR
    subgraph inputs[" INPUTS "]
        A[QA Scenarios]
        B[CI Logs + Commits]
        C[GitHub Webhooks]
    end

    subgraph agents[" AGENT PIPELINES "]
        D[QA Agent<br/>Playwright + Evidence]
        E[CI Agent<br/>Process + Extract + Trace]
    end

    subgraph core[" CONFIDENCE ENGINE "]
        F[weights.yaml<br/>Priors + Likelihoods + Costs]
        G[Semi-naive Bayes<br/>P of cause given evidence]
        H[Min Expected Loss<br/>Select Action]
    end

    subgraph outputs[" OUTPUTS "]
        I[Decisions + SQLite]
        J[Evaluation Reports]
    end

    K[React Web UI]
    L[Groq LLM]

    A --> D
    B --> E
    C --> I

    D --> F
    E --> F

    F --> G
    G --> H
    H --> I
    H --> J

    K -.->|View/Control| D
    K -.->|View/Control| E
    K -.->|View| I
    K -.->|View| J

    L -.->|Relocate| D
    L -.->|Extract Facts| E

    style core fill:#c8e6c9,stroke:#2e7d32,stroke-width:3px
    style agents fill:#e1bee7,stroke:#7b1fa2,stroke-width:2px
    style inputs fill:#bbdefb,stroke:#1976d2,stroke-width:2px
    style outputs fill:#ffe0b2,stroke:#f57c00,stroke-width:2px
    style K fill:#f8bbd0,stroke:#c2185b,stroke-width:2px
    style L fill:#eeeeee,stroke:#616161,stroke-width:2px
```

## Project status

| Area | Current scope |
|---|---|
| QA (`qa`) | Runs TodoMVC flows in headless Chromium, collects post-action evidence, fits tables (`qa_fit.py`), and suggests a selector patch (`heal`) without auto-applying it. |
| CI (`ci`) | Triages saved fixture/corpus runs (`206` cases, `186` scored) and live GitHub Actions run URLs (`GITHUB_TOKEN`), masking secrets and tracing commits. Weights remain preliminary pending FYP-2 corpus expansion. |
| Fix Verifier (`fix_gate`) | Judges patches written by external AI healers (`triagecore verify` / `/api/verify/run`) against live app runs and Playwright traces (`accept` / `reject` / `escalate`), evaluated on `126` real healer runs across dev and held-out splits. |
| Webhooks & Alerts | `POST /api/ci/webhook` verifies `X-Hub-Signature-256`, queues and triages failed `workflow_run` jobs in the background, and can deliver Slack Block Kit alerts (`TRIAGECORE_SLACK_WEBHOOK_URL`). PR comments and check runs are previewed only. |

See [brief](docs/brief.md), [plan](docs/plan.md), and [progress](docs/progress.md) for measurements and limitations.

## Quickstart

Requirements: Python 3.10+, Node.js 20.19+ or 22.12+, npm, and a Groq API key (`GROQ_API_KEY`) for
live selector relocation and CI fact extraction. Optional integrations in `.env`: `GITHUB_TOKEN`
(live CI run URLs), `GITHUB_WEBHOOK_SECRET` (signed webhooks), `TRIAGECORE_SLACK_WEBHOOK_URL`
(live Slack alerts). Set `TRIAGECORE_LLM_MODE=live|fallback|replay` to control recorded cache use.

```bash
cp .env.example .env      # configure GROQ_API_KEY and optional integrations
make setup                # venv, Python deps, Chromium, bench/healer runtime, frontend deps
make test                 # run the test suite
make api                  # terminal 1: API at http://localhost:8000
make ui                   # terminal 2: UI at http://localhost:5173
```

Or run the single-process demo build (`frontend/dist` served directly by FastAPI on `:8000` in
`fallback` mode) and verify all offline demo scenarios:

```bash
make demo                 # build UI + serve app on http://localhost:8000
make demo-check           # verify 8 offline demo checks in replay mode
```

Without `GROQ_API_KEY`, `replay` mode serves recorded LLM outputs and misses fail safe to `escalate`.

Useful checks: `make test-engine`, `make lint`, `make weights`, `make sensitivity`, and `make verify`.

## What you can try

- **Runs Inbox & 4-Zone Pipeline UI (`/`):** inspect triaged runs from the UI, CLI, or signed webhooks, view stage-by-stage inputs/outputs, inspect engine posteriors and expected losses, preview/send Slack alerts, and reveal ground truth after a decision.
- **QA Flow Triage (`/new` -> QA flow or `triagecore qa`):** run TodoMVC in Chromium with optional mutation operators and risk-tier overrides.
- **CI Triage (`/new` -> CI run or `triagecore ci`):** triage reviewed corpus cases, live GitHub Actions URLs, or replayed signed webhooks (`scripts/replay_webhook.py`).
- **Fix Verifier (`/new` -> Verify a fix or `triagecore verify`):** verify recorded AI healer patches and inspect the `Policy` loss tables and offline `Results` benchmarks.

## API

The API is available at `http://localhost:8000`; interactive OpenAPI docs are at `/docs`.

| Route | Purpose |
|---|---|
| `GET /health` | Service health, LLM mode, integration readiness, and cache counts |
| `GET /api/runs`, `GET /api/runs/{id}` | Unified runs inbox and full run details with stages and engine breakdown |
| `GET /api/qa/mutants`, `POST /api/qa/run` | List validated QA mutants and run a QA flow into a canonical `Run` |
| `GET /api/healer/runs`, `POST /api/verify/run` | List recorded AI healer fixes and verify one through `fix_gate` |
| `GET /api/ci/cases`, `POST /api/ci/run`, `POST /api/ci/triage` | List corpus cases, triage a corpus case, or fetch & triage a live GitHub Actions run URL |
| `POST /api/ci/webhook` | Verify `X-Hub-Signature-256` and background-triage a failed GitHub `workflow_run` |
| `GET /api/alerts/{id}`, `POST /api/alerts/{id}/send` | Fetch Slack/PR/check previews and deliver an alert to Slack |
| `GET /api/policy` | Read-only domain causes, actions, and risk-tier loss tables from `weights.yaml` |
| `GET /api/{qa,ci,verify}/benchmark/latest` | Latest offline benchmark reports |

The API has no active authentication. Keep it on localhost. Webhooks require a valid
`X-Hub-Signature-256` signature.

## Documentation

- [Architecture notes](.github/modernize/assessment/engines/facts/architecture-diagram.md) · [Project brief](docs/brief.md) · [Plan](docs/plan.md) · [Specification](docs/spec.md)
- [Engine contract](docs/contracts/engine_io.md) · [QA evidence](docs/contracts/raw_signals.md) · [CI evidence](docs/contracts/ci_signals.md) · [Architecture decisions](docs/adr/)
- [Contributing](docs/contributing.md) · [Troubleshooting](docs/troubleshooting.md) · [Project progress](docs/progress.md)

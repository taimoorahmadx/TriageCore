# Progress

Agent memory across sessions. Read `docs/HANDOVER.md` first, then this, in every session. Replace "Now" each session;
append to "Lessons" only when something cost time. History lives in git and `docs/log/`.

> **MVP push (owner decision, 2026-11-17).** The `TODO.md` task system is paused. Work from "Next
> steps" below, not from `TODO.md`. The defense date has moved and the time limit is lifted; the
> goal is a solid, working, defensible MVP. `TODO.md`, `docs/tasks*`, `docs/spec.md` and
> `docs/plan.md` are partly stale (see "Docs out of date"). The owner wants plain, brief answers
> and honest reality checks; commits must NOT carry `Co-Authored-By` lines (`.claude/settings.json`).

## What the product is (unchanged scope, `docs/brief.md`)
When a browser test or a CI run fails, TriageCore diagnoses why and decides whether it is safe to
handle automatically (heal / flag / rerun / auto-fix) or must go to a human (escalate), trading a
bug reaching production against a developer's wasted minutes. It suggests, never applies.

## Now (2026-12-02, branch `feature/mvp`)

**Git:** branch `feature/mvp`; push works over SSH with the owner's key (`git remote set-url
--push` already set). 2026-12-02 work (ANSI fix, CI extraction, relabel pre-fill) is NOT yet
committed (step A1 in `docs/fyp1_todo.md`).

**Product (works end to end, verified live):**
- `triagecore qa FLOW.yaml --url URL [--trace] [--json]` (`src/agents/flows.py`, `flow_runner.py`,
  `src/cli.py`): broken selector -> evidence -> engine -> heal (patch to the flow file, never applied)
  / flag / escalate (flow stops). Exit 0 passed, 1 fix suggested, 2 human, 3 could not run.
  Verified on todomvc.com (React, Vue, Svelte) and a stale-selector heal.
- `triagecore ci RUN_URL`: fetches a failed GitHub Actions run (`src/ci/github.py`), extracts facts,
  traces commits, decides. Needs `GITHUB_TOKEN`.
- API: `POST /api/qa/run-flow`, `GET /api/qa/flows`, `POST /api/ci/triage`,
  `GET /api/{qa,ci}/benchmark/latest`. Old scenario routes and UI screens untouched.

**Engine (ADR 007):** QA tables in `src/core/weights.yaml` are FITTED from the mutation benchmark
(add-one smoothing, uniform cause priors); hand-set values kept in `src/eval/baselines/`.
`likely_regression` is split into mechanisms (crash, silent, request, save); output still reports
contract causes. `background_noise` is uninformative by design. `confidence_score` = P(diagnosis),
old meaning = `action_confidence`. Relocation is scoped to the step's `container`. CI: bug
escalation comes from the loss table; `rerun` correct for `infra`. **CI probability tables are still
the provisional C9 (AI-proposed) ones.**

**QA evidence (`results/qa_benchmark/`, tracked in git):** 12 TodoMVC builds in `tests/apps/`, 15
mutation operators, labels fixed by operator, oracle validation. Dev (8 apps, leave-one-app-out,
358): 0/187 regressions masked. **Held-out (4 unseen apps + new combinations, frozen weights, 211):
0/116 masked (95% upper 3.2%); blind heal masked 110/116; low+medium tiers equal a careful hand rule;
high tier escalates 24 harmless renames (masking cost 100).** Honest framing: not more accurate than a
careful rule; its case is risk-aware decisions, exact traces, tables learned from data.

**CI evidence (`results/ci_benchmark/`, tracked in git):**
- All 206 corpus logs have cached LLM facts (`facts_cache.json`; extraction finished 2026-12-02,
  0 failures). The last case failed because the model copied raw ANSI colour codes into its JSON;
  `src/ci/facts.py` now parses with `strict=False` and strips ANSI from `error_excerpt`.
- **Preliminary `make ci-bench` (147 scored, 59 held out for relabel):** cause accuracy fitted 69%
  vs hand tables 44% vs LLM-kind-only 39%; harmful actions fitted 1/147, hand 4, LLM-only 7,
  rerun-all 135. The engine escalates 143/147: auto-fix needs exactly one attributed commit, which
  is rare. Per source fitted: bump 76%, lca 68%, mined 38% (n=13). Only 2 flaky cases are scored.
  Fitted CI tables were NOT written to `weights.yaml` (preliminary, confounded).
- Data problems found: (1) a collector bug saved only the runner header for 59 mined cases; their
  real logs (re-downloaded, `scripts/refetch_ci_logs.py`) show lint, pre-commit, Dependabot, PR-policy
  and test failures, so 58 `infra` labels look wrong. Labels NOT changed; review sheet
  `results/ci_relabel_review.csv`; held out until a human sets `label`, `label_source` and
  `label_reviewed_after_refetch: true`. (2) 13 of 66 BUMP logs contain no error. (3) Each cause comes
  from one source (bump=dependency, lca=bug, mined=infra/flaky), so accuracy may be optimistic.

## Next steps
**Work from `docs/fyp1_todo.md`** (approved 2026-12-02). Direction: keep QA/CI triage, add a
**verifier** for automated test fixes (ADR 008) plus an independent healer masking benchmark.

**State 2026-12-03 (branch `feature/mvp`, B5 pilot complete):**
- **Done:** A1–A2, B1–B5, C1–C2, C4, C5 prep (`src/eval/gate_fit.py`).
- **Sandbox/MCP fixes applied (`src/eval/healer_bench.py`, `bench/healer/playwright.config.ts`):**
  (1) set `PLAYWRIGHT_BROWSERS_PATH=~/.cache/ms-playwright` so overridden `XDG_CACHE_HOME` does not
  hide Chromium inside the sandbox; (2) drop `DISPLAY`/`WAYLAND_DISPLAY` so WSLg does not trigger
  headed `test_debug` against a missing `/tmp/.X11-unix`; (3) declare `chromium` project in
  `playwright.config.ts`; (4) sanitize `:` in healer output folder names for Windows/NTFS; (5) pin
  `small_model` in `bench/healer/opencode.openrouter-free.json` so opencode's title agent never calls
  a paid model.
- **B5 pilot results (`openrouter/nvidia/nemotron-3-ultra-550b-a55b:free`, 11 react runs = 6 stale + 5 regressions, $0.00 spent, 0 isolation breaches):**
  - Healer: **6/6 `correct_heal`** (`locator_only`), **3/5 `masked`** (`locator_only`, 95% CI 23%–88%),
    **1/5 `fixme_or_removed`** (`test_removed_or_skipped`), **1/5 `not_fixed`** (`wait_or_timeout`, 600s timeout).
  - Gate comparison on the same 11 patches (`results/healer_bench/report.json`):
    `accept_all` accepted 3/5 hidden bugs; `locator_only_rule` accepted 3/5 hidden bugs;
    **provisional `fix_gate` accepted 0/5 hidden bugs (95% upper 43.4%) and 5/6 genuine heals** (5 accept, 3 reject, 3 escalate).
  - Measured cost/run: avg 49.3k fresh input, 121.2k cache read, 1.4k output, 15.8 steps (~30–39 OpenRouter
    free requests/run), 328s/run (~3.2 min/run wall clock with `--workers 2`). On 1,000 free req/day,
    this gives ~25–33 mutants/day (~50–65 mutants in 2 days, or full 436 mutants in ~14–17 days free).

- **Budget safeguards** (`src/eval/healer_bench.py`, `src/eval/rate_proxy.py`, `tests/test_rate_proxy.py`).
  **Owner rule: free models only; the $10 credit must never be spent** (it unlocks 1000 free req/day).
  - paid OpenRouter models are refused unless `--allow-paid`
  - `--max-steps` (default 40) caps model calls per run
  - a local proxy (`--rate-limit N`) caps requests per minute and counts them
  - a run stops on daily or credit limit messages, and before each mutant if fewer than 60 free
    requests remain today
- An earlier invalid pilot (healer tools could not find Chromium) is kept locally as
  `runs_invalid_2026-12-03_browser_bug.jsonl`; it is not part of the results.

**Current agent step:** B6 (owner go/no-go on model + B7 sample size) and C3 (owner approval of `fix_gate` losses). Parallel unblocked agent work: F1 (`--mutate` demo mode), D1 (self-host 2 real apps), E3 (balanced CI test set). E1 (human CI relabel) remains with Shazil.

## Decisions pending (owner)
- QA masking cost on high-risk steps: keep 100 (always ask a human) or 50 (heals those renames,
  still 0 masked on dev data). Costs are policy; never change without the owner.
- Who labels CI data (relabel of 59 + the balanced test set), and the label for lint/policy failures.
- Groq capacity: a paid Dev tier, or a key from a DIFFERENT Groq account (see Lessons).
- Docker image: confirm yes.
- Free model provider for the healer benchmark (B1), full-run go/no-go (B6), `fix_gate` loss
  costs (C3): see `docs/fyp1_todo.md`.

## Docs out of date (fix during cleanup, add `docs/log/changes.md` rows)
QA weights fitted (brief/plan said hand-elicited, no QA fitting) · FR-E8 shared-engine claim dropped
for CI · FR-Q3 container scope · FR-Q7 patch targets the flow file · FR-C2 now `focus_log` (2,600-token
budget, timestamps stripped) · NFR-2/3 measured (p95 8.6 s, 15 ms) · C12 blocked by label quality, not
only flaky count · D1 Docker/VM changed · live CI by run URL pulled forward (no GitHub App, no PRs).

## Blockers / questions for the team (carried over)
- Team rewrite of `docs/spec.md` and `docs/plan.md` in members' own words; `docs/disclosure.md` §2 rows.
- Evidence of the CI owner's contribution for the viva without misrepresenting authorship.

## Lessons (gotchas that cost time)
- Groq free tier per ORGANIZATION (not per key): 1,000 requests/day, 8,000 tokens/min,
  **200,000 tokens/day** (TPD; not in response headers, only in the 429 body). `GROQ_API_KEY_2` in
  `.env` belongs to the same organization, so it shares the daily limit and does not help. To use
  another key for one command: `set -a; . ./.env; set +a; GROQ_API_KEY="$OTHER_KEY" make ci-extract`
  (an exported variable wins over `.env`). One CI extraction is ~5k tokens (~40 cases/day).
  Never drain the key the day before a live demo. gpt-oss "reasoning" tokens count.
- Batch jobs: set `GROQ_MAX_WAIT_SECONDS=600+` (make targets do) or per-minute limits become fake
  failures. Do not run two Groq-heavy jobs plus manual CLI tests at once.
- `pkill -f PATTERN` also kills the shell running it; use `pkill -f "[x]yz"` and never put the
  pattern text elsewhere in the same command.
- CI logs are ~2.5 chars/token (not 4): budget accordingly or Groq returns 413.
- GitHub log zip: full job log is top-level `N_<job>.txt`; `<job>/system.txt` is boilerplate.
- Renaming a class breaks apps that delegate handlers by class (jQuery, Backbone, ES5/ES6 TodoMVC);
  the oracle validation catches it. Renames must also copy the CSS rules (done in the mutation JS).
- Playwright was upgraded by `pip install -e .`; run `.venv/bin/python -m playwright install chromium`.
- Chromium logs "Failed to load resource" for every failed request; excluded from `console_errors`.
- Tailwind v4: `frontend/src/index.css` must keep `@config "../tailwind.config.js";`.
- Pages in `tests/dummy/` are duplicated in `frontend/public/`; edit both and `diff`.
- Port 8000 busy: `fuser -k 8000/tcp`. Playwright sync API needs plain `def` FastAPI handlers.
- Without `GROQ_API_KEY`, every renamed step escalates (fail-safe), which is expected.

# Progress

Agent memory across sessions. Read this first in every session. Replace "Now" each session;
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

## Now (2026-12-01, branch `feature/mvp`)

**Git:** all work pushed to `origin/feature/mvp`; each commit tested on its own.
Push works over SSH with the owner's key (`git remote set-url --push` already set).
All work is committed and pushed; CI benchmark data in `results/ci_benchmark/` is tracked.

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
- 198 of 206 corpus logs have cached LLM facts (`facts_cache.json`). 8 still need Groq:
  lca-googleapis-google-cloud-python-126, lca-skypilot-org-skypilot-37, nodejs-node-40347066441
  (one of only 3 flaky cases), numpy-numpy-40340589471, pallets-flask-37633292268,
  pytest-dev-pytest-40274394734, pytest-dev-pytest-40300247079, vercel-next.js-40337346383
  (the last 4 are awaiting relabel anyway).
- **Preliminary `make ci-bench` (143 scored, 59 held out for relabel, 8 not extracted):**
  cause accuracy fitted 71% vs hand tables 45% vs LLM-kind-only 39%; harmful actions fitted 1/143,
  hand 4, LLM-only 7, rerun-all 133. The engine escalates 139/143: auto-fix needs exactly one
  attributed commit, which is rare. Per source fitted: bump 76%, lca 70%, mined 45% (n=11).
  Fitted CI tables were NOT written to `weights.yaml` (preliminary, confounded).
- Data problems found: (1) a collector bug saved only the runner header for 59 mined cases; their
  real logs (re-downloaded, `scripts/refetch_ci_logs.py`) show lint, pre-commit, Dependabot, PR-policy
  and test failures, so 58 `infra` labels look wrong. Labels NOT changed; review sheet
  `results/ci_relabel_review.csv`; held out until a human sets `label`, `label_source` and
  `label_reviewed_after_refetch: true`. (2) 13 of 66 BUMP logs contain no error. (3) Each cause comes
  from one source (bump=dependency, lca=bug, mined=infra/flaky), so accuracy may be optimistic.

## Next steps (in order)
1. (done 2026-12-01: CI fixes committed, `results/ci_benchmark/` tracked)
2. Finish CI extraction: `make ci-extract` (8 cases, ~40k tokens; needs a Groq key with daily quota,
   see Lessons), then `make ci-extract` must report 0 failures, then `make ci-bench`.
3. Fix the CI confound (plan agreed with the owner): (a) human relabel of the 59 cases (suggested
   label for lint/format/PR-policy failures: `bug`; natural task for the CI owner, Shazil); (b) mine a
   fresh, balanced test set (~10 per cause, repos not in the corpus, objective labelling rules:
   rerun-passed-on-same-SHA = flaky, fix touches only manifests = dependency, code fix = bug,
   runner/network/quota = infra; a human confirms every label before running); (c) fit on BUMP/LCA/
   mined, freeze, evaluate once on the balanced set; only then consider writing fitted CI tables.
4. Demo mode: `triagecore qa ... --mutate STEP:OPERATOR` (clearly labelled demo tool). Script the six
   demo cases: heal; masked bug caught; flaky flagged; same evidence escalated on a high-risk step;
   LLM down -> escalate; real CI run triaged.
5. Breadth of testing (freeze first, run once, report whatever comes out): flows written before
   running for 2-3 non-todo sites (e.g. saucedemo.com, the-internet.herokuapp.com, a RealWorld
   frontend) with the same operators; a few cases of real breakage from open-source git history
   (real selector renames, real bugs), labelled by a human before running.
6. Frontend (when the owner asks): landing page, Try QA (URL + flow), Try CI (run URL), Results,
   Decision history; replaces the old 22-step scenario screens.
7. Cleanup (when the owner asks): remove `frontend/src/legacy/`, `archive/poc/` + legacy routes,
   `.agents/tasks/` audits, `docs/tasks/`, `docs/research/`; merge brief/plan/spec/project-guide into
   README + architecture + `docs/evaluation.md`; fix spec statuses; add `docs/log/changes.md` rows.
8. Serving: `make demo` (API + built UI on one port) and a Docker image (owner leaning yes; ~half
   day incl. API token, FR-A3). VM only if the supervisor requires "remote machine".
9. Freeze: `make verify`, rerun every report, rehearse the demo, honest claims sheet for the viva.

## Decisions pending (owner)
- QA masking cost on high-risk steps: keep 100 (always ask a human) or 50 (heals those renames,
  still 0 masked on dev data). Costs are policy; never change without the owner.
- Who labels CI data (relabel of 59 + the balanced test set), and the label for lint/policy failures.
- Groq capacity: a paid Dev tier, or a key from a DIFFERENT Groq account (see Lessons).
- Docker image: confirm yes.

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

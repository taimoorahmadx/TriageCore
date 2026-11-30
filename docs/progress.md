# Progress

Agent memory across sessions. Read this first in every session. Replace "Now" each session;
append to "Lessons" only when something cost time. History lives in git and `docs/log/`.

> **2026-11-17 MVP push.** The project owner paused the `TODO.md` task system for a 4-day push to
> a usable MVP before the FYP-1 defense (~2026-11-23; last ~3 days are testing and rehearsal only).
> Work from "Next steps" below, not from `TODO.md`, until the owner says otherwise.
> `TODO.md`, `docs/tasks*`, `docs/spec.md` and `docs/plan.md` are partly stale (see "Docs out of date").

## Now (2026-11-17, branch `feature/mvp`, nothing committed)

**Product (works end to end, verified live):**
- `triagecore qa FLOW.yaml --url URL [--trace] [--json]`: runs a user's flow (`src/agents/flows.py`,
  `src/agents/flow_runner.py`); broken selector -> evidence -> engine -> heal (suggested patch to the
  flow file, never applied) / flag / escalate (flow stops). Exit 0 passed, 1 fix suggested, 2 human.
  Verified on todomvc.com (React, Vue, Svelte) and a stale-selector heal.
- `triagecore ci RUN_URL`: fetches a failed GitHub Actions run (`src/ci/github.py`), extracts facts,
  traces commits, decides. Verified on a real pydantic run. Needs `GITHUB_TOKEN`.
- API: `POST /api/qa/run-flow`, `GET /api/qa/flows`, `POST /api/ci/triage`,
  `GET /api/{qa,ci}/benchmark/latest`. Old scenario routes and UI screens untouched.

**Engine (core changes, ADR 007):**
- QA tables in `src/core/weights.yaml` are FITTED from a mutation benchmark (add-one smoothing,
  uniform cause priors); hand-set values kept in `src/eval/baselines/hand_weights_2026-11-16.yaml`.
- `likely_regression` is split into mechanisms (crash, silent, request, save) via `mechanisms:`;
  output still reports contract causes. `background_noise` (console errors + third-party request
  failures) is uninformative by design. First-party failed requests = runtime failure.
- `confidence_score` = 100 x P(diagnosis); old meaning moved to `action_confidence`.
- Relocated selectors are matched inside the step's `container` (author's scope), so per-row
  controls are not ambiguous; page-wide duplicates still block heal.
- CI: bug escalation moved from engine code into the loss table; `rerun` correct for `infra`
  (owner approval 2026-11-02, now applied). CI probability tables still the provisional C9 ones.

**Benchmark (`src/eval/mutants.py`, `qa_benchmark.py`, `qa_fit.py`; data in `results/qa_benchmark/`):**
- Flow `tests/flows/todomvc.yaml` on 12 TodoMVC builds in `tests/apps/` (MIT). Dev: vanilla, react,
  vue, preact, svelte, angular, jquery, backbone. Held-out (`split: test`): es6, es5, knockout, mithril.
- 10 dev operators + 5 held-out combinations; labels fixed by operator; oracle validation excludes
  misbehaving mutants (jQuery/Backbone/ES5/ES6 bind handlers by class, so harmless renames are invalid
  there; "complete_all" fails unmutated on svelte and the held-out apps).
- Dev (leave-one-app-out, 358): fitted engine 0/187 masked, 90% acceptable; all 36 errors are
  harmless renames escalated on high-risk steps (masking cost 100). `strict_rule` 99%.
- **Held-out, frozen weights (211 scored, 5 excluded for Groq 429): 0/116 regressions masked
  (95% upper 3.2%); low+medium tiers 101/104 = strict rule (3 misses = empty LLM reply ->
  escalate); high tier escalates 24 harmless renames. Blind heal masked 110/116.**
  Report: `results/qa_benchmark/report_test.json`. Honest framing: the engine is no more accurate
  than a careful hand rule here; its case is risk-aware decisions, exact traces, learned tables.

**CI data (important):**
- Collector bug (fixed in `src/ci/github.py`): saved only `<job>/system.txt` (runner header) instead
  of the full job log. 59 cases (58 `infra`, 1 `flaky`) re-downloaded by `scripts/refetch_ci_logs.py`;
  their real failures are lint, pre-commit, Dependabot, PR-policy and test failures, so the `infra`
  labels are wrong. Labels NOT changed. Review sheet: `results/ci_relabel_review.csv`. These cases
  are excluded from CI scoring until a human sets `label`, `label_source` and
  `label_reviewed_after_refetch: true` in each `case.yaml`.
- 13 of 66 BUMP `dependency` logs contain no error at all (extraction correctly returns null).
- Each cause comes from one source dataset (bump=dependency, lca=bug, mined=infra/flaky): CI
  accuracy will be optimistic; `ci_benchmark.py` reports per source and groups folds by repository.
- Dependency list in `src/ci/tracing.py` now covers Maven/Gradle/Cargo/Ruby/yarn/etc. (all 66
  dependency cases were previously "unchanged").

**Running when this was written:** `ci_benchmark extract` (31/206, 7 Groq failures). If it is not
running, just rerun `make ci-extract`: successes are cached in `results/ci_benchmark/facts_cache.json`,
only failures and missing cases call Groq. Then `make ci-bench`.

## Next steps (in order)
1. Finish CI: `make ci-extract` until 0 extraction failures, then `make ci-bench`. Only write fitted
   CI tables into `weights.yaml` if they beat the provisional ones on the repo-grouped split; state
   the source caveat. Rerun after the human relabel.
2. Demo mode: `triagecore qa ... --mutate STEP:OPERATOR` (clearly a demo tool) so the panel sees the
   same broken selector heal vs escalate live. Script the 6 demo cases: heal; masked bug caught;
   flaky flagged; same evidence escalated on a high-risk step; LLM down -> escalate; real CI run.
3. Unseen-site evaluation (freeze first, run once, report whatever comes out): flows written before
   running for 2-3 non-todo sites (test-practice sites or a RealWorld frontend), same operators;
   ~20 never-seen CI runs labelled by a human before running. Real git-history breakage = stretch/FYP-2.
4. Frontend (owner will ask): landing page, Try QA (URL + flow), Try CI (run URL), Results, Decisions.
5. Cleanup (owner will ask): remove `frontend/src/legacy/`, `archive/poc/` + legacy routes,
   `.agents/tasks/` audits, `docs/tasks/`, `docs/research/`; merge brief/plan/spec/project-guide into
   README + architecture + `docs/evaluation.md`; add `docs/log/changes.md` rows (below).
6. Serving: `make demo` (API + built UI, one port). Docker image if the owner wants it (~half day
   incl. API token, FR-A3); VM only if the supervisor requires "remote machine".
7. Freeze: `make verify`, rerun reports, rehearsal, claims sheet for the viva.

## Decisions pending (owner)
- QA masking cost on high-risk steps: keep 100 (always ask a human) or 50 (heals those renames,
  still 0 masked on dev data). Costs are policy; do not change without the owner.
- Who relabels the 59 CI cases, and the label for lint/format/PR-policy failures (suggested: `bug`).
- Docker image yes/no (owner's "no" may have meant no VM).

## Docs out of date (fix during cleanup, add `docs/log/changes.md` rows)
QA weights fitted (brief/plan said hand-elicited, no QA fitting) · FR-E8 shared engine claim dropped
for CI · FR-Q3 container scope · FR-Q7 patch targets the flow file · FR-C2 now `focus_log` (2,600-token
budget, timestamps stripped) · NFR-2/3 measured (p95 8.6 s, 15 ms) · C12 blocked by label quality, not
only flaky count · D1 Docker/VM changed · live CI by run URL pulled forward (no GitHub App, no PRs).

## Blockers / questions for the team (carried over)
- Team rewrite of `docs/spec.md` and `docs/plan.md` in members' own words; `docs/disclosure.md` §2 rows.
- Evidence of the CI owner's contribution for the viva without misrepresenting authorship.

## Lessons (gotchas that cost time)
- `pkill -f PATTERN` also kills the shell running it; use `pkill -f "[x]yz"` and never put the
  pattern text elsewhere in the same command.
- Groq free tier: 1,000 requests/day, 8,000 tokens/min, and gpt-oss "reasoning" tokens count.
  Batch jobs: set `GROQ_MAX_WAIT_SECONDS=600+` (make targets do) or rate limits become fake
  failures. Do not run two Groq-heavy jobs plus manual CLI tests at once.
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

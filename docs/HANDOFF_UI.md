# Handoff: UI and demo line of work (branch `feature/ui`)

Read this first, then `docs/contracts/api_ui.md` (the frozen contract: the source of truth).
Do not reread the rest of `docs/` unless a task needs it.

## Who and what
- **Abdul (owner):** new frontend, demo script, slides. Branch `feature/ui`; touch `frontend/` only, plus
  this file and AGENTS.md's frontend rules.
- **Shazil:** backend tasks S1–S13 on `feature/backend`, including the report sections on CI, healer and gate.
- **Deadline:** report and slides due Wednesday 23:59. Checkpoints C1–C5 are in contract section 7.

## Decisions already made (do not reopen)
- **Rebuild the frontend from scratch** in `frontend/`:
  - React, TypeScript, Vite, Tailwind and shadcn/ui.
  - Delete the old UI entirely.
  - Keep the npm scripts `dev`, `build` and `lint`, so `make ui` and `make verify` work.
  - Drop the AGENTS.md `@config` rule.
- **UX:** follow DevOps conventions (ReportPortal launches, Currents, Datadog CI). Target users are DevOps engineers.
- **Screens** (contract section 6):
  - Runs inbox
  - Run detail: pipeline view grouped by the four zones of the proposal diagram, engine panel, diff,
    reveal ground truth, Slack alert preview and send
  - New run (QA mutant, CI, Verify a fix)
  - Results
  - Policy
  - Health status strip
- **Data:**
  - Build against hand mocks typed from contract section 3 (`frontend/src/api/types.ts`,
    `frontend/src/mocks/*.json`).
  - Switch to the real API at checkpoint C2. The API is on :8000; the Vite proxy forwards `/api` and `/health`.
- **Honesty:**
  - Show `live`/`recorded` badges on LLM stages.
  - Keep ground truth hidden until the user reveals it.
  - No invented numbers: the UI shows only API data.
- **Report and slides:** the slide 7 diagram differs from what was built (SQLite, no Redis, expected
  loss instead of an 85% threshold, suggested rather than applied patches, PR drafting in FYP-2). Use
  the "as proposed vs as built" table in contract section 1.

## Owner preferences
- Plain, brief answers.
- Commits never carry Claude or Co-Authored-By attributions.
- Commit or push only when asked.

## Status (update this section at the end of every session)
- [x] Contract frozen and pushed (`7fa4234`); branch `feature/ui` created from `feature/mvp`.
- [x] C1 (2026-12-05, not committed yet): scaffold, types, mocks, shell layout.
  - Old UI deleted. New `frontend/` uses Vite 8, React 19, TS 7, Tailwind 4, shadcn (Radix base, Nova
    preset, Geist fonts), react-router 8 and TanStack Query.
  - `src/api/types.ts` mirrors contract section 3. `src/api/client.ts` switches on `VITE_API_MODE`:
    `mock` (default) serves `src/mocks/*.json`, `live` uses the Vite proxy to :8000.
  - Mocks are hand-made and illustrative (`src/mocks/README.md`). The sidebar footer shows "Mock data"
    while they are in use.
  - Shell: collapsible sidebar (Runs, New run · Results, Policy), breadcrumbs, a `/health` strip
    (inline on wide screens, a hover summary on narrow ones, red "API unreachable" when down), and a
    light/dark toggle. Screens are placeholders.
  - next-themes was replaced with a small client-side provider (React 19 logged an error for its script tag).
  - AGENTS.md: the `@config` and `frontend/public` copy rules were replaced with the new frontend rules.
  - `npm run lint` and `npm run build` pass; no console errors in Chromium.
- [x] C2 UI (2026-12-06, not committed yet): Runs, Run detail and New run on the real API. Branch merge pending.
  - Built and tested against `origin/feature/backend` (`e55f240`), run from a temporary worktree in replay
    mode. All 7 cases in `docs/demo_cases.md` gave their listed action through the API.
  - `live` is now the default API mode. `VITE_API_MODE=mock` serves Shazil's saved responses (copied
    unchanged from his branch, replacing the C1 hand mocks).
  - `types.ts` follows his contract change (`EngineDetails.fit: number`) and accepts `null` for optional fields.
  - **Runs:** TanStack Table v9. Source and outcome filters and search are kept in the URL. The list polls
    every 4 s, with a toast when a webhook run arrives. Rows open with a click or with arrow keys and Enter.
  - **Run detail:** a step list (F jumps to the first triaged step), a decision summary, and tabs for
    Pipeline (the four slide-7 zones, numbered in execution order, animated on a fresh run), Engine,
    Patch and Reasoning trace. Also: a ground-truth reveal, an alert drawer (Slack Block Kit preview,
    PR comment and check-run previews, Send to Slack with a confirm step) and a raw JSON view.
  - **New run:** QA (app, mutant picker with demo cases first, risk override), CI (corpus case or live
    URL) and Verify (healer fix picker, the diff shown before the run, risk tier). Opens the finished run.
    Mutant labels (e.g. "Selector renamed (app works)") are hidden because they give away the expected
    cause; the picker shows only step and operator.
  - Lint shows no findings; type-check and build pass; the click-through in Chromium logs no console
    errors in live or mock mode.
- [ ] C2 merge: merge `feature/ui` and `feature/backend` into `feature/mvp` (owner's git step).
- [ ] C3: Results and Policy; screenshots for the slides
- [ ] C4: report and slides final; demo dry run
- [ ] C5: submit

**Next step:** C1 and C2 are committed and pushed on `feature/ui`. Merge both branches into `feature/mvp`.
The untracked `results/healer_bench/opencode:openrouter_…:free/runs_invalid_2026-12-03_browser_bug.jsonl`
stays local on purpose: `docs/progress.md` says it is not part of the results, and its folder name
contains colons, which Windows cannot check out.
`frontend/src/mocks/` is identical on both branches, so the merge has no conflicts there. Then C3:
Results (endpoint 15) and Policy (endpoint 13; `usePolicy` already exists).
Open items for Shazil:
- `.env` needs `GITHUB_WEBHOOK_SECRET` for the webhook replay scene (`/health` reports it missing).
- Verify needs `bench/healer/node_modules` (`npm install` in `bench/healer`). Without it, every verify
  run escalates because the stage that re-runs the test fails; `make setup` should cover it.
Older docs still name the deleted UI files (`docs/spec.md`, `docs/troubleshooting.md`, `docs/progress.md`,
and old task files); fix those at C4 or leave them as history.

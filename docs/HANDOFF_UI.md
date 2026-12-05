# Handoff: UI and demo line of work (branch `feature/ui`)

Read this first, then `docs/contracts/api_ui.md` (the frozen contract: the source of truth) and
`frontend/README.md`. Do not reread the rest of `docs/` unless a task needs it.

## Who and what
- **Abdul (owner):** new frontend, demo script, slides. Branch `feature/ui`; touch `frontend/` only, plus
  this file and AGENTS.md's frontend rules.
- **Shazil:** backend tasks S1–S13 on `feature/backend`. As of 2026-12-06 they are done (commit `e55f240`),
  including the report sections. He is waiting for this branch so both can run the final functionality test.
- **Deadline:** report and slides due Wednesday 23:59. Checkpoints C1–C5 are in contract section 7.

## Decisions already made (do not reopen)
- **Frontend rebuilt from scratch** in `frontend/`: React, TypeScript, Vite, Tailwind, shadcn/ui. The old UI
  is gone. The npm scripts `dev`, `build` and `lint` stay so `make ui` and `make verify` work.
- **Screens** (contract section 6): Runs inbox, Run detail, New run, Results, Policy, health status strip.
- **Data:** the UI calls the real API by default (Vite proxies `/api` and `/health` to :8000).
  `VITE_API_MODE=mock` serves the responses Shazil saved from real runs (`frontend/src/mocks/`).
- **Honesty:**
  - Show `live`/`recorded` badges on LLM stages.
  - Keep ground truth hidden until the user reveals it, and keep mutant labels out of the UI.
  - No invented numbers: the UI shows only API data and never writes its own explanation of a decision.
- **Report and slides:** the slide 7 diagram differs from what was built. Use the "as proposed vs as
  built" table in contract section 1.

## Owner preferences and design rules
- Plain, brief answers.
- Commits never carry Claude or Co-Authored-By attributions. Commit or push only when asked.
- When asked to commit: Conventional Commits, one logical change per commit, each commit building on its own.
- **No generic "AI-made" look.** Use existing components (shadcn first, then established libraries) and
  DevOps-tool conventions (GitHub Actions, Buildkite, Datadog CI, ReportPortal, Currents, Linear). That
  means: no gradients, no glow, no sparkle icons, no marketing copy, no invented summaries. Use neutral
  colour, with colour only for status (`frontend/src/lib/labels.ts`), dense tables, mono type for IDs and
  keys, and progressive disclosure.
- Target users are DevOps, QA and CI engineers; the demo runs on a projector for a panel.

## Status (update this section at the end of every session)
- [x] Contract frozen (`7fa4234`).
- [x] **C1** scaffold, types, shell. **C2** Runs, Run detail, New run on the real API. Committed and
  pushed on `origin/feature/ui` (`abfc104`..`dcfb64c`); every commit builds on its own.
  - **Runs** (`src/pages/runs/`): TanStack Table v9.
    - Source and outcome filters and search are kept in the URL.
    - The list polls every 4 s and shows a toast when a webhook run arrives.
    - Rows open by click, or by arrow keys and Enter.
  - **Run detail** (`src/pages/run/`):
    - Step list; **F** jumps to the first triaged step.
    - Decision summary (action, diagnosis, both confidences, the backend's one-line summary).
    - Tabs:
      - **Pipeline:** the four slide-7 zones, stages numbered in execution order, animated only when
        the run was just started (`location.state.fresh`).
      - **Engine:** posterior bars, expected loss with blocked actions and break-even values, and an
        evidence table of ln P per mechanism.
      - **Patch:** `@git-diff-view/react`.
      - **Reasoning trace:** verbatim, with a copy button.
    - "Reveal ground truth" button.
    - Alert drawer: Slack Block Kit preview, PR comment and check-run previews, "Send to Slack"
      with a confirm step.
    - Raw JSON dialog. **It shows ground truth and labels, so don't open it in the demo before the reveal.**
  - **New run** (`src/pages/new-run/`):
    - QA: app, then a mutant picker (step and operator only), then an optional risk override.
    - CI: a corpus case or a live run URL.
    - Verify: a recorded healer fix (its diff is shown before running) and a risk tier.
    - Demo cases from `docs/demo_cases.md` are listed first (`src/lib/demo-cases.ts`).
    - On success the form opens the finished run.
  - Checks: `npm run lint` shows no findings; `npx tsc -b` and `npm run build` pass; a scripted Chromium
    click-through logged no console errors in live or mock mode.
  - All 7 demo cases gave their listed action through the API (heal, escalate, high-risk escalate,
    auto-fix, escalate, reject, accept).
- [ ] **C2 merge (owner):** merge `feature/ui` and `origin/feature/backend` into `feature/mvp`.
  `frontend/src/mocks/` is identical on both branches, so there are no conflicts there.
  ```bash
  git switch feature/mvp && git pull
  git merge --no-ff feature/ui
  git merge --no-ff origin/feature/backend
  ```
- [x] **C3:** Results and Policy pages; screenshots for the slides (2026-12-06, not committed yet).
  - **Policy** (`src/pages/policy/`): one tab per domain with its weights status badge, a cause → fixing
    action table, a loss grid (action × true cause) with a risk-tier switch, the unknown-pattern floor,
    and a source footer. Read-only.
  - **Results** (`src/pages/benchmarks/`, route `/results`): an "offline benchmarks" banner, then QA, CI
    and healer sections. Each has stat tiles for the policy in use (`fitted` for QA and CI, `triagecore`
    for the gate), a Recharts bar chart (`ui/chart.tsx`), a table of every policy with 95% Wilson
    intervals, and for CI a confusion matrix you can switch between policies. The healer section has
    healer and split switches (default: nemotron, held-out test split). It ends on the demo line:
    8/28 bugs hidden by the healer, 0/28 accepted by the gate.
    - Report shapes are typed in `report-types.ts` (endpoint 15 is `BenchmarkReport` in the contract).
    - The only arithmetic in the page is k / n next to the report's own count.
  - Mock mode: `src/mocks/benchmark_{qa,ci,verify}.json` were saved from the live endpoints.
  - Checks:
    - `npm run lint` shows no findings; `npx tsc -b` and `npm run build` pass.
    - Headless Chromium, live and mock mode: no console errors.
    - All 7 demo cases gave their listed action again through `origin/feature/backend` (`e55f240`).
  - Slide screenshots (1440 px, light) are outside the repo in `/home/a/Projects/university/slides-screenshots/`.
    They show `llm: replay` in the health strip; retake them in `fallback` mode if that matters.
- [ ] **C4:** report and slides final; demo dry run.
- [ ] **C5:** submit.

## C3 plan (done; kept for reference)
1. **Policy** (`src/pages/pages.tsx` placeholder → its own page; endpoint 13; `usePolicy()` already
   exists in `src/api/queries.ts`).
   - One tab per domain, with a status badge ("fitted (ADR 007)" and so on).
   - Causes, and which action fixes which cause.
   - Loss grid of actions × causes, per risk tier.
   - The unknown-pattern floor; a footer "Source: weights.yaml".
   - Read-only.
2. **Results** (endpoint 15: `GET /api/{qa,ci,verify}/benchmark/latest`; report JSON, shape differs per
   benchmark, typed as `BenchmarkReport`).
   - Check the real shapes first (`curl` each endpoint, or read `results/*/report.json`).
   - A banner saying these are offline benchmarks, not inbox runs.
   - Per section: stat tiles, a confusion table, and a small shadcn chart (`npx shadcn add chart`;
     Recharts). Every number comes from the report.
   - The healer section ends on the demo line (held-out bugs hidden by the healer vs accepted by the gate).
3. Slide screenshots (light theme, 1440 px) of Runs, Run detail (Pipeline and Engine tabs), New run →
   Verify with the diff, Results.

## How to run and test
- **Backend:** after the merge, `make api` (port busy: `fuser -k 8000/tcp`). For the demo,
  `TRIAGECORE_LLM_MODE=fallback`; for offline testing, `replay`.
- **Testing against Shazil's branch before the merge:**
  ```bash
  git worktree add --detach /tmp/... origin/feature/backend
  ```
  - Symlink `.env` and `bench/healer/node_modules` from the main checkout.
  - Run `TRIAGECORE_LLM_MODE=replay .venv/bin/python -m uvicorn src.api.app:app --port 8000` from the worktree.
  - Remove the worktree when done. Its SQLite database is separate, so the inbox starts empty: POST the
    demo cases to fill it.
- **UI:** `make ui` (or `cd frontend && npm run dev`) on :5173; `VITE_API_MODE=mock npm run dev` for no backend.
- **Visual checks:** use Playwright from `.venv` (headless Chromium). Screenshot and watch console
  errors. Wait for `tbody tr[tabindex]`, not `tbody tr`: the loading skeleton rows also match `tbody tr`.

## Gotchas
- **Never name a frontend folder `results`.** The root `.gitignore` has `results/*`, and Tailwind's
  automatic source scan then skips that folder, so classes used only there are never generated. Git
  itself is unaffected. That is why the Results page lives in `src/pages/benchmarks/`.
- **Recharts:** bars use `isAnimationActive={false}`, so screenshots don't catch a half-drawn chart.
- **TanStack Table is v9**: `useTable({ features: tableFeatures({...}), ... })`, `rowSortingFeature`,
  `createSortedRowModel()`, `sortFn_*`, `row.getAllCells()`. The v8 API (`useReactTable`, `getCoreRowModel`) does not exist.
- **shadcn:** Radix base (`-b radix`; the CLI default is now Base UI), Nova preset. `src/components/ui/`
  is generated and lint-ignored.
  - Exception: `ui/sonner.tsx` imports our `theme-provider` (next-themes was removed because its script
    tag errors under React 19).
  - `cn` comes from shadcn's own `cn` package.
- **Variant overrides:** a variant in a shadcn class (e.g. `data-vertical:self-stretch`) beats a plain
  class; override with the same variant.
- **Landmarks:** `SidebarInset` already renders `<main>`; don't nest another.
- **Lazy pages:** Run detail and New run are `React.lazy` with a `Suspense` in the layout. Route-level
  `lazy` caused a react-router HydrateFallback warning.
- **Backend data quirks:**
  - Optional fields come back as `null`.
  - QA evidence `contributions` are keyed by *mechanism* (`regression_crash`…) while `posterior` is
    keyed by *cause*.
  - `not_run` steps carry `recommended_action: "escalate"`, so count escalations only on `triaged`/`error`.
  - Most `duration_ms` are `null`. `action_confidence` can be `null`.
- **Slack:** the backend reads `TRIAGECORE_SLACK_WEBHOOK_URL` (renamed in `.env` on 2026-12-06). Sending
  posts to the real channel; it hasn't been clicked yet, so the owner should try it once.

## Open items
- **Owner:** add `GITHUB_WEBHOOK_SECRET` to `.env` (any random value, e.g. `openssl rand -hex 32`; it must
  match a real GitHub webhook's secret if one is set up). `/health` reports it missing, and the webhook
  replay scene needs it.
- **Shazil:** verify runs need `npm install` in `bench/healer`. Without it the stage that re-runs the test
  fails and every verify run escalates; `make setup` should cover it.
- **Untracked file that stays local:**
  `results/healer_bench/opencode:openrouter_…:free/runs_invalid_2026-12-03_browser_bug.jsonl`.
  `docs/progress.md` says it is not part of the results, and its folder name has colons, which Windows
  can't check out.
- **Stale docs:** `docs/spec.md`, `docs/troubleshooting.md`, `docs/progress.md` and old task files still
  name the deleted UI files; fix at C4 or leave them as history.

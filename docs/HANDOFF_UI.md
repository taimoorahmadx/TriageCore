# Handoff: final stretch (UI, demo, report, slides) on `feature/mvp`

Read this first, then `docs/contracts/api_ui.md` (the frozen contract: the source of truth),
`docs/demo_cases.md` and `frontend/README.md`. Do not reread the rest of `docs/` unless a task needs it.

## Where things stand (2026-12-07)
- **One branch now: `feature/mvp`.** `feature/ui` and `feature/backend` are merged into it, and `main`
  points to the same commit (`f566311`). Work on `feature/mvp`; pull first, because Shazil also commits
  frontend fixes there.
- **Done:** C1–C3 (UI) and Shazil's S1–S11 and S13. S12 (P2: live healer job, extra real apps, Docker) was
  not done; the contract cuts P2 first.
- **Last full check (2026-12-07, at `f566311`):**
  - `make demo-check`: 8/8 OK.
  - `make verify`: 190 tests pass, weights OK, frontend lint and build pass.
  - `make lint`: no findings.
  - `make demo` starts in `fallback` mode and `/health` is `ok` with every key present.
- **Next: C4** (report, slides, demo dry run with a backup video), then **C5** (submit).
- **Deadline:** report and slides due Wednesday 23:59.

## Who
- **Abdul (owner):** frontend, demo script, slides, report assembly.
- **Shazil:** backend; fixes from the dry run; the final `make verify` and `make demo-check` run.

## Next steps
1. **Report:** use Shazil's sections (CI benchmark, healer benchmark, gate fitting, "as built"; commit
   `7a8b3fe`) plus the "as proposed vs as built" table in contract section 1. Every number must come
   from `results/` (AGENTS rule 8).
2. **Slides:**
   - Screenshots are in `/home/a/Projects/university/slides-screenshots/` (outside the repo; 1440 px, light).
   - They show `llm: replay` in the health strip; retake them under `make demo` (`fallback`) if that matters.
   - Crop the blank strip under the sidebar on the full-page ones.
   - Slide 7's diagram differs from what was built; show the as-built table.
3. **Demo dry run**, under `make demo` at http://localhost:8000. Follow the script in contract section 6:
   - QA rename → heal, then the regression → escalate.
   - CI: `python scripts/replay_webhook.py tests/fixtures/webhooks/demo_workflow_run.json` → the run
     appears in the inbox → Slack alert.
   - Verify: masked fix → reject, reveal ground truth; then the genuine fix → accept.
   - End on Results (healer section: 8/28 bugs hidden by the healer, 0/28 accepted by the gate).
   - `demo-check` does not cover the webhook replay or the Slack send: try both once. **Both post to
     the real Slack channel.**
4. **Backup video:** record the full dry run.
5. **Optional:** `docs/spec.md`, `docs/troubleshooting.md`, `docs/progress.md` and old task files still
   name the deleted UI files; fix them or leave them as history.
6. **C5:** `make verify` and `make demo-check` pass → final commit → merge `feature/mvp` into `main` →
   submit the report and slides.

## Questions the panel may ask (answers are in the data)
- **On the Results page QA chart, `simple_rule`/`strict_rule` beat `fitted` on acceptable decisions**
  (356/358 vs 322/358), because `fitted` escalates more often when it doesn't need to (36/171 vs 2/171).
  Both mask 0/187 regressions. Say so plainly.
- **The QA held-out report** (`results/qa_benchmark/report_test.json`) is not on the Results page: the API
  serves only `report.json`.
- **No QA confusion matrix:** the QA report has none, so the page shows acceptable decisions per mutation
  operator instead. CI has a real confusion matrix.

## Decisions already made (do not reopen)
- **Frontend rebuilt from scratch** in `frontend/`: React, TypeScript, Vite, Tailwind, shadcn/ui. The npm
  scripts `dev`, `build` and `lint` stay so `make ui`, `make demo` and `make verify` work.
- **Screens** (contract section 6): Runs, Run detail, New run, Results, Policy, health status strip.
- **Data:** the UI calls the real API by default (Vite proxies `/api` and `/health` to :8000).
  `VITE_API_MODE=mock` serves responses saved from real runs (`frontend/src/mocks/`).
- **Honesty:**
  - Show `live`/`recorded` badges on LLM stages.
  - Keep ground truth hidden until the user reveals it (Raw JSON masks it too), and keep mutant labels
    out of the UI.
  - No invented numbers: the UI shows only API data and never writes its own explanation of a decision.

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

## What the UI has (C1–C3)
- **Runs** (`src/pages/runs/`): TanStack Table v9; source and outcome filters and search in the URL; polls
  every 4 s and toasts when a webhook run arrives; rows open by click or by arrow keys and Enter.
- **Run detail** (`src/pages/run/`):
  - Step list; **F** jumps to the first triaged step.
  - Decision summary: action, diagnosis, both confidences, the backend's one-line summary.
  - Tabs:
    - **Pipeline:** the four slide-7 zones, stages numbered in execution order.
    - **Engine:** posterior bars, expected loss with blocked actions and break-even values, and an evidence
      table.
    - **Patch:** a diff viewer.
    - **Reasoning trace:** verbatim, with a copy button.
  - "Reveal ground truth".
  - Alert drawer: Slack preview, PR comment and check-run previews, "Send to Slack" with a confirm step.
  - Raw JSON dialog.
- **New run** (`src/pages/new-run/`):
  - QA: app → mutant → optional risk override.
  - CI: a corpus case or a live run URL.
  - Verify: a recorded healer fix (its diff is shown first) and a risk tier.
  - Demo cases (`src/lib/demo-cases.ts`) are listed first.
- **Results** (`src/pages/benchmarks/`, route `/results`):
  - An "offline benchmarks" banner, then QA, CI and healer sections.
  - Each section has stat tiles for the policy in use, a Recharts bar chart, and a table of all policies
    with 95% Wilson intervals.
  - CI also has a confusion matrix.
  - The healer section has healer and split switches and ends on the demo line.
  - The only arithmetic in the page is k / n next to the report's own count.
- **Policy** (`src/pages/policy/`): per domain, the weights status badge, cause → fixing action, a loss grid
  per risk tier, and the unknown-pattern floor. Read-only.

## How to run
- **Demo mode:** `make demo` → http://localhost:8000. It builds the UI and serves it from the API in `fallback`
  mode (live Groq with a recorded fallback).
- **Development:** `TRIAGECORE_LLM_MODE=fallback make api` and `make ui` → http://localhost:5173. If the port
  is busy: `fuser -k 8000/tcp`.
- **Offline:** `TRIAGECORE_LLM_MODE=replay`. For no backend at all: `cd frontend && VITE_API_MODE=mock npm run dev`.
- **The inbox only has runs made on this machine.** Fill it from New run (demo cases are listed first).
- **Checks:** `make demo-check` (~1 min, temporary database, no Slack); `make verify` (~7 min).
- **Visual checks:** Playwright from `.venv` (headless Chromium); watch console errors. Wait for
  `tbody tr[tabindex]`, not `tbody tr`: the loading skeleton rows also match.

## Gotchas
- **Slack is real.** `TRIAGECORE_SLACK_WEBHOOK_URL` is set in `.env`; "Send to Slack" and the webhook
  replay post to the real channel. `slack_webhook_url()` reloads `.env` on every call, so a test must stub
  it (see `test_alerts_endpoints_and_slack_delivery`), not just `delenv`.
- **Never name a frontend folder `results`.** The root `.gitignore` has `results/*`, and Tailwind's
  automatic source scan then skips that folder, so classes used only there are never generated. That is why
  the Results page lives in `src/pages/benchmarks/`.
- **Two Vite dev servers** in one project need `--bypass-lock` on the second.
- **Recharts:** bars use `isAnimationActive={false}`, so screenshots don't catch a half-drawn chart.
- **TanStack Table is v9**: `useTable({ features: tableFeatures({...}), ... })`, `rowSortingFeature`,
  `createSortedRowModel()`, `sortFn_*`, `row.getAllCells()`. The v8 API (`useReactTable`, `getCoreRowModel`)
  does not exist.
- **shadcn:** Radix base (`-b radix`; the CLI default is now Base UI), Nova preset. `src/components/ui/`
  is generated and lint-ignored.
  - Exception: `ui/sonner.tsx` imports our `theme-provider` (next-themes was removed because its script
    tag errors under React 19).
  - `cn` comes from shadcn's own `cn` package.
- **Variant overrides:** a variant in a shadcn class (e.g. `data-vertical:self-stretch`) beats a plain
  class; override with the same variant.
- **Landmarks:** `SidebarInset` already renders `<main>`; don't nest another.
- **Lazy pages:** Run detail, New run and Results are `React.lazy` with a `Suspense` in the layout.
  Route-level `lazy` caused a react-router HydrateFallback warning.
- **Backend data quirks:**
  - Optional fields come back as `null`.
  - QA evidence `contributions` are keyed by *mechanism* (`regression_crash`…) while `posterior` is
    keyed by *cause*.
  - `not_run` steps carry `recommended_action: "escalate"`, so count escalations only on `triaged`/`error`.
  - Most `duration_ms` are `null`. `action_confidence` can be `null`.

## Untracked files that stay local
- `results/healer_bench/opencode:openrouter_…:free/runs_invalid_2026-12-03_browser_bug.jsonl`: not part of
  the results (`docs/progress.md`), and the folder name has colons, which Windows can't check out.
- `results/qa_benchmark/relocation_cache/recorded.json`: one LLM relocation cached by a live UI run on
  2026-12-07. Commit it only if that run should replay offline.

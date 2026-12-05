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
- [ ] C1: scaffold, types, mocks, shell layout
- [ ] C2: Runs and Run detail on the real API; New run page (merge both branches into `feature/mvp`)
- [ ] C3: Results and Policy; screenshots for the slides
- [ ] C4: report and slides final; demo dry run
- [ ] C5: submit

**Next step:** C1. Scaffold the new `frontend/` with shadcn, write `types.ts` from contract section 3,
create the mocks, and build the app shell (sidebar: Runs, New run, Results, Policy; health strip).

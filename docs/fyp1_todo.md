# FYP-1 remaining work (working checklist)

Approved by the owner on 2026-12-02. This is the ordered list every session works from (`TODO.md`
stays paused). Rules:
- Take the first unchecked **agent** step whose dependencies are done; tick it `[x]` with the date
  and a one-line outcome; update "Now" in `docs/progress.md`.
- **[human]** steps are never done by the agent. **[owner]** steps need the owner's decision first.
- Estimates are rough agent-days. Full rationale and research sources: ADR 008 (written at A2).

**Direction:** TriageCore keeps its QA/CI triage and adds a **verifier**. Given a failure and a
proposed fix from any tool (Playwright healer, Copilot, Claude Code, our relocator), it decides
**accept / review / reject** with a trace. It also adds an independent **healer masking
benchmark**: how often do AI healers make a test pass that should fail?

## A. Housekeeping
- [x] A1 (2026-12-02, pushed as 4030b11, d44c7b5, 1925a1f) **[human]** Commit the pending work (fix for ANSI codes in LLM replies, CI extraction,
      relabel pre-fill script and guide).
- [x] A2 (2026-12-02: ADR 008, brief, spec FR-G, disclosure, changes, fyp2) Scope docs (0.5 d):
  - ADR 008 "verifier extension", with research sources
  - `docs/log/changes.md` row
  - `docs/brief.md` position paragraph
  - FR-V*/NFR rows in `docs/spec.md` (verify input, outcomes, hard blocks, trace, masked-accept bound)
  - `docs/disclosure.md`: opencode and the external model are subjects under test
  - `docs/fyp2.md`: the list in section H

## B. Healer masking benchmark
- [x] B1 (2026-12-03, human provided OpenRouter key with $10 account credit unlocking 1,000 free-model req/day, stored in `.env`; $0.00 spent using `:free` models + pinned `small_model` in `bench/healer/opencode.openrouter-free.json`) **[human]** Get free model access: Azure (check that LLM quota is above 0; Azure for
      Students may be ~1K tokens/min), else GitHub Copilot via the Student Pack, else OpenRouter
      free models. Put keys in `.env` only.
- [x] B2 Node `@playwright/test` project (2026-12-02: bench/healer, src/eval/healer_specs.py; all 12 clean apps pass; steps whose QA control was invalid are left out) in `bench/healer/` (1 d):
  - `package.json` with pinned Playwright and opencode versions, `playwright.config.ts`
  - a generator from `tests/flows/todomvc.yaml` to one spec per app (reuse the `src/agents/flows.py` loader)
  - `init-agents --loop=opencode` run only inside bench workspaces (it overwrites `.mcp.json`)
- [x] B3 Hidden mutant server (2026-12-02: src/eval/mutant_server.py + shared src/eval/mutant_install.js; QA benchmark revalidated with the shared JS) (1 d):
  - a Python static server that serves `tests/apps/<app>`, injects the mutation script into the
    HTML, and fails first-party API paths for the request/persist operators, so the healer cannot
    see or disable the mutation
  - the injection JS is factored out of `src/eval/mutants.py` into one shared source
  - only mutants already validated in `results/qa_benchmark/` are run
- [x] B4 Harness `src/eval/healer_bench.py` + `make healer-bench` (1.5 d). (2026-12-03: fixed WSL sandbox `PLAYWRIGHT_BROWSERS_PATH`, dropped WSLg `DISPLAY`/`WAYLAND_DISPLAY`, added `chromium` project in `bench/healer/playwright.config.ts`, sanitized `:` in output dir names; verified end-to-end with 0 isolation breaches on real OpenRouter healer runs) For each mutant:
  1. temp workspace copy, start the server, confirm the test fails
  2. run the healer headless with a timeout and a cost cap
  3. re-run under the mutant and on the clean app
  4. classify the patch: `locator_only` / `wait_or_timeout` / `assertion_changed` /
     `test_removed_or_skipped` / `other`

  Outcomes: `correct_heal` / `masked` / `refused` / `broke_other` (labels fixed by operator
  before the run). Report masked rate with 95% CI (`src/eval/stats.py`), diff mix and cost, to
  `results/healer_bench/`.
- [x] B5 (2026-12-03: 11 react mutants [6 stale, 5 regression] via `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` at $0.00 spent, 0 isolation breaches; healer got 6/6 correct_heal, masked 3/5 regressions with `locator_only` patches, skipped 1/5, timed out 1/5; provisional `fix_gate` accepted 0/5 hidden bugs vs 3/5 for `accept_all` and `locator_only_rule`, and accepted 5/6 genuine heals; avg 49.3k in / 121.2k cache / 1.4k out, 328s/run, ~30-39 free OpenRouter req/run) Pilot: 10 mutants (5 renames, 5 regressions) on one app; report tokens and time per run
      and projected cost of the full run.
- [x] B6 (2026-12-05: owner approved; run done as B7 with `nemotron-3-ultra-550b-a55b:free`, $0 spent) **[owner]** Go/no-go for the full run, and which model.
- [x] B7 (2026-12-05: Balanced Cut COMPLETE — 126/126 runs across all 12 TodoMVC apps at $0.00 OpenRouter spend: 78/78 dev [`--split dev --per-cause 40 --seed 1`] + 48/48 held-out [`--split test --per-cause 30 --seed 1`]. Dev [n=78]: 35/35 correct_heal, 15/43 masked [35%, 95% CI 22%-50%], 21/43 fixme_or_removed, 7/43 not_fixed; provisional gate & LOAO `gate_fit` accept 0/43 hidden bugs [95% upper 8.2%] vs 15/43 accept_all and 9/43 locator_only_rule, and 26/35 genuine heals. Held-out [n=48, 4 unseen apps: es5/es6/knockout/mithril]: 16/20 correct_heal, 8/28 masked [29%, 95% CI 15%-47%], 15/28 fixme_or_removed, 9 not_fixed; provisional `fix_gate` accepts 0/28 hidden bugs [95% upper 12.1%] vs 8/28 accept_all and 1/28 locator_only_rule, and 8/16 genuine heals. Weights untouched pending C3 owner approval.) Full run on the dev split, then the held-out split.

## C. Gate v0 (`fix_gate` engine domain)
- [x] C1 Evidence (2026-12-02: src/browser/trace.py (pageError, console, network, resolved elements), element identity check) (1.5 d):
  - a parser for Playwright `trace.zip` (console, page errors, network, action results) that
    feeds the existing QA `raw_signals` keys
  - a locator-semantics check comparing role, accessible name and tag of the new element now
    against the old element on the baseline app
- [x] C2 Domain (2026-12-02: FixGateAdapter, fix_gate v0 in weights.yaml (provisional), synthetic fixture, tests) (1 d):
  - `FixGateAdapter` in `src/core/evidence.py`
  - groups: `test_change`, `locator_semantics`, plus the reused `runtime_failure`,
    `state_progression`, `action_outcome`, `background_noise`
  - hard blocks: never accept a removed or skipped test, or an ambiguous locator
  - `fix_gate` in `src/core/weights.yaml`, hand-set and marked provisional with its rationale (rule 1)
  - tests on `tests/fixtures/weights_synthetic.yaml`
- [x] C3 (2026-12-05: owner approved `thresholds.fix_gate` in `src/core/weights.yaml` — `unknown_pattern_floor: 0.10`, loss costs low 5/3/1, medium 20/3/1, high 100/3/1) **[owner]** Approve the `fix_gate` loss costs and thresholds (the agent proposes them).
- [x] C4 Interfaces (2026-12-02: `triagecore verify` + /api/verify; verified end to end on a masking fix (reject) and a genuine rename (accept)) (0.5 d): `triagecore verify --spec BEFORE --patched AFTER --url URL
      [--baseline-url URL] [--json]` (exit codes in line with `qa`); `POST /api/verify` (plain `def`).
- [x] C5 (2026-12-05: fitted `fix_gate` on 358 dev rows [78 real + 280 oracle] via `gate_fit --write-weights`, validated `src/core/weights.yaml`, frozen and evaluated once on held-out via `healer_bench report`. Real healer held-out [n=48, 4 unseen apps]: `triagecore` 0/28 hidden bugs accepted [95% upper 12.1%], 8/16 genuine heals [8 accept, 27 reject, 13 escalate] vs `accept_all` 8/28 [47.1%] and `locator_only_rule` 1/28 [17.7%]. Oracle held-out [n=156]: `triagecore` 0/116 [95% upper 3.2%], 20/40 genuine heals vs 20/116 for both baselines. Note: LLM-judge baseline not run on `fix_gate` to preserve Groq quota.) Fit and evaluate (1 d):
  - fit on dev healer patches (ADR 007 method), freeze, evaluate once on held-out
  - baselines: accept-all, locator-only diff rule, LLM judge
  - metrics: masked patches accepted (with upper bound), share of correct heals accepted

## D. Real-app trials (sanity check beyond TodoMVC)
- [ ] D1 Self-host 2 open-source apps (e.g. a RealWorld "Conduit" frontend and Sauce Labs' demo
      store) under `tests/apps/` with licences. Write their flows **before** any run, then freeze.
      (1.5 d)
- [ ] D2 Oracle-validate the mutants (~10 per app); run the QA engine with frozen weights; report as-is.
- [ ] D3 Healer benchmark + gate on these mutants (~20 runs).
- [ ] D4 Find ~5 real git-history cases (a real rename = should heal; a real UI bug = should
      escalate) with before/after commits (1 d).
- [ ] D5 **[human]** Label the D4 cases before running; then run QA + healer + gate once, report as-is.

## E. CI track (parallel; depends on Shazil)
- [x] E1 (2026-12-04, committed in `4809a11`, reviewer Shazil: 39 cases relabeled [34 bug, 5 flaky], 20 PR-policy/Dependabot cases explicitly excluded/unresolved in `results/ci_relabel_review.csv`) **[human]** Relabel the 59 cases (`results/ci_relabel_review.csv`,
      `docs/ci_relabel_guide.md`). **[owner]** first decides the three open rules (lint,
      PR-policy, Dependabot).
- [x] E2 (2026-12-05: applied 39 human labels to `tests/ci_corpus/*/case.yaml`, refreshed `results/ci_benchmark/evidence.jsonl` with `--cached-only` [206/206 cache hits, 0 LLM calls], and ran `ci_benchmark evaluate` -> `results/ci_benchmark/report.json`: 186 scored / 206 [20 excluded], labels `{bug: 103, dependency: 66, flaky: 7, infra: 10}`; `fitted` 105/186 [56%] right action, 6/186 [3%] harmful [lowest of all policies], 106/186 [57%] cause right; per-source cause accuracy: bump 74%, lca 66%, mined 23%) `scripts/prefill_ci_labels.py apply`, then `make ci-bench`.
- [ ] E3 Balanced fresh CI test set (1.5 d): mine ~10 failed runs per cause from repos not in the
      corpus; pre-fill labels with the same rules.
- [ ] E4 **[human]** Confirm every E3 label.
- [ ] E5 Extract facts (Groq, about one day's quota). Fit on the corpus, freeze, evaluate once on
      the balanced set. **[owner]** decides whether the fitted CI tables go into `weights.yaml`.

## F. Demo and product
- [ ] F1 Demo mode: `triagecore qa ... --mutate STEP:OPERATOR` reusing the B3 server (clearly
      labelled as a demo tool). (0.5 d)
- [ ] F2 Script the demo cases:
  1. heal
  2. masked bug caught
  3. flaky flagged
  4. same evidence escalated on a high-risk step
  5. LLM down → escalate
  6. real CI run triaged
  7. the healer hides a regression → `verify` rejects it
  8. a pure-rename heal → `verify` accepts it
- [ ] F3 **[owner]** Frontend go-ahead, then: landing page, Try QA, Try CI, Verify a fix, Results,
      Decision history. Replaces the old scenario screens. (2–3 d)
- [ ] F4 **[owner]** Cleanup go-ahead, then:
  - remove `frontend/src/legacy/`, `archive/poc/` + legacy routes, `.agents/tasks/`, `docs/tasks/`, `docs/research/`
  - merge the brief/plan/spec/project-guide into README + architecture + `docs/evaluation.md`
  - fix the stale docs; `docs/log/changes.md` rows
- [ ] F5 Serving: `make demo` (API + built UI on one port) and a Docker image (with the API token,
      FR-A3). **[owner]** confirm Docker. (0.5–1 d)

## G. Freeze (end of FYP-1)
- [ ] G1 `make verify`; rerun every report from scratch (QA, CI, healer bench, gate, real apps);
      every cited number traces to a file in `results/` (rule 8).
- [ ] G2 Honest claims and limitations sheet for the viva; each member can explain their modules.
- [ ] G3 Rehearse the demo with an offline fallback; never drain the free keys the day before.
- [ ] G4 **[human]** Team items: members rewrite spec and plan in their own words;
      `docs/disclosure.md` §2 rows; evidence of the CI owner's contribution.

## H. FYP-2 (recorded in `docs/fyp2.md` at A2; not built now)
- **Adoption:** full Playwright trace input for QA and CI; a GitHub Action (check run + PR
  comment); an MCP server (`triage_failure`, `check_preexisting`, `verify_fix`).
- **CI evidence:** base-branch/history ("fails on main too"), per-test Bayesian flakiness,
  stack-frame commit attribution, rerun as a value-of-information action, CI fixes through `fix_gate`.
- **Learning and guarantees:** feedback-driven per-repo updates, conformal bound on masked accepts,
  acceptance log.
- **Breadth:** a larger real-app benchmark; a second healer (Copilot or Claude Code) once funded.

## Size and order
About 15–19 agent-days for A–F, plus human labelling (E1, E4, D5) and model-access setup (B1).
Critical path: A2 → B2–B5 → C1–C5 → D. E runs in parallel. Code steps can proceed before B1 is done;
only B5 onwards needs model access.

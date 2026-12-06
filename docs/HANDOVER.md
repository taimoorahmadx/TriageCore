# Handover: branch `feature/mvp` (2026-12-02)

> **Superseded for current work:** read `docs/HANDOFF_UI.md` first. This file describes the state
> on 2026-12-02, before the UI/API contract; it stays as background for the engine and benchmarks.

For the team member taking over this branch, and for their coding agents (Claude Code, Codex,
etc.). Read this first, then `docs/progress.md`, then `docs/fyp1_todo.md`.

## 1. What this branch is

TriageCore diagnoses a failing browser test or CI run and decides whether it is safe to handle it
automatically or a human must look. On this branch the owner approved an extension (ADR 008,
`docs/adr/008-fix-verifier-and-healer-benchmark.md`):

- **Fix verifier ("gate")**: given a failing Playwright test and a fix proposed by *any* tool
  (Playwright's AI healer, Copilot, Claude Code, our relocator), it decides
  `accept` / `reject` / `escalate` (human review), with a reasoning trace.
- **Healer masking benchmark**: measures how often AI test healers make a test pass while the
  app is really broken (a "masked regression"). Nobody has published a rigorous number for this.

Existing QA triage (`triagecore qa`) and CI triage (`triagecore ci`) are unchanged and still work.

## 2. How work is organised (important for agents)

- **Work from `docs/fyp1_todo.md`**, in order. `TODO.md` and its `next`/`do` commands are
  **paused** (owner decision 2026-11-17). An agent should take the first unchecked step whose
  dependencies are done, tick it with the date and a one-line outcome, and update "Now" in
  `docs/progress.md`.
- Steps marked **[human]** are never done by an agent. Steps marked **[owner]** need the project
  owner's decision first.
- `AGENTS.md` rules still apply. In short:
  - never change weight *values* or loss costs without an explicit task and owner approval
  - never invent results or labels
  - every failure path ends in `escalate`
  - no LLM text reaches a decision
  - secrets only in `.env`
- Commits: Conventional Commit messages, **no `Co-Authored-By` lines**. Agents print the commit
  commands; a human runs them unless told otherwise.
- The owner wants plain, brief answers and honest reality checks.

## 3. Setup

```bash
make setup            # Python venv, deps, Chromium, frontend deps
make healer-setup     # npm install in bench/healer (pinned Playwright 1.65.2, opencode 1.19.6) + specs
cp .env.example .env  # then fill GROQ_API_KEY (QA relocation, CI facts) and GITHUB_TOKEN (CI)
make test             # ~6 min; all should pass
```

Needs Linux or WSL with **unprivileged user namespaces** (`unshare --user --map-root-user true`
must succeed): the healer runs in a sandbox. Node 22 is expected at `~/.nvm` (the sandbox binds
`~/.nvm` and `~/.cache/ms-playwright` back in); adjust `SANDBOX_KEEP` in
`src/eval/healer_bench.py` if your Node lives elsewhere.

## 4. Where things are (new on this branch)

| What | Where |
|---|---|
| Gate engine domain (tables, provisional) | `fix_gate:` in `src/core/weights.yaml`; `FixGateAdapter` in `src/core/evidence.py` |
| Gate pipeline: patch classifier, evidence, decision | `src/agents/fix_gate.py` |
| Playwright `trace.zip` reader | `src/browser/trace.py` |
| Run Playwright specs in an isolated workspace | `src/browser/pwtest.py` |
| CLI / API | `triagecore verify ...` (`src/cli.py`), `POST /api/verify` (`src/api/verify_routes.py`) |
| Benchmark: specs, mutant server, harness, fitting | `src/eval/healer_specs.py`, `mutant_server.py`, `mutant_install.js`, `healer_bench.py`, `gate_fit.py` |
| Node workspace for healers | `bench/healer/` (its `README.md` explains the run and the sandbox) |
| Results (tracked; traces are not) | `results/healer_bench/` |
| CI relabel review (human task) | `results/ci_relabel_review.csv`, `docs/ci_relabel_guide.md` |

Commands: `make healer-validate`, `make healer-bench MODEL=provider/model HEALER_ARGS="..."`,
`make healer-report`, `make gate-fit`.

## 5. State (what is measured, what is not)

- **Oracle validation done:** 436 valid mutants (dev 280, held-out 156); 68 excluded because the
  app binds handlers by class name, so a rename breaks the app itself.
- **Baseline, the perfect locator-only fix:**
  - masks 31/187 dev and 20/116 held-out regressions (the "save fails but the UI still updates" family)
  - the v0 gate accepts 2/187 and 0/116 of those, but only 57/93 and 20/40 genuine heals
  - its 2 misses are failed saves on the last test step: the test ends before the request is traced
- **No real AI-healer results yet.** Every opencode run so far was a smoke test. This is the
  main missing number.
- Gate tables are **hand-set and provisional**; the loss costs in `thresholds.fix_gate` are a
  **proposal, not approved** (step C3).
- QA (TodoMVC mutation benchmark) and CI (preliminary, confounded) results:
  `docs/progress.md`, "Now".

## 6. Next steps, in order

1. **B1 [human]: model access for the healer.** opencode's free models (`opencode/*-free`) work
   but hit "Free usage limit reached" after a few runs. One run uses about 30-70k input tokens.
   Options:
   - Azure credits (check the model quota first)
   - GitHub Copilot via the Student Pack
   - OpenRouter free models

   Put the key in `.env` and pass its name with `--pass-env NAME`; the healer gets no other
   variables. Provider settings without secrets go in a JSON passed with `--opencode-config`.
2. **B5: pilot.** `make healer-bench MODEL=... HEALER_ARGS="--app react --per-cause 5"`, then
   `make healer-report`. Check that `isolation_breach` is empty in
   `results/healer_bench/<healer>/runs.jsonl`, and record tokens and time per run.
3. **B6 [owner]:** go or no-go for the full run. **B7:** full dev run, then held-out run. The
   harness resumes where it stopped and halts on quota errors.
4. **C3 [owner]: approve the `fix_gate` losses. C5:**
   - `make gate-fit`, then `python -m src.eval.gate_fit --write-weights` once real-healer rows exist
   - freeze, then `make healer-report` for the held-out result (run once)
5. **D: real-app trials** (2 self-hosted open-source apps + ~5 real git-history breakages,
   labelled by a human before running), **E: CI track** (human relabel first), **F: demo and
   product**, **G: freeze**. Details in `docs/fyp1_todo.md`.

## 7. Gotchas that cost time (keep them in mind)

- **opencode and the healer:**
  - opencode takes its project directory from `$PWD`, not the process cwd (fixed by setting `PWD`
    and `--dir`).
  - Its shell tool is on by default (switched off).
  - `external_directory: deny` hangs headless runs (not used).
  - A healer once read the benchmark's own source code. That is why it runs in the sandbox: repo,
    home, `/tmp` and the Windows drives are hidden, and each run gets fresh opencode state.
  - On WSL, `/etc/resolv.conf` lives in `/mnt/wsl`, so only the Windows drives under `/mnt` are
    hidden.
- **Benchmark and trace details:**
  - Playwright actions have no timeout of their own; `actionTimeout: 5_000` in
    `bench/healer/playwright.config.ts` keeps failing runs fast.
  - The mutant server applies mutations at page load, so delay ("flaky") operators are not used
    in the healer benchmark.
  - Traces count signals from the first changed `test.step`, so the page-load `learn.json` 404 on
    TodoMVC is not counted.
- **Groq and CI:** see `docs/progress.md` "Lessons". The free tier is about 200k tokens per day
  per organisation; one CI extraction is about 5k tokens.
- Do not run several Groq-heavy or healer jobs at once.

## 8. Open owner decisions

- QA masking cost on high-risk steps (100 or 50)
- CI label rules for lint, PR-policy and Dependabot failures, and who labels
- model provider for the healer (B1) and the full run (B6)
- `fix_gate` losses (C3)
- frontend, cleanup and Docker go-ahead (F3-F5)

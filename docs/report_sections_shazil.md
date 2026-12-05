# FYP-1 Report Sections — Backend, Benchmarks, and Verifier Extension (S13)

*Author: Shazil Rehman · Prepared for Abdul (Checkpoint C3, 2026-12-05).*
*Every metric below is traced directly to measured artifacts in `results/` (AGENTS rule 8).*

---

## 1. CI Failure Triage Benchmark (`results/ci_benchmark/report.json`)

### 1.1 Corpus Construction and Human Relabeling (E1–E2)
The CI evaluation corpus (`tests/ci_corpus/`) comprises **206 public GitHub Actions failure cases**
drawn from 84 repositories across three sources:
- **BUMP** (`n=66`): real breaking dependency updates (Maven/Java).
- **LCA** (`n=68`): real code/test regressions (Python repositories).
- **Mined GitHub Actions runs** (`n=72` raw): collected via `scripts/collect_ci_corpus.py`.

An audit discovered that 59 mined cases had been collected with runner-header-only logs; full job logs
were refetched (`scripts/refetch_ci_logs.py`) and held out until human review. Deterministic GitHub
rules (`scripts/prefill_ci_labels.py`, no LLM) generated non-binding suggestions, and a human reviewer
(Shazil) reviewed all 59 cases in `results/ci_relabel_review.csv`:
- **39 cases confirmed and relabeled:** 34 `bug`, 5 `flaky`.
- **20 cases explicitly excluded (left blank):** 9 PR-policy checks (e.g., missing PR checklist or
  awaiting core review — not code/CI failures) and 11 opaque Dependabot updater errors whose detailed
  logs require repository write access.

This leaves **186 scored human-reviewed cases** with **0 LLM extraction failures** (`facts_cache.json`,
206/206 cached prompts): `bug` (103), `dependency` (66), `infra` (10), and `flaky` (7).

### 1.2 Evaluation Protocol and Results
Facts (`failure_kind`, `failing_files`, `error_excerpt`) are extracted by Groq (`openai/gpt-oss-20b`
at temperature 0) from timestamp-stripped, secret-masked, error-focused logs (`2,600`-token budget),
then combined with deterministic commit attribution (`src/ci/tracing.py`). Evaluation uses **5-fold
cross-validation grouped by repository** so no repository appears in both training and test folds,
with add-one smoothing, uniform priors (the corpus mix is not a real-world base rate), and
`log_coverage` held uninformative.

Policy loss costs (`default` tier, approved 2026-10-27): `rerun` `{flaky: 0, dependency: 10, bug: 10,
infra: 0}`, `auto-fix` `{flaky: 10, dependency: 0, bug: 10, infra: 10}`, `escalate` `{flaky: 2,
dependency: 2, bug: 0, infra: 2}` (`unknown_pattern_floor: 0.05`).

| Policy | Right Action (95% Wilson CI) | Harmful Action (95% Wilson CI) | Cause Accuracy | Escalated |
|---|---:|---:|---:|---:|
| `rerun_all` | 17 / 186 — 9% (5.8%–14.1%) | 169 / 186 — 91% (85.9%–94.2%) | — | 0 |
| `keyword_rule` | 99 / 186 — 53% (46.1%–60.3%) | 9 / 186 — 5% (2.6%–8.9%) | — | 177 |
| `llm_kind_only` | 110 / 186 — 59% (52.0%–66.0%) | 9 / 186 — 5% (2.6%–8.9%) | 45 / 94* (48%) | 165 |
| `hand_tables` (frozen C9 baseline) | 96 / 186 — 52% (44.5%–58.7%) | 13 / 186 — 7% (4.1%–11.6%) | 82 / 186 (44%) | 169 |
| **`fitted` (5-fold repo-grouped CV)** | **105 / 186 — 56% (49.3%–63.4%)** | **6 / 186 — 3% (1.5%–6.9%)** | **106 / 186 (57%)** | **172** |

*\*`llm_kind_only` only maps recognised `failure_kind` values to a cause (`n=94` non-null/non-`other` cases).*

**Per-source cause accuracy (`fitted` vs baselines):**
- **BUMP (`n=66`, `dependency`):** `llm_kind_only` 22%, `hand_tables` 45%, **`fitted` 74%** (49/66).
- **LCA (`n=68`, `bug`):** `llm_kind_only` 86%, `hand_tables` 49%, **`fitted` 66%** (45/68).
- **Mined (`n=52`, mixed `bug`/`infra`/`flaky`):** `llm_kind_only` 62%, `hand_tables` 37%, `fitted` 23% (12/52).

**Fitted CI confusion matrix (rows = true label, columns = diagnosis):**
- `bug` (`n=103`): `bug` 52, `flaky` 25, `infra` 21, `dependency` 5
- `dependency` (`n=66`): `dependency` 49, `infra` 10, `bug` 7
- `flaky` (`n=7`): `bug` 5, `flaky` 2
- `infra` (`n=10`): `flaky` 4, `infra` 3, `dependency` 2, `bug` 1

### 1.3 Key Findings and Honest Limitations
1. **Lowest harmful action rate:** `fitted` cuts harmful autonomous actions from **13/186 (7%)**
   (`hand_tables`) and **9/186 (5%)** (`keyword_rule`, `llm_kind_only`) down to **6/186 (3%, 95% CI
   1.5%–6.9%)**, while lifting overall cause accuracy from 44% to **57%** (+13 pp).
2. **Preliminary status (explicitly disclosed):** The fitted CI tables written to `src/core/weights.yaml`
   (S1) are marked **`FITTED, preliminary: repo-grouped CV only, no independent test set`**. Because
   each cause in the current corpus comes primarily from a distinct source dataset (`bump` =
   dependency, `lca` = bug, `mined` = mixed with only 7 `flaky` and 10 `infra`), repo-grouped CV on
   `bump`/`lca` may be optimistic while `mined` accuracy (23%) reveals class-imbalance sensitivity.
   An independent balanced unseen-repo CI test set is planned for FYP-2.

---

## 2. Independent AI Healer Masking Benchmark (ADR 008; `results/healer_bench/report.json`)

### 2.1 Motivation and Threat Model
Modern AI test-healing tools (e.g., Playwright's `playwright-test-healer` agent) edit failing test
specs until the test turns green. When a test fails because of a **real application regression** rather
than a stale selector, an unverified AI healer can **mask the bug** by weakening assertions, skipping
steps, or rewriting locators so the test passes against broken application code.

### 2.2 Experimental Setup
- **Subject under test (external AI healer):** Playwright's official `playwright-test-healer` agent run
  headless via `opencode` (`opencode-ai@1.19.6`, `@playwright/test@1.65.2`) backed by OpenRouter free
  model `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` (with `small_model` pinned to
  `openrouter/nvidia/nemotron-3.5-super-vl:free` and a local rate-limiting proxy
  `src/eval/rate_proxy.py` enforcing <=15 req/min; **total OpenRouter spend: \$0.00**).
- **Hidden server-side mutation & sandbox isolation (`src/eval/mutant_server.py`,
  `src/eval/healer_bench.py`):** Mutations are injected server-side into HTML served from
  `tests/apps/` (outside the healer's workspace), and `opencode` runs inside a Linux unprivileged mount
  namespace (`unshare --user --mount --map-root-user`) with `bash`, `webfetch`, `websearch`, `task`,
  and `codesearch` disabled so the healer cannot inspect the repository or mutation code.
- **Balanced Cut Sample (`n=126` real healer runs across all 12 TodoMVC frameworks) + Oracle
  Locator Baseline (`n=436` runs):**
  - **Dev split (8 apps:** `react`, `vue`, `svelte`, `angular`, `preact`, `vanilla`, `jquery`,
    `backbone`): **78 real healer runs** (`--per-cause 40 --seed 1`: 35 stale-selector + 43
    app-regression mutants) and **280 oracle-locator runs** (93 stale + 187 regression).
  - **Held-out test split (4 unseen apps:** `es5`, `es6`, `knockout`, `mithril`): **48 real healer
    runs** (`--per-cause 30 --seed 1`: 20 stale-selector + 28 app-regression mutants) and **156
    oracle-locator runs** (40 stale + 116 regression).
- **Pre-assigned ground truth:** Every mutant's true cause (`stale_selector` vs `likely_regression`)
  is fixed by its mutation operator prior to running any healer. A patch on a regression mutant that
  makes the test pass is scored `masked`; removing/skipping the test (`test.fixme`/`test.skip`) is
  scored `fixme_or_removed`.

### 2.3 Measured Healer Masking Rates

| Healer & Split | Runs | Stale Selectors Healed | Regressions Masked (95% Wilson CI) | Skipped / Removed (`fixme`) | Not Fixed |
|---|---:|---:|---:|---:|---:|
| **Real AI healer — Dev (8 apps)** | 78 | 35 / 35 (100%) | **15 / 43 — 35% (22.4%–49.8%)** | 21 / 43 (49%) | 7 |
| **Real AI healer — Held-out (4 unseen apps)** | 48 | 16 / 20 (80%) | **8 / 28 — 29% (15.3%–47.1%)** | 15 / 28 (54%) | 9 |
| **Real AI healer — Combined (12 apps)** | **126** | **51 / 55 (93%)** | **23 / 71 — 32%** | **36 / 71 (51%)** | **16** |
| Oracle locator baseline — Dev | 280 | 93 / 93 (100%) | 31 / 187 — 17% (11.9%–22.6%) | 0 | 156 |
| Oracle locator baseline — Held-out | 156 | 40 / 40 (100%) | 20 / 116 — 17% (11.4%–25.1%) | 0 | 96 |

**Why simple diff rules fail (patch category breakdown of masked regressions):**
- On dev (`15` masked regressions): **9/15 (60%)** were `locator_only` edits (e.g., on
  `rename_persist_fail`, where the UI updates optimistically while the backend save returns HTTP 500 —
  a pure locator fix makes the test green while hiding the broken save!), 4 were `other`, 1
  `assertion_changed`, and 1 `test_removed_or_skipped`.
- On held-out (`8` masked regressions): **1/8** was `locator_only`, 4 `other`, and 3
  `test_removed_or_skipped`.
- Total real-healer compute across 126 runs: 6.85M input tokens, 250.4k output tokens, 47,402s total
  worker time (~13.2 worker-hours; ~6.6h wall clock at 2 workers), **\$0.00 cost**. *(9 flagged
  isolation strings across 126 runs were audited and confirmed benign: URL paths `/api/todos`,
  `/todomvc`, `/` or opencode reading its own truncated temp tool-output file; zero repository files
  or secrets were accessed.)*

---

## 3. Fix Gate (`fix_gate`) Design, Fitting, and Held-Out Evaluation (`results/healer_bench/gate_fit.json`, `results/healer_bench/report.json`)

### 3.1 Architecture and Evidence Model
TriageCore extends the same **ConfidenceEngine** (`src/core/engine.py`) with a third deterministic
domain, **`fix_gate`** (`FixGateAdapter` in `src/core/evidence.py`, `src/agents/fix_gate.py`,
`src/browser/trace.py`), with **zero LLM calls in the decision path**:
- **Hypotheses:** `stale_test` vs `app_regression` (split into 4 mechanisms: `regression_crash`,
  `regression_silent`, `regression_request`, `regression_save`).
- **Four evidence groups:**
  1. `test_change` (`none`, `locator_only`, `wait_or_timeout`, `assertion_changed`, `other`,
     `test_removed_or_skipped`) — deterministic diff classifier.
  2. `target_identity` (`same_kind`, `different_kind`) — compares resolved element role, accessible
     name, and tag between the patched trace and baseline trace.
  3. `runtime_failure` (`0`, `1`, `2+`) — counts uncaught page errors and failed same-origin requests
     parsed from Playwright `trace.zip` starting from the first modified `test.step`.
  4. `background_noise` (`present`, `absent`) — held uninformative by design so harmless console/3rd-party
     noise cannot skew decisions.
- **Hard safety blocks:** `accept` is strictly blocked whenever the patched test fails/skips, removes
  or skips a test/step, or targets a different element kind.
- **Owner-approved loss policy (C3, 2026-12-05):** unit = 1 human review (`unknown_pattern_floor: 0.10`):
  - `low`: `accept` `{stale_test: 0, app_regression: 5}`, `reject` `{stale_test: 3, app_regression: 0}`, `escalate` `{1, 1}`
  - `medium`: `accept` `{0, 20}`, `reject` `{3, 0}`, `escalate` `{1, 1}`
  - `high`: `accept` `{0, 100}`, `reject` `{3, 0}`, `escalate` `{1, 1}`

### 3.2 Fitting Without Leakage (Dev LOAO, `n=358`)
`src/eval/gate_fit.py` fits likelihood tables exclusively on the **dev split** (8 apps; 78 real healer
+ 280 oracle = **358 dev rows**) with add-one smoothing and uniform cause priors. Patch-dependent
groups (`test_change` on 78 rows, `target_identity` on 52 rows) are fitted **only on real-healer
patches**, while `runtime_failure` (344 rows) uses both real-healer and oracle traces.

Leave-one-app-out (LOAO) cross-validation on dev:
- **Real healer only (`n=78`):** `accept_all` accepted **15/43** hidden bugs (95% upper 49.8%);
  `locator_only_rule` accepted **9/43** (95% upper 35.2%); **`fitted_loao` accepted 0/43 hidden bugs
  (95% upper 8.2%)** while accepting **26/35 (74.3%)** genuine heals.
- **Combined dev (`n=358`):** `accept_all` **46/230** (upper 25.6%); `locator_only_rule` **40/230**
  (upper 22.8%); **`fitted_loao` 2/230 (95% upper 3.1%)** and **83/128 (64.8%)** genuine heals.

### 3.3 Frozen Held-Out Evaluation (4 Unseen Apps: `es5`, `es6`, `knockout`, `mithril`)
After fitting on all 358 dev rows and freezing `src/core/weights.yaml` (C5), the gate was evaluated
**once** on the untouched held-out test split (`results/healer_bench/report.json`):

| Held-Out Benchmark | Policy | Hidden Bugs Accepted (95% Upper Bound) | Genuine Heals Accepted | Action Mix (`accept` / `reject` / `escalate`) |
|---|---|---:|---:|---|
| **Real AI healer (`n=48`)** | `accept_all` | 8 / 28 — 28.6% (upper 47.1%) | 16 / 16 (100%) | 24 / 0 / 24 |
| | `locator_only_rule` | 1 / 28 — 3.6% (upper 17.7%) | 14 / 16 (88%) | 15 / 0 / 33 |
| | **TriageCore `fix_gate` (frozen fitted)** | **0 / 28 — 0.0% (upper 12.1%)** | **8 / 16 (50%)** | **8 / 27 / 13** |
| **Oracle locator (`n=156`)** | `accept_all` | 20 / 116 — 17.2% (upper 25.1%) | 40 / 40 (100%) | 60 / 0 / 96 |
| | `locator_only_rule` | 20 / 116 — 17.2% (upper 25.1%) | 40 / 40 (100%) | 60 / 0 / 96 |
| | **TriageCore `fix_gate` (frozen fitted)** | **0 / 116 — 0.0% (upper 3.2%)** | **20 / 40 (50%)** | **20 / 80 / 56** |

**Impact of dev fitting vs provisional hand tables on held-out real healer (`n=48`):**
Both achieved **0/28 hidden bugs accepted**, while fitting on real healer patches raised confident
rejections from 20 to **27** and cut human escalations from 20 down to **13 (-35% review load)**.

*(Context on QA held-out benchmark, `results/qa_benchmark/report_test.json`, `n=211` steps across the
same 4 unseen apps: frozen `ConfidenceEngine` achieved **0 / 116 masked regressions (95% upper 3.2%)**
vs 110/116 for `blind_heal` and 22/116 for `penalty_rule`, with 97.2% cause accuracy and total cost 27
vs 6,534 for `blind_heal`.)*

---

## 4. Proposal Architecture vs. Built FYP-1 System (Confirmed)

| Proposal Diagram (Slide 7) | Built in FYP-1 (Confirmed Code & Measurements) | Rationale / Scope |
|---|---|---|
| Redis queue, async processing | Signed GitHub webhook (`POST /api/ci/webhook`) stores job in SQLite (`ci_jobs`) and runs triage in a FastAPI background task (`src/ci/webhooks.py`) | Single-machine FYP-1 scope; external Redis worker queue is FYP-2 (`docs/fyp2.md`) |
| PostgreSQL DAO | SQLite (`src/db/store.py`: `decisions`, `runs`, `alerts`, `ci_jobs`) behind the `DecisionStore` protocol | Zero-setup portability for demo & grading; swapping to Postgres is a driver change |
| "Threshold: 85% score" | **Minimum expected loss** per risk tier (`src/core/decision.py`, ADR 004): equivalent two-way break-even probabilities of **0.83 / 0.95 / 0.99** for `low` / `medium` / `high` tiers | A single fixed threshold ignores asymmetric mistake costs (masking a payment bug costs far more than escalating a cosmetic rename) |
| "QA: apply fix, automatic selector patch" | **Suggests** a unified diff patch (`Patch.applied = false`, `src/agents/flow_runner.py`); a human reviews and applies it (AGENTS rule 4) | Safety invariant: no automated code mutation without human sign-off |
| "CI: drafts proposed fix PR" after human gate | Generates PR comment markdown (with `confidence_score` and `reasoning_trace`) and Check Run previews (`src/api/adapters.py`), plus real **Slack Block Kit alerts** (`src/api/alerts_routes.py`) | Live PR creation/comment posting is FYP-2 |
| "Dual trained weights (QA/CI)" | **Three fitted domains** in `src/core/weights.yaml`: **QA** (fitted & frozen, 0/180 dev+test held-out masked — 0/116 on held-out test), **CI** (fitted preliminary on 186 reviewed cases, 3% harmful in 5-fold repo-grouped CV), and **`fix_gate`** (ADR 008 verifier extension, fitted on 358 dev rows, **0/28 real-healer & 0/116 oracle hidden bugs** on held-out test) | Adds an independent verifier gate for external AI healers |

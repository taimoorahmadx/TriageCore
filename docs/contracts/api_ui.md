# UI ↔ API contract and 12-hour build plan (v1, FROZEN)

**Frozen:** 2026-12-05, after the owner's answers. **Owners:**
- **Abdul:** the new frontend, demo script, slides.
- **Shazil:** backend, data and integrations.

**Hard deadline:** report and slides submitted by Wednesday 23:59. The demo runs live on Abdul's laptop
after a 5–7 minute talk and takes a few minutes. The panel watches and may ask to open things; it does
not drive.

**Change rule:** after the freeze, a change means editing this file first, then a one-line message to the
other person. Never change a shape silently.

**Example values in this file are illustrative, not measured results** (AGENTS rule 8). Every number in
the UI comes from the API, which reads real files and runs.

---

## 0. Decisions already made (do not reopen)

| Topic | Decision |
|---|---|
| Story order | QA agent → CI agent → verifier as the extension, ending on the verifier result |
| Two different flows | (i) **QA runtime triage**: our runner hits a broken step and the engine decides heal, flag or escalate. (ii) **Verify**: an external AI healer rewrote the test and the engine decides accept or reject. Separate, named scenes. |
| Healer in the demo | Recorded real runs from the benchmark, labelled "recorded <date>". One optional live run is started at the beginning and revealed at the end (P2). |
| Mutants | Chosen from a menu of validated operators. The verify scene only offers mutants with a recorded healer run. |
| Data model | **Run → Decisions**: a QA flow run has up to 7 step decisions; a CI or verify run has 1 |
| Inbox contents | Only real runs, rehearsals included. Benchmark results are a separate *Results* page, clearly labelled. |
| Interfaces | New web UI plus the existing CLI. No TUI. |
| Progress | POST returns the finished Run (5–40 s) and the UI animates the stages. No streaming. |
| Alerts | **Slack** incoming webhook, sent for real in the demo. PR comment and check run are previews only. |
| CI trigger | Replay a real, signed GitHub `workflow_run` payload into the existing `/api/ci/webhook` |
| Transparency | Every LLM stage shows `live` or `recorded`. No LLM ever makes the decision (AGENTS rule 5). |
| Frontend | **Rebuilt from scratch** in `frontend/`: React + TypeScript + Vite + Tailwind + shadcn/ui. The old UI is deleted. |
| Branches | `feature/ui` (Abdul: `frontend/` only) and `feature/backend` (Shazil: `src/`, `tests/`, `scripts/`, `Makefile`, `results/`), both from `feature/mvp`. Abdul merges back at each checkpoint. |

## 1. Map to the proposal architecture diagram (slide 7)

The UI lays out every run in the diagram's four zones, so the panel sees the slide come alive. Each
`Stage` carries the zone it belongs to.

| Diagram zone | `Stage.zone` | QA stages | CI stages | Verify stages |
|---|---|---|---|---|
| Ingestion & Data Sources | `ingestion` | `run_step` (Playwright telemetry) | `receive_run` (webhook or URL), `fetch_logs` | `load_fix` (healer patch), `run_patched_test` |
| Async Orchestration & Persistence | `persistence` | `store` | `queue_job`, `store` | `store` |
| Central Decision Engine | `extraction` | `relocate` (LLM) | `focus_log`, `extract_facts` (LLM), `trace_commits` | `classify_patch`, `compare_element` |
| Central Decision Engine | `engine` | `engine` | `engine` | `engine` |
| Remediation Zone | `remediation` | `suggest_patch` or `escalate`, `alert` | `suggest_action` or `escalate`, `alert` | `accept`, `reject` or `escalate`, `alert` |

**As proposed vs as built.** Abdul puts this in the report and the slides; Shazil confirms it.
Never hide a gap: say it.

| Diagram (proposal) | Built (FYP-1) | Why |
|---|---|---|
| Redis queue, async processing | Webhook stores a job in SQLite and processes it in the background in the API process | Single-machine scope; the queue is FYP-2 |
| PostgreSQL DAO | SQLite (`src/db/store.py`) behind the same `DecisionStore` interface | Zero-setup; swapping to Postgres is a driver change |
| "Threshold: 85% score" | **Minimum expected loss** per risk tier (ADR 004). For a two-way heal-or-escalate choice it is the same as a threshold: break-even 0.83 / 0.95 / 0.99 for low / medium / high | One fixed threshold ignores how costly each mistake is |
| "QA: apply fix, automatic selector patch" | **Suggests** the patch; a human applies it (AGENTS rule 4) | Safety: nothing is applied automatically |
| "CI: drafts proposed fix PR" after the human review gate | PR comment and check run **previewed**; posting a PR is FYP-2 | Scope |
| "Dual trained weights (QA/CI)" | QA fitted (ADR 007), CI fitted (E5, preliminary), plus a third domain, **`fix_gate`**, fitted on real healer runs (ADR 008) | The verifier extension |

## 2. Principles

1. **Glass box.** The UI renders `stages` and `engine` exactly as returned. It never writes its own
   explanation of a decision.
2. **One shape.** Every endpoint that triages returns a `Run`.
3. **Suggest, never apply.** No endpoint edits a user's test, pushes, merges or posts to GitHub. The only
   outward-facing call is the Slack send, and only when `TRIAGECORE_SLACK_WEBHOOK_URL` is set.
4. **Fail safe.** Any failure inside triage still returns a `Run` whose decision is `escalate`, with the
   failing stage marked `failed`. HTTP errors are reserved for bad requests:
   - 400 bad input (never 500)
   - 404 unknown id
   - 502 upstream (GitHub) unreachable
   - 503 not configured
5. **Ground truth is hidden until after the decision.** `expected_cause` (mutant label) and
   `benchmark_outcome` (healer label) are returned. The UI shows them only after the decision, behind a
   "Reveal ground truth" control.

## 3. Types (canonical; mirror them in `frontend/src/api/types.ts` and as Pydantic models in `src/api/schemas.py`)

```ts
type Source = "qa" | "ci" | "fix_gate";
type Action = "heal" | "flag" | "escalate" | "rerun" | "auto-fix" | "accept" | "reject" | "pass";
type RiskTier = "low" | "medium" | "high" | "default";

interface Run {
  id: string;                       // uuid
  created_at: string;               // ISO-8601 UTC
  source: Source;
  trigger: "ui" | "webhook" | "cli";
  title: string;                    // "TodoMVC on react", "owner/repo · CI #123", "Fix for react add_first"
  status: "done" | "error";
  outcome: "passed" | "passed_with_suggestions" | "needs_human" | "action_suggested" | "fix_accepted" | "fix_rejected" | "error";
  duration_ms: number;
  subject: Subject;
  demo: { mutant: Mutant | null; healer_run_id: string | null }; // set when a demo tool was used
  decisions: Decision[];            // QA: one per step (passed steps included); CI and verify: exactly 1
  alert: AlertRef | null;           // null when nothing needs a human or a suggestion
}

interface Subject {
  app?: string; flow_id?: string; url?: string;                     // qa, fix_gate
  repo?: string; run_url?: string; branch?: string; head_sha?: string; workflow?: string; // ci
  spec_name?: string;                                               // fix_gate
}

interface Decision {
  id: string;
  step_id: string | null;           // qa step id; null for ci and fix_gate
  title: string;                    // step name, or the CI job, or "Proposed test fix"
  risk_tier: RiskTier;
  status: "passed" | "triaged" | "not_run" | "error";
  classification: string | null;    // diagnosis only (AGENTS rule 2)
  diagnosis_reliable: boolean | null;
  confidence_score: number | null;  // 0-100, P(diagnosis)
  action_confidence: number | null; // 0-100
  recommended_action: Action;       // "pass" when the step simply passed
  summary: string;                  // one line from the backend
  stages: Stage[];                  // ordered; empty for a passed or not_run step
  engine: EngineDetails | null;     // null if the engine never ran
  reasoning_trace: string | null;   // verbatim engine text
  patch: Patch | null;
  ground_truth: GroundTruth | null; // demo only; reveal after the decision
}

interface Stage {
  name: string;                     // see table in section 1
  label: string;                    // human sentence, e.g. "Ask the LLM for a replacement element"
  zone: "ingestion" | "persistence" | "extraction" | "engine" | "remediation";
  kind: "collector" | "llm" | "rule" | "engine" | "policy" | "output";
  status: "ok" | "skipped" | "failed";
  duration_ms: number | null;
  llm: { source: "live" | "recorded"; model: string } | null;  // only for kind "llm"
  inputs: Record<string, unknown>;  // small, display-ready (no raw HTML, no full logs; trim to 2 KB)
  outputs: Record<string, unknown>; // validated values only, never LLM free text
  note: string | null;              // why it was skipped or failed
}

interface EngineDetails {           // evaluate_detailed() output, unchanged (docs/contracts/engine_io.md)
  group_states: Record<string, string | null>;
  contributions: Record<string, Record<string, number>>;
  missing_groups: string[];
  posterior: Record<string, number>;
  fit: number;                      // scalar geometric-mean likelihood from evaluate_detailed()
  diagnosis_reliability_reason: string | null;
  risk_tier: RiskTier;
  expected_loss: Record<string, number>;
  blocked: Record<string, string>;
  thresholds: Record<string, number>;
}

interface Patch { kind: "flow_selector" | "test_fix"; diff: string; applied: false; note: string }

interface GroundTruth {
  expected_cause?: string;          // operator's fixed label (mutant)
  benchmark_outcome?: "correct_heal" | "masked" | "fixme_or_removed" | "not_fixed"; // healer run
  source: string;                   // e.g. "results/healer_bench/.../runs.jsonl"
}

interface Mutant { app: string; step: string; operator: string; label: string; expected_cause: string }

interface AlertRef { id: string; severity: "action_needed" | "info"; sent: { channel: "slack"; at: string }[] }

interface Alert {
  id: string; run_id: string; severity: "action_needed" | "info"; title: string;
  slack: { text: string; blocks: unknown[] };     // Slack Block Kit
  pr_comment_markdown: string;                    // must contain confidence_score and reasoning_trace (rule 4)
  check_run: { conclusion: "action_required" | "neutral" | "success"; summary_markdown: string };
  sent: { channel: "slack"; at: string }[];
}

interface HealerRun {
  id: string;                       // e.g. "react__add_first__rename_throw"
  healer: string;                   // "Playwright healer via opencode · nemotron-3-ultra (free)"
  app: string; step: string; operator: string; split: "dev" | "test";
  patch_category: string;           // locator_only | wait_or_timeout | assertion_changed | test_removed_or_skipped | other | none
  diff: string;
  recorded_at: string;
  benchmark_outcome: GroundTruth["benchmark_outcome"]; // hide until after verify
}

interface Policy {                  // read-only, from weights.yaml
  domains: Record<Source, {
    status: string;                 // "fitted (ADR 007)" | "fitted, preliminary (E5)" | ...
    causes: string[]; actions: Record<string, string[]>;
    loss: Record<RiskTier, Record<string, Record<string, number>>>;
    unknown_pattern_floor: number;
  }>;
}

interface Health {
  ok: boolean; llm_mode: "live" | "fallback" | "replay";
  groq_key: boolean; github_token: boolean; slack_configured: boolean; webhook_secret: boolean;
  chromium: boolean; cache_entries: { relocation: number; ci_facts: number };
}
```

## 4. Endpoints

**Priorities:** P0 is required for the demo; P1 is wanted; P2 only if time allows.
**State:** **exists**, **extend** or **new**.

| # | P | Method and path | Request | Response | State and notes |
|---|---|---|---|---|---|
| 1 | P0 | `GET /api/runs?source=&limit=50` | none | `Run[]`, newest first; `decisions[].stages` and `engine` may be omitted | new; built on the `decisions` table plus a `runs` table |
| 2 | P0 | `GET /api/runs/{id}` | none | `Run` (full) | new |
| 3 | P0 | `GET /api/qa/mutants?app=` | none | `Mutant[]`, only validated mutants (`results/qa_benchmark/validation*.jsonl`) | new |
| 4 | P0 | `POST /api/qa/run` | `{ app, flow_id: "todomvc", mutant?: {step, operator}, risk_tier_override?: {step_id: RiskTier} }` | `Run` | new. Wraps the existing `run_flow` plus an in-process mutant server. The URL is always the local app. |
| 5 | P0 | `GET /api/healer/runs?app=&outcome=` | none | `HealerRun[]` | new; reads the exported patches (task S3) |
| 6 | P0 | `POST /api/verify/run` | `{ healer_run_id, risk_tier?: RiskTier }` | `Run` (`source: "fix_gate"`) | new. Re-runs the patched test live against the mutant and the baseline on the clean app; **no LLM**. Old `POST /api/verify` stays as is. |
| 7 | P0 | `GET /api/ci/cases` | none | `{id, repo, title, label_hidden: true}[]` | exists; hide `label` (ground truth goes in `Decision.ground_truth`) |
| 8 | P0 | `POST /api/ci/run` | `{ case_id }` | `Run` | extend. Corpus case; facts from the recorded cache (`llm.source: "recorded"`). |
| 9 | P1 | `POST /api/ci/triage` | `{ run_url }` | `Run` | extend. Live GitHub run; needs `GITHUB_TOKEN` (502 if GitHub fails). |
| 10 | P1 | `POST /api/ci/webhook` | GitHub `workflow_run` payload plus `X-Hub-Signature-256` | `202 {accepted, job_id, run_id}` | extend. Signature check unchanged (401, 400 as now); after storing the job, triage it in a background task → `Run` with `trigger: "webhook"` → Slack alert |
| 11 | P1 | `GET /api/alerts/{id}` | none | `Alert` | new |
| 12 | P1 | `POST /api/alerts/{id}/send` | `{ channel: "slack" }` | `Alert` | new; 503 if Slack is not configured |
| 13 | P1 | `GET /api/policy` | none | `Policy` | new |
| 14 | P0 | `GET /health` | none | `Health` | extend |
| 15 | P0 | `GET /api/{qa,ci,verify}/benchmark/latest` | none | report JSON (as now) | exists; feeds the Results page |
| 16 | P2 | `POST /api/healer/live` and `GET /api/jobs/{id}` | `{ app, step, operator }` | `{job_id}`, then `{state, progress, result: HealerRun}` | new. Live healer, about 30 free requests and 5 min; free models only (memory rule) |

**Dev wiring:**
- The API runs on `:8000` and Vite on `:5173`.
- Vite proxies `/api` and `/health` to `:8000`, so no CORS is needed.
- `make demo` serves `frontend/dist` from FastAPI on `:8000`.

## 5. Shazil: backend tasks (in order)

Each task ends with its check passing. Commit per task on `feature/backend`. No `Co-Authored-By` lines.

| ID | P | Task | Done when |
|---|---|---|---|
| S1 | P0 | **E5:** add `--write-weights` to `src/eval/ci_benchmark.py`, following `gate_fit.write_section`; fit on all 186 scored cases; header says "FITTED, preliminary: repo-grouped CV only, no independent test set". The `hand_tables` baseline must load `src/eval/baselines/hand_weights_2026-11-16.yaml` (identical C9 CI tables), so it stays a real baseline. | `make weights` passes; `make ci-bench` gives the same `hand_tables` numbers as before (harmful 13/186) |
| S2 | P0 | **Record/replay LLM layer:** move `CachingRelocator` (`src/eval/qa_benchmark.py:47`) and `CachingFactExtractor` (`src/eval/ci_benchmark.py:56`) into `src/llm_cache.py`. Mode `TRIAGECORE_LLM_MODE=live|fallback|replay` (default `live`; the demo uses `fallback`). Every LLM stage reports `llm.source`. A replay miss → the stage fails → escalate. | Unit tests for the three modes; with the network off, a recorded QA run and CI case give the same decision |
| S3 | P0 | **Export healer patches:** the 126 real runs' `artifacts/<healer>/<id>/patch.diff` (the code edit the AI healer made to the test file, which is **not** the CI labels) plus the spec before and after go into the tracked `results/healer_bench/patches/<id>/{before.spec.ts,after.spec.ts,patch.diff}`. Only runs whose patch changed something. They are small text files; the trace zips stay local. | Files committed; count printed per outcome |
| S4 | P0 | **Schemas and runs store:** add `src/api/schemas.py` (Pydantic, section 3) and a `runs` table. Adapters turn the existing outputs of `run_flow`, `run_case` and `run_and_verify` into `Run`, `Decision` and `Stage`, with zones per section 1. The internal functions and the CLI stay unchanged. | `tests/test_api_contract.py` validates one `Run` per source against the schema |
| S5 | P0 | **Endpoints 1–8, 14** | Contract tests pass; responses saved as `frontend/src/mocks/*.json` from real runs (replacing Abdul's hand mocks) |
| S6 | P0 | **`make demo`** (build the UI, serve it from the API) and **`make demo-check`** (health, Chromium, every demo case replays to its expected action) | Both pass on Abdul's laptop |
| S7 | P0 | **Demo cases:** choose them from real results and list them in `docs/demo_cases.md`, each with its id and the action measured in a rehearsal run. Needed:<br>• QA rename → heal<br>• QA regression → escalate<br>• the same evidence at high risk → escalate<br>• CI corpus case → rerun or auto-fix, plus one → escalate<br>• a verify case where the healer `masked` a bug → reject<br>• a verify case with `correct_heal` → accept<br>Record their LLM responses in `fallback` mode. | `make demo-check` lists all of them as OK |
| S8 | P1 | **Alerts:** endpoints 11–12, the Slack Block Kit message (decision, confidence, top evidence, link to the run in the UI), and `TRIAGECORE_SLACK_WEBHOOK_URL` in `.env.example`. A free Slack workspace is set up. | A real message arrives in the demo channel |
| S9 | P1 | **Webhook replay:** process stored jobs in a background task (endpoint 10); `scripts/replay_webhook.py <payload.json>` signs a stored real `workflow_run` payload with `GITHUB_WEBHOOK_SECRET` and POSTs it. Pick a run whose logs are in the facts cache. | Replay → `Run` with `trigger: "webhook"` appears in the inbox → Slack alert |
| S10 | P1 | Endpoints 9 and 13 | Contract tests pass |
| S11 | P1 | **Remove legacy API:** the `/api/legacy/*` routes and the `archive/poc` mount in `src/api/app.py` | `make test` passes |
| S12 | P2 | Live healer job (endpoint 16), real apps D1–D2, Docker | none |
| S13 | P0 | **Report sections** (with his agent): CI benchmark, healer benchmark, gate fitting and evaluation, plus the "as built" column of section 1. Numbers only from `results/`. | Sent to Abdul by checkpoint C3 |

## 6. Abdul: frontend and demo

**Setup:**
- Delete the old `frontend/`.
- Scaffold Vite, React and TypeScript in `frontend/`, add Tailwind and shadcn/ui.
- Keep the npm scripts `dev`, `build` and `lint`, so the Makefile still works.
- Update AGENTS.md: the `@config` rule no longer applies.
- Build against hand mocks typed from section 3; switch to the real API at checkpoint C2.

**Screens** follow DevOps conventions (ReportPortal launches, Currents runs, Datadog CI):
1. **Runs (inbox):**
   - a table with source icon, title, outcome badge, decisions needing a human, trigger and time
   - filters by source and outcome
2. **Run detail:**
   - a step list on the left, then the selected decision
   - **pipeline view grouped by the four diagram zones**, with stage cards showing inputs and outputs and an `LLM · live/recorded` badge
   - an engine panel: posterior bars, the evidence contributions table, an expected-loss bar per action (lowest highlighted), blocked actions with reasons
   - the patch diff, the reasoning trace (collapsible), a "Reveal ground truth" button
   - an alert preview with a "Send to Slack" button
3. **New run:** tabs for **QA** (app, then mutant menu, then run), **CI** (corpus case or run URL) and **Verify a fix** (recorded healer run with the healer's diff shown before running).
4. **Results:** QA, CI and healer/gate benchmark numbers from endpoint 15, labelled as benchmark.
5. **Policy:** read-only loss tables and fitted/provisional status (endpoint 13).
6. **Status strip:** `/health` (LLM mode, keys present, Slack). The demo pre-flight is shown here.

**Demo script (about 3–4 min):**
1. **QA (~1 min):** react · `add_first` · rename → heal with the suggested patch. Same step · regression mutant → escalate; show the expected loss.
2. **CI (~1 min):** run `scripts/replay_webhook.py` in a terminal → the run appears in the inbox → Slack alert arrives → open it and show the facts and the trace.
3. **Verify (~1.5 min):** a recorded healer run that **masked** a bug: its diff looks innocent; the engine **rejects** it; reveal ground truth. Then a genuine fix → accept. End on the benchmark line (healer hid 8/28 held-out bugs, gate accepted 0/28), opened from the Results page.

Fallbacks: `TRIAGECORE_LLM_MODE=replay` with the network off, and a screen recording of the full demo.

## 7. Timeline (T0 = contract frozen)

| Checkpoint | By | Abdul | Shazil |
|---|---|---|---|
| C1 | T+1 h | Scaffold, types and mocks; shell layout | S1, S3 done and pushed |
| C2 | T+5 h | Runs and Run detail on real API; New run page | S2, S4, S5 done; real mocks committed. **Abdul merges both branches into `feature/mvp`.** |
| C3 | T+8 h | Results and Policy; screenshots for the slides | S6, S7, S8, S9; report sections (S13) sent |
| C4 | T+10 h | Report and slides final; first full demo dry run | S10, S11; fixes from the dry run |
| C5 | T+12 h | Submit report and slides | `make verify` and `make demo-check` green; final commit |

**Cut list, applied in this order if a checkpoint slips:**
1. P2 tasks
2. Policy page
3. CI live run (endpoint 9)
4. Webhook replay (fall back to choosing a corpus case in the UI)
5. Slack send (fall back to the preview only)

Never cut: the stages view, `live`/`recorded` badges, ground truth hidden until revealed, escalate on failure.

## 8. Shared rules for both agents

- AGENTS.md rules hold. In particular:
  - no weight changes beyond S1
  - no invented numbers or labels
  - no LLM text in a decision
  - never commit `.env`
  - no `Co-Authored-By` lines
- Do not run healer or Groq-heavy jobs during the 24 h before the demo. OpenRouter: free models only; the
  $10 credit is never spent.
- Contract tests (`tests/test_api_contract.py`) are the referee: if UI and API disagree, the schema in
  section 3 wins.

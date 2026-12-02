# CI relabel: reviewer guide

59 CI failures in the benchmark have labels we no longer trust (a collector bug saved only the
runner header, so the original labeller never saw the real error). They are held out of every CI
result until a person labels them. A script has pre-filled a **suggestion** for each one from fixed
rules over GitHub data (no AI). You decide the label; the suggestion is only a starting point.

**Time:** about 1–2 hours. **You need:** a spreadsheet program and a browser.

## Before you start

- Do **not** open `results/ci_benchmark/` or run `make ci-bench` until you have finished. Those files
  show what TriageCore predicted; seeing them would bias your labels.
- Decide, with the owner, the two open rules below, and apply them the same way to every row.

## The four labels

| Label | Meaning | Typical evidence |
|---|---|---|
| `bug` | The project's own code (or tests, lint, types) is wrong; a developer must change code. | A test or lint error that the next commit fixed by editing source files. |
| `dependency` | A package version or lockfile change broke the build; the fix is in manifests/lockfiles. | Install/resolution errors; the fix touched only `package.json`, `uv.lock`, `requirements*.txt`, etc. |
| `flaky` | The same commit failed and later passed with no code change. | A rerun or a new run on the **same commit** passed. |
| `infra` | The CI environment failed: runner, network, disk, quota, rate limit, outage. | "Lost communication with the server", "no space left", HTTP 502/503, timeouts on downloads. |

## Open rules (owner decides once, before you start)

1. **Lint, format, type-check and pre-commit failures:** suggested `bug` (the code must change).
2. **PR-policy checks** (PR title, PR template/body, labels, review approval, changelog/NEWS entry,
   CLA): these are not about code at all. Either label them `bug` or **leave them blank** (blank =
   excluded from the benchmark). Recommended: leave blank, because no label fits.
3. **Dependabot's own updater crashing** (not a test failing on a Dependabot PR): `infra` if it is a
   tool/network failure, `dependency` if the error is about resolving a package.

## Steps

1. Open `results/ci_relabel_review.csv`. Useful columns, left to right:
   - `url`: the failed GitHub Actions run. Open it.
   - `failed_steps`, `last_error_lines`: what failed.
   - `current_label`: the old, untrusted label. Ignore it.
   - `suggested_label`, `suggestion_confidence` (`high` / `medium` / `low` / `none`),
     `suggested_rule`, `evidence`: what the rules found and why.
   - `fix_compare_url`: the diff between the failing commit and the next passing one, when found.
2. For each row:
   1. Read `failed_steps` and `last_error_lines`. If they are not enough, open `url` and read the
      failed step's log.
   2. If `fix_compare_url` is filled, open it and look at which files changed.
   3. Choose the label from the table above. Agree with the suggestion only if the evidence
      convinces you. Rows marked `low` or `none` need the most care.
   4. Fill the three human columns:
      - `new_label`: `bug`, `dependency`, `flaky` or `infra`, or leave blank to exclude the case.
      - `new_label_source`: one sentence of evidence in your own words, e.g. "Ruff failed on
        src/x.py; next commit fixed the import order." Required whenever `new_label` is filled.
      - `reviewer`: your name.
3. Save as CSV (same file name, same columns, UTF-8). Do not edit other columns.
4. Run, from the repo root:
   ```bash
   .venv/bin/python scripts/prefill_ci_labels.py apply
   ```
   It writes your label into each case's `tests/ci_corpus/<case>/case.yaml` with
   `label_reviewed_after_refetch: true` and your name, and lists any row it skipped and why.
5. Only now run `make ci-bench`. The labelled cases join the scored set.
6. Commit `results/ci_relabel_review.csv` and the changed `case.yaml` files.

## How the suggestions were made (for the viva)

Checked in the order R1, R2, R6, R5, R4, R3; the first that fires is suggested. Any disagreement
between rules sets confidence to `low`; agreement raises `medium` to `high`.

- **R1 flaky:** the same commit later passed in the same workflow.
- **R2 infra:** runner/network/disk/quota/rate-limit words in the failed step or error lines.
- **R6 dependabot:** the failed step is Dependabot's own updater.
- **R5 policy:** the failed step is a PR-policy check.
- **R4 lint:** the failed step is lint/format/type check/pre-commit.
- **R3 diff:** the next passing run on the same branch is at most 5 commits later, and the files
  changed are only manifests (`dependency`), only CI config (`infra`, low), only docs/changelog
  (`bug`, low, likely policy), or include code (`bug`).

Script: `scripts/prefill_ci_labels.py`. Raw GitHub evidence: `results/ci_relabel_evidence.json`.

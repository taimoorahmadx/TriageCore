# 7. Fitted QA Tables, Regression Mechanisms and the Mutation Benchmark

**Date:** 2026-11-17
**Status:** Accepted (supersedes the hand-set QA values of ADR 004; the decision rule is unchanged)

## Context
The QA likelihood tables were set by hand (2026-10-11) and evaluated on 22 team-written steps. The
project owner asked for an engine whose numbers do not rest on human guesses and whose success
rate is measured on more than a handful of cases. A careful look also showed the old evaluation
could not separate the engine from a simple rule.

## Decision
1. **Mutation benchmark.** A flow (`tests/flows/todomvc.yaml`) runs unchanged on independent
   open-source implementations of one app spec (TodoMVC, MIT). Operators
   (`src/eval/mutants.py`) break one step at a time in a known way: rename the class a selector
   uses (with its CSS), and optionally make the handler throw, do nothing, call a failing
   first-party API, fail to save after updating the UI, appear late, or emit background noise.
   The ground truth is fixed by the operator before any run. Each mutant is first replayed with
   an oracle relocator; mutants that do not behave as labelled are excluded, never relabelled.
2. **Fitted tables.** P(state | hidden state) is counted from benchmark evidence with add-one
   smoothing (`src/eval/qa_fit.py`); no hand-set starting values. Cause priors are uniform: the
   mix of mutant types is a design choice, not a real-world base rate.
3. **Regression mechanisms.** `likely_regression` is split into crash, silent, request and save
   mechanisms with their own tables (`mechanisms:` in `weights.yaml`); the decision uses their
   summed probability. Reason: with one regression class, naive Bayes multiplied symptoms that no
   regression shows together ("reached the result" from failed saves times "no error" from silent
   no-ops) and escalated clean renames.
4. **Background noise is uninformative.** Noise was only added to harmless dev mutants; fitting it
   would learn "no noise means a bug". Third-party request failures count as noise, first-party
   failures as runtime failures (`src/browser/runner.py`).
5. **Dev/test protocol.** Leave-one-app-out on the dev apps guided the design above. The tables
   were then frozen (fitted on all dev rows) and evaluated once on held-out apps and held-out
   operator combinations (noise on top of regressions) added afterwards.
6. **Costs stay policy.** The loss table is unchanged. The benchmark reports a trade-off curve
   (masked regressions vs needless escalations as the masking cost varies) instead of tuning it.

## Consequences
- The QA numbers in `weights.yaml` are reproducible from data: `make qa-fit` regenerates them.
- On the dev set the fitted engine masks no regression and decides every low- and medium-risk
  step correctly; at the high tier (masking cost 100) it escalates harmless renames, because about
  35 examples per mechanism cannot show P(regression) < 1%. A careful hand rule (`strict_rule`)
  matches the engine's accuracy on this benchmark; the engine's case rests on risk-aware
  decisions, probabilities with an exact trace, and tables learned rather than hand-written.
- Limits: one app spec, synthetic mutations, and an expected-state check supplied by the test
  author. Without it, a silent regression looks exactly like a harmless rename and the engine
  escalates both.
- The hand-set weights are kept in `src/eval/baselines/` as a comparison baseline.

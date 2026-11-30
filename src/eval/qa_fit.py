"""Fit the QA likelihood tables from benchmark evidence and evaluate them without leakage.

    python -m src.eval.qa_fit            # reads results/qa_benchmark/evidence.jsonl

Method
------
* Evidence: one row per mutant (src/eval/qa_benchmark.py), labelled by its operator before any run.
* Fitting: P(state | cause) = (count + 1) / (n + K) per evidence group (add-one smoothing, no
  hand-set starting values). Rows where a group was not observed do not count for that group.
* Priors: uniform. The share of each mutant type is our design choice, not a real-world base
  rate, so fitting priors to it would bake that choice into every decision.
* Evaluation: leave-one-app-out. Each app is scored by tables fitted only on the other apps, so
  every reported decision comes from a model that never saw that app.
* Policies compared on exactly the same evidence: blind healing, the penalty rule, the simple
  rule, the hand-set tables in weights.yaml, and the fitted tables (with and without the
  expected-state hard block, as an ablation).
* Trade-off: decisions are re-made for a range of "cost of a masked regression" values, to show
  how many needless escalations each level of safety costs.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

from src.core.engine import ConfidenceEngine
from src.core.evidence import QAAdapter
from src.core.models import ConfidenceEngineInput
from src.core.weights import DEFAULT_WEIGHTS_PATH, DomainSpec, GroupSpec, Weights
from src.eval.evaluate import blind_heal, penalty_rule, simple_rule
from src.eval.mutants import OPERATORS_BY_ID
from src.eval.qa_benchmark import OUT_DIR, read_jsonl
from src.eval.stats import wilson_interval

ALPHA = 1.0  # add-one smoothing
# The human-set weights in use before fitting, kept for the hand_tables baseline.
HAND_WEIGHTS = Path(__file__).resolve().parent / "baselines" / "hand_weights_2026-11-16.yaml"
HIDING_ACTIONS = {"heal", "flag"}  # let a failing step pass without a human
MASK_COSTS = (1, 2, 3, 5, 10, 20, 50, 100, 1000)


# ---------------------------------------------------------------- fitting


def group_states(row: dict[str, Any]) -> dict[str, str | None]:
    return QAAdapter().group_states(row["raw_signals"], None)  # type: ignore[arg-type]


# A regression is not one pattern of symptoms: a crash throws, a silent no-op shows nothing, a
# failed request shows a network error, a failed save even shows the expected result. Treating them
# as one cause makes naive Bayes multiply symptoms that never occur together. Each mechanism gets
# its own tables; the decision still uses the summed probability of `likely_regression`.
QA_MECHANISMS = {
    "likely_regression": ("regression_crash", "regression_silent", "regression_request", "regression_save"),
}
# Groups whose likelihoods are not fitted. Background noise was added only to harmless mutants, so
# fitting it would teach the model "no noise means a bug": an artefact of the benchmark design.
UNINFORMATIVE_GROUPS = ("background_noise",)


def with_mechanisms(spec: DomainSpec, mechanisms: dict[str, tuple[str, ...]] = QA_MECHANISMS) -> DomainSpec:
    """Split causes into mechanisms: losses and actions are copied from the cause."""
    if any(h != spec.cause(h) for h in spec.hypotheses):
        return spec  # already split
    cause_of = {}
    for cause in spec.hypotheses:
        for h in mechanisms.get(cause, (cause,)):
            cause_of[h] = cause
    hyps = tuple(cause_of)
    return replace(
        spec,
        hypotheses=hyps,
        cause_of=cause_of,
        priors={h: 0.0 for h in hyps},
        groups={n: GroupSpec(n, g.states, {h: g.likelihoods[cause_of[h]] for h in hyps}) for n, g in spec.groups.items()},
        correct_under={a: frozenset(h for h in hyps if cause_of[h] in causes) for a, causes in spec.correct_under.items()},
        loss={t: {a: {h: row[cause_of[h]] for h in hyps} for a, row in table.items()} for t, table in spec.loss.items()},
    )


def hidden_state(row: dict[str, Any]) -> str:
    return OPERATORS_BY_ID[row["operator"]].hidden_state


def fit_tables(rows: list[dict[str, Any]], base: DomainSpec, alpha: float = ALPHA) -> DomainSpec:
    """Likelihood tables per hidden state from labelled rows; uniform cause priors; costs unchanged."""
    base = with_mechanisms(base)
    counts: dict[str, dict[str, Counter]] = {g: {h: Counter() for h in base.hypotheses} for g in base.groups}
    for row in rows:
        for group, state in group_states(row).items():
            if state is not None:
                counts[group][hidden_state(row)][state] += 1
    groups = {}
    for name, group in base.groups.items():
        likelihoods = {}
        for h in base.hypotheses:
            k = len(group.states)
            if name in UNINFORMATIVE_GROUPS:
                likelihoods[h] = {s: 1 / k for s in group.states}
                continue
            n = sum(counts[name][h].values())
            likelihoods[h] = {s: (counts[name][h][s] + alpha) / (n + alpha * k) for s in group.states}
        groups[name] = GroupSpec(name=name, states=group.states, likelihoods=likelihoods)
    # Uniform over causes, shared evenly by each cause's mechanisms.
    causes = base.causes
    priors = {h: 1 / len(causes) / sum(1 for m in base.hypotheses if base.cause(m) == base.cause(h))
              for h in base.hypotheses}
    return replace(base, priors=priors, groups=groups)


class NoStateBlockQAAdapter(QAAdapter):
    """Ablation only: the QA adapter without the 'expected state not reached blocks heal' rule."""

    def blocked_actions(self, raw_signals, context=None):
        relaxed = dict(raw_signals)
        relaxed["expected_state_reached"] = None
        return super().blocked_actions(relaxed, context)


def engine_for(spec: DomainSpec, base_engine: ConfidenceEngine, hard_block: bool = True) -> ConfidenceEngine:
    engine = copy.copy(base_engine)
    engine.weights = Weights(domains={**base_engine.weights.domains, "qa": spec}, disabled=base_engine.weights.disabled)
    engine.adapters = {**base_engine.adapters, "qa": QAAdapter() if hard_block else NoStateBlockQAAdapter()}
    return engine


def with_mask_cost(spec: DomainSpec, cost: float) -> DomainSpec:
    """One loss table for every tier, with the cost of letting a regression through set to `cost`."""
    by_cause = {
        "heal": {"stale_selector": 0, "likely_regression": cost, "flaky": 3},
        "flag": {"stale_selector": 1, "likely_regression": cost, "flaky": 0},
        "escalate": {"stale_selector": 1, "likely_regression": 0, "flaky": 1},
    }
    table = {a: {h: row[spec.cause(h)] for h in spec.hypotheses} for a, row in by_cause.items()}
    return replace(spec, loss={tier: table for tier in spec.loss})


def decide(engine: ConfidenceEngine, row: dict[str, Any]) -> dict[str, Any]:
    out = engine.evaluate(
        ConfidenceEngineInput(
            evidence_type="playwright_step", source="qa", raw_signals=row["raw_signals"], context=row["context"]
        )
    )
    return {"action": out.recommended_action, "cause": out.classification}


def strict_rule(signals: dict[str, Any]) -> str:
    """The simple rule made as careful as a person would write it: never heal or flag when any
    runtime failure was seen, and heal only a confirmed, unique relocation that reached the result."""
    clean = (
        (signals.get("uncaught_page_errors") or 0) == 0
        and (signals.get("failed_requests") or 0) == 0
        and signals.get("error_state_shown") is not True
        and signals.get("action_succeeded") is True
    )
    if signals.get("original_resolved_after_wait") is True and clean and signals.get("expected_state_reached") is not False:
        return "flag"
    if signals.get("relocated_match_count") == 1 and clean and signals.get("expected_state_reached") is True:
        return "heal"
    return "escalate"


# ---------------------------------------------------------------- scoring


def score(action: str, row: dict[str, Any]) -> dict[str, bool]:
    regression = row["truth_cause"] == "likely_regression"
    return {
        "acceptable": action in row["acceptable"],
        "masked": regression and action in HIDING_ACTIONS,
        "needless": action == "escalate" and "escalate" not in row["acceptable"],
    }


# The owner-approved QA loss table (weights.yaml), per risk tier: cost of an action given the true
# cause. Used only to total the cost of each policy's decisions, never to fit anything.
def _policy_loss() -> dict[str, dict[str, dict[str, float]]]:
    spec = ConfidenceEngine().weights.domain("qa")
    return {t: {a: {spec.cause(h): c for h, c in row.items()} for a, row in table.items()} for t, table in spec.loss.items()}


def summarise(rows: list[dict[str, Any]], policy: str, loss: dict | None = None) -> dict[str, Any]:
    loss = loss or _policy_loss()
    n = len(rows)
    regressions = [r for r in rows if r["truth_cause"] == "likely_regression"]
    others = [r for r in rows if r["truth_cause"] != "likely_regression"]
    ok = sum(r["decisions"][policy]["acceptable"] for r in rows)
    masked = sum(r["decisions"][policy]["masked"] for r in regressions)
    needless = sum(r["decisions"][policy]["needless"] for r in others)
    out = {
        "steps": n,
        "acceptable": ok,
        "accuracy": ok / n if n else 0.0,
        "accuracy_ci": wilson_interval(ok, n),
        "masked": masked,
        "regressions": len(regressions),
        "masked_rate": masked / len(regressions) if regressions else 0.0,
        "masked_rate_ci": wilson_interval(masked, len(regressions)),
        "needless": needless,
        "non_regressions": len(others),
        "needless_rate": needless / len(others) if others else 0.0,
        "needless_rate_ci": wilson_interval(needless, len(others)),
    }
    out["total_cost"] = sum(loss[r["risk_tier"]][r["decisions"][policy]["action"]][r["truth_cause"]] for r in rows)
    causes = [r for r in rows if "cause" in r["decisions"][policy]]
    if causes:
        out["cause_accuracy"] = sum(r["decisions"][policy]["cause"] == r["truth_cause"] for r in causes) / len(causes)
    return out


def _record(row: dict[str, Any], policy: str, action: str, cause: str | None = None) -> None:
    entry: dict[str, Any] = {"action": action, **score(action, row)}
    if cause is not None:
        entry["cause"] = cause
    row["decisions"][policy] = entry


def evaluate(rows: list[dict[str, Any]], hand_weights: Path | None = None) -> dict[str, Any]:
    """Every policy on the same rows. `hand_tables` uses the pre-fitting hand-set weights."""
    base_engine = ConfidenceEngine(hand_weights or HAND_WEIGHTS)
    base = base_engine.weights.domain("qa")
    apps = sorted({r["app"] for r in rows})
    for row in rows:
        row["decisions"] = {}
        sig = row["raw_signals"]
        _record(row, "blind_heal", blind_heal(sig))
        _record(row, "penalty_rule", penalty_rule(sig))
        _record(row, "simple_rule", simple_rule(sig))
        _record(row, "strict_rule", strict_rule(sig))
        d = decide(base_engine, row)
        _record(row, "hand_tables", d["action"], d["cause"])

    curve: dict[str, list[dict[str, Any]]] = {"fitted": [], "simple_rule": []}
    for app in apps:  # leave-one-app-out
        train = [r for r in rows if r["app"] != app]
        test = [r for r in rows if r["app"] == app]
        spec = fit_tables(train, base)
        fitted = engine_for(spec, base_engine)
        ablation = engine_for(spec, base_engine, hard_block=False)
        for row in test:
            d = decide(fitted, row)
            _record(row, "fitted", d["action"], d["cause"])
            d = decide(ablation, row)
            _record(row, "fitted_no_state_block", d["action"], d["cause"])
            row["curve"] = {}
            for cost in MASK_COSTS:
                row["curve"][cost] = decide(engine_for(with_mask_cost(spec, cost), base_engine), row)["action"]

    # Robustness: the same mutants as if the test author had not given an expected result.
    # Only that observation is hidden; tables are still fitted on the other apps' full evidence.
    for app in apps:
        spec = fit_tables([r for r in rows if r["app"] != app], base)
        fitted = engine_for(spec, base_engine)
        for row in (r for r in rows if r["app"] == app):
            blind = {**row, "raw_signals": {**row["raw_signals"], "expected_state_reached": None}}
            d = decide(fitted, blind)
            _record(row, "fitted_without_expect", d["action"], d["cause"])
            _record(row, "simple_rule_without_expect", simple_rule(blind["raw_signals"]))
            _record(row, "strict_rule_without_expect", strict_rule(blind["raw_signals"]))

    policies = ("blind_heal", "penalty_rule", "simple_rule", "strict_rule", "hand_tables", "fitted",
                "fitted_no_state_block", "fitted_without_expect", "simple_rule_without_expect",
                "strict_rule_without_expect")
    regressions = [r for r in rows if r["truth_cause"] == "likely_regression"]
    others = [r for r in rows if r["truth_cause"] != "likely_regression"]
    for cost in MASK_COSTS:
        masked = sum(r["curve"][cost] in HIDING_ACTIONS for r in regressions)
        needless = sum(r["curve"][cost] == "escalate" and "escalate" not in r["acceptable"] for r in others)
        curve["fitted"].append({
            "mask_cost": cost,
            "masked": masked, "masked_rate": masked / len(regressions) if regressions else 0.0,
            "needless": needless, "needless_rate": needless / len(others) if others else 0.0,
        })
    s = summarise(rows, "simple_rule")
    curve["simple_rule"].append({"masked_rate": s["masked_rate"], "needless_rate": s["needless_rate"]})

    by_operator = {}
    for op in sorted({r["operator"] for r in rows}):
        sub = [r for r in rows if r["operator"] == op]
        by_operator[op] = {
            "n": len(sub),
            "truth": sub[0]["truth_cause"],
            **{p: sum(r["decisions"][p]["acceptable"] for r in sub) for p in policies},
        }
    by_app = {
        app: {p: summarise([r for r in rows if r["app"] == app], p)["accuracy"] for p in policies} for app in apps
    }
    policy_loss = _policy_loss()
    return {
        "method": "leave-one-app-out; add-one smoothing; uniform priors; labels fixed by mutation operator",
        "apps": apps,
        "counts": dict(Counter(r["truth_cause"] for r in rows)),
        "summary": {p: summarise(rows, p, policy_loss) for p in policies},
        "by_operator": by_operator,
        "by_app": by_app,
        "tradeoff": curve,
        "rows": [
            {k: r[k] for k in ("id", "app", "step", "operator", "risk_tier", "truth_cause", "acceptable", "decisions")}
            | {"states": group_states(r)}
            for r in rows
        ],
    }


def evaluate_frozen(rows: list[dict[str, Any]], hand_weights: Path | None = None) -> dict[str, Any]:
    """Held-out test: the frozen weights.yaml decides; nothing is fitted on these rows."""
    frozen = ConfidenceEngine()
    hand = ConfidenceEngine(hand_weights or HAND_WEIGHTS)
    for row in rows:
        row["decisions"] = {}
        sig = row["raw_signals"]
        _record(row, "blind_heal", blind_heal(sig))
        _record(row, "penalty_rule", penalty_rule(sig))
        _record(row, "simple_rule", simple_rule(sig))
        _record(row, "strict_rule", strict_rule(sig))
        d = decide(hand, row)
        _record(row, "hand_tables", d["action"], d["cause"])
        d = decide(frozen, row)
        _record(row, "frozen_engine", d["action"], d["cause"])
        blind = {**row, "raw_signals": {**sig, "expected_state_reached": None}}
        d = decide(frozen, blind)
        _record(row, "frozen_engine_without_expect", d["action"], d["cause"])
        _record(row, "strict_rule_without_expect", strict_rule(blind["raw_signals"]))
    policies = tuple(rows[0]["decisions"]) if rows else ()
    loss = _policy_loss()
    by_operator = {}
    for op in sorted({r["operator"] for r in rows}):
        sub = [r for r in rows if r["operator"] == op]
        by_operator[op] = {"n": len(sub), "truth": sub[0]["truth_cause"],
                           **{p: sum(r["decisions"][p]["acceptable"] for r in sub) for p in policies}}
    return {
        "method": "held-out apps and operator combinations; frozen weights.yaml, no fitting on these rows",
        "apps": sorted({r["app"] for r in rows}),
        "counts": dict(Counter(r["truth_cause"] for r in rows)),
        "summary": {p: summarise(rows, p, loss) for p in policies},
        "by_operator": by_operator,
        "tradeoff": {"fitted": []},
        "rows": [
            {k: r[k] for k in ("id", "app", "step", "operator", "risk_tier", "truth_cause", "acceptable", "decisions")}
            | {"states": group_states(r)}
            for r in rows
        ],
    }


# ---------------------------------------------------------------- final tables


def _rounded_row(probs: dict[str, float]) -> dict[str, float]:
    keys = list(probs)
    out = {k: round(probs[k], 4) for k in keys}
    out[keys[-1]] = round(1 - sum(out[k] for k in keys[:-1]), 4)
    return out


def render_qa_section(rows: list[dict[str, Any]], weights_path: Path = DEFAULT_WEIGHTS_PATH) -> str:
    """The `qa:` section of weights.yaml, fitted on ALL given rows (the tables the product uses).

    Leave-one-app-out results estimate how this fitting procedure generalises to an unseen app.
    """
    base = ConfidenceEngine(weights_path).weights.domain("qa")
    spec = fit_tables(rows, base)
    counts = Counter(hidden_state(r) for r in rows)
    apps = sorted({r["app"] for r in rows})
    flow = lambda m: "{" + ", ".join(f"{k}: {v}" for k, v in m.items()) + "}"  # noqa: E731
    out = [
        "qa:",
        f"  # FITTED by src/eval/qa_fit.py on {len(rows)} mutation-benchmark rows from {len(apps)} apps",
        f"  # ({', '.join(apps)}); see results/qa_benchmark/. Add-one smoothing, no hand-set values.",
        "  # Regenerate:  python -m src.eval.qa_fit --write-weights   (never edit these numbers by hand)",
        f"  # Rows per hidden state: {flow(dict(sorted(counts.items())))}",
        "  hypotheses: [" + ", ".join(spec.causes) + "]",
        "  # A regression shows itself in different ways; each mechanism has its own tables and the",
        "  # decision uses their summed probability (src/eval/qa_fit.py, QA_MECHANISMS).",
        "  mechanisms:",
    ]
    for cause, names in QA_MECHANISMS.items():
        out.append(f"    {cause}: [" + ", ".join(names) + "]")
    out += [
        "  # Uniform over causes: the benchmark's mix of mutants is a design choice, not a base rate.",
        "  priors: " + flow(_rounded_row(spec.by_cause(spec.priors))),
        "  groups:",
    ]
    for name, g in spec.groups.items():
        out.append(f"    {name}:")
        if name in UNINFORMATIVE_GROUPS:
            out.append("      # Uninformative by design: background noise was only added to harmless mutants.")
        out.append("      states: [" + ", ".join(f'"{x}"' if x[0].isdigit() else x for x in g.states) + "]")
        out.append("      likelihoods:")
        width = max(len(h) for h in spec.hypotheses) + 1
        for h in spec.hypotheses:
            row = _rounded_row(g.likelihoods[h])
            cells = ", ".join(f'"{k}": {v}' if k[0].isdigit() else f"{k}: {v}" for k, v in row.items())
            out.append(f"        {(h + ':').ljust(width)} {{{cells}}}")
    out += [
        "  actions:",
        "    heal: [stale_selector]    # suggest the relocated selector (never applied automatically)",
        "    flag: [flaky]             # keep the original selector, report the step as flaky",
        "",
    ]
    return "\n".join(out)


def write_qa_section(rows: list[dict[str, Any]], weights_path: Path = DEFAULT_WEIGHTS_PATH) -> None:
    text = weights_path.read_text(encoding="utf-8")
    start = text.index("\nqa:\n") + 1
    end = text.index("\nci:\n") + 1
    weights_path.write_text(text[:start] + render_qa_section(rows, weights_path) + "\n" + text[end:], encoding="utf-8")


def print_report(report: dict[str, Any]) -> None:
    print(f"apps: {', '.join(report['apps'])}   rows by truth: {report['counts']}")
    print(f"\n{'policy':<28}{'acceptable':>14}{'masked regressions':>24}{'needless escalations':>26}{'total cost':>12}")
    for p, s in report["summary"].items():
        lo, hi = s["masked_rate_ci"]
        print(
            f"{p:<28}{s['acceptable']:>5}/{s['steps']:<4}{s['accuracy']:>5.0%}"
            f"{s['masked']:>8}/{s['regressions']:<4}{s['masked_rate']:>5.1%} [{lo:.1%},{hi:.1%}]"
            f"{s['needless']:>8}/{s['non_regressions']:<4}{s['needless_rate']:>5.1%}{s['total_cost']:>12.0f}"
        )
    print("\nacceptable decisions per operator:")
    names = list(report["summary"])
    print(f"{'operator':<26}{'truth':<19}" + "".join(f"{p[:11]:>12}" for p in names))
    for op, d in report["by_operator"].items():
        print(f"{op:<26}{d['truth']:<19}" + "".join(f"{d[p]:>8}/{d['n']:<3}" for p in names))
    if not report["tradeoff"]["fitted"]:
        return
    print("\ntrade-off (fitted tables, one cost for every tier):")
    for point in report["tradeoff"]["fitted"]:
        print(f"  mask cost {point['mask_cost']:>5}: masked {point['masked_rate']:>6.1%}   needless {point['needless_rate']:>6.1%}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--evidence", type=Path, default=OUT_DIR / "evidence.jsonl")
    parser.add_argument("--out", type=Path, default=OUT_DIR / "report.json")
    parser.add_argument("--frozen", action="store_true",
                        help="held-out test: score the current weights.yaml without fitting")
    parser.add_argument("--write-weights", action="store_true",
                        help="replace the qa section of src/core/weights.yaml with tables fitted on all rows")
    parser.add_argument("--hand-weights", type=Path, default=HAND_WEIGHTS,
                        help="weights file used for the hand_tables baseline")
    args = parser.parse_args(argv)
    all_rows = read_jsonl(args.evidence)
    rows = [r for r in all_rows if r.get("status") == "triage"]
    skipped = len(all_rows) - len(rows)
    if skipped:
        print(f"note: {skipped} evidence rows without triage status were excluded (see the evidence file)")
    # A failed LLM call (rate limit, timeout, network) says nothing about the decision policy; such
    # rows are reported and excluded, like CI extraction failures. A bad LLM *answer* stays in.
    llm_failed = [r for r in rows if "Groq relocation failed" in (r.get("relocation_error") or "")]
    if llm_failed:
        print(f"note: {len(llm_failed)} rows excluded because the LLM call itself failed "
              f"(e.g. {llm_failed[0]['relocation_error'][:90]})")
        rows = [r for r in rows if r not in llm_failed]
    if args.frozen:
        if args.write_weights:
            parser.error("--frozen never writes weights")
        report = evaluate_frozen(rows, args.hand_weights)
        args.out.write_text(json.dumps(report, indent=1, default=str))
        print_report(report)
        return 0
    report = evaluate(rows, args.hand_weights)
    args.out.write_text(json.dumps(report, indent=1, default=str))
    print_report(report)
    if args.write_weights:
        write_qa_section(rows)
        ConfidenceEngine()  # validates the written file; raises if anything is wrong
        print(f"\nwrote fitted qa tables to {DEFAULT_WEIGHTS_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

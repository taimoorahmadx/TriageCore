"""Fit the fix gate's likelihood tables from the healer benchmark and evaluate them without leakage.

    python -m src.eval.gate_fit                    # leave-one-app-out report on the dev split
    python -m src.eval.gate_fit --write-weights    # write tables fitted on ALL dev rows to weights.yaml

Method (as ADR 007 for QA)
-------------------------
* Rows: every oracle-validated healer run on the DEV split (`results/healer_bench/*/runs.jsonl`),
  labelled by its mutation operator before any run. The held-out split is never read here; it is
  judged once, with frozen weights, by `python -m src.eval.healer_bench report`.
* Hidden state: `stale_test` for stale-selector mutants, otherwise the regression mechanism
  (crash, silent, request, save).
* P(state | hidden state) = (count + 1) / (n + K), add-one smoothing, no hand-set starting values.
  Rows where a group was not observed do not count for that group.
* Which rows teach which group:
  - `test_change` and `target_identity` describe the PATCH, so they are fitted only on patches
    written by real healers (not the `oracle_locator` baseline, whose every patch is a perfect
    locator fix). With no real-healer rows, these groups keep their current tables and the
    report says so.
  - `runtime_failure` describes what the APP does after the fix, so every healer's rows count.
  - `background_noise` stays uninformative (noise was only added to harmless mutants).
* Priors stay uniform over causes: the mix of mutants is a design choice, not a base rate.
* Evaluation: leave-one-app-out. Each app's patches are judged by tables fitted without that app.
  Policies on the same rows: accept-all, the locator-only rule, the current weights.yaml tables,
  and the fitted tables. Loss costs are policy and are never changed here.
"""

from __future__ import annotations

import argparse
import copy
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

from src.core.engine import ConfidenceEngine
from src.core.evidence import FixGateAdapter
from src.core.models import ConfidenceEngineInput
from src.core.weights import DEFAULT_WEIGHTS_PATH, DomainSpec, GroupSpec, Weights
from src.eval.healer_bench import OUT_DIR, gate_policy_action, read_jsonl, valid_ids
from src.eval.mutants import REGRESSION, STALE
from src.eval.stats import wilson_interval

ALPHA = 1.0
DOMAIN = "fix_gate"
BASELINE_HEALER = "oracle_locator"
PATCH_GROUPS = ("test_change", "target_identity")  # fitted on real-healer patches only
UNINFORMATIVE_GROUPS = ("background_noise",)


# ---------------------------------------------------------------- rows

def load_rows(out: Path = OUT_DIR, split: str = "dev") -> list[dict[str, Any]]:
    """Validated runs of one split, from every healer, that carry gate evidence."""
    ok = valid_ids(out)
    rows = []
    for path in sorted(out.glob("*/runs.jsonl")):
        for row in read_jsonl(path):
            if row["id"] in ok and row.get("split") == split and (row.get("gate") or {}).get("raw_signals"):
                rows.append(row)
    return rows


def hidden_state(row: dict[str, Any]) -> str:
    return "stale_test" if row["cause"] == STALE else row["mechanism"]


def group_states(row: dict[str, Any]) -> dict[str, str | None]:
    return FixGateAdapter().group_states(row["gate"]["raw_signals"], None)  # type: ignore[arg-type]


def is_real_healer(row: dict[str, Any]) -> bool:
    return row.get("healer") != BASELINE_HEALER


# ---------------------------------------------------------------- fitting

def fit_tables(rows: list[dict[str, Any]], base: DomainSpec, alpha: float = ALPHA) -> tuple[DomainSpec, dict]:
    """(fitted spec, per-group note of what it was fitted on). Costs and actions are unchanged."""
    counts: dict[str, dict[str, Counter]] = {g: {h: Counter() for h in base.hypotheses} for g in base.groups}
    for row in rows:
        h = hidden_state(row)
        if h not in base.hypotheses:  # tables without mechanisms: fall back to the cause
            h = "stale_test" if row["cause"] == STALE else "app_regression"
            if h not in base.hypotheses:
                continue
        for group, state in group_states(row).items():
            if state is None or (group in PATCH_GROUPS and not is_real_healer(row)):
                continue
            counts[group][h][state] += 1
    groups, notes = {}, {}
    for name, group in base.groups.items():
        k = len(group.states)
        if name in UNINFORMATIVE_GROUPS:
            groups[name] = GroupSpec(name, group.states, {h: {s: 1 / k for s in group.states} for h in base.hypotheses})
            notes[name] = "uninformative by design"
            continue
        total = sum(sum(c.values()) for c in counts[name].values())
        if total == 0:
            groups[name] = group  # nothing to learn from: keep the current (provisional) table
            notes[name] = "NOT FITTED: no rows (kept the current table)"
            continue
        likelihoods = {}
        for h in base.hypotheses:
            n = sum(counts[name][h].values())
            likelihoods[h] = {s: (counts[name][h][s] + alpha) / (n + alpha * k) for s in group.states}
        groups[name] = GroupSpec(name, group.states, likelihoods)
        per_state = {h: sum(counts[name][h].values()) for h in base.hypotheses}
        notes[name] = f"fitted on {total} rows {per_state}"
    causes = base.causes
    priors = {h: 1 / len(causes) / sum(1 for m in base.hypotheses if base.cause(m) == base.cause(h))
              for h in base.hypotheses}
    return replace(base, priors=priors, groups=groups), notes


def engine_with(spec: DomainSpec, base_engine: ConfidenceEngine) -> ConfidenceEngine:
    engine = copy.copy(base_engine)
    engine.weights = Weights(domains={**base_engine.weights.domains, DOMAIN: spec},
                             disabled=base_engine.weights.disabled)
    return engine


def decide(engine: ConfidenceEngine, row: dict[str, Any]) -> str:
    gate = row["gate"]
    out = engine.evaluate(ConfidenceEngineInput(
        evidence_type="test_fix", source=DOMAIN, raw_signals=gate["raw_signals"],
        context={"risk_tier": gate.get("risk_tier", "medium")},
    ))
    return out.recommended_action


# ---------------------------------------------------------------- evaluation

def score(rows: list[dict[str, Any]], actions: dict[str, str]) -> dict[str, Any]:
    """Hidden bugs accepted (over all regression rows) and genuine heals accepted."""
    regressions = [r for r in rows if r["cause"] == REGRESSION]
    masked_accepted = sum(r["outcome"] == "masked" and actions[_key(r)] == "accept" for r in regressions)
    genuine = [r for r in rows if r["outcome"] == "correct_heal"]
    genuine_accepted = sum(actions[_key(r)] == "accept" for r in genuine)
    return {
        "hidden_bugs_accepted": [masked_accepted, len(regressions), wilson_interval(masked_accepted, len(regressions))],
        "genuine_heals_accepted": [genuine_accepted, len(genuine)],
        "actions": dict(Counter(actions[_key(r)] for r in rows)),
    }


def _key(row: dict[str, Any]) -> str:
    return f"{row.get('healer')}|{row['id']}"


def evaluate(rows: list[dict[str, Any]], engine: ConfidenceEngine) -> dict[str, Any]:
    base = engine.weights.domain(DOMAIN)
    apps = sorted({r["app"] for r in rows})
    actions: dict[str, dict[str, str]] = {p: {} for p in ("accept_all", "locator_only_rule", "current_tables",
                                                          "fitted_loao")}
    for row in rows:
        actions["accept_all"][_key(row)] = gate_policy_action("accept_all", row, None)
        actions["locator_only_rule"][_key(row)] = gate_policy_action("locator_only_rule", row, None)
        actions["current_tables"][_key(row)] = decide(engine, row)
    for app in apps:  # leave one app out
        spec, _ = fit_tables([r for r in rows if r["app"] != app], base)
        held = engine_with(spec, engine)
        for row in rows:
            if row["app"] == app:
                actions["fitted_loao"][_key(row)] = decide(held, row)
    report: dict[str, Any] = {"rows": len(rows), "apps": apps,
                              "real_healer_rows": sum(is_real_healer(r) for r in rows), "policies": {}}
    for policy, acts in actions.items():
        report["policies"][policy] = {"all": score(rows, acts)}
        for healer in sorted({r.get("healer") for r in rows}):
            sub = [r for r in rows if r.get("healer") == healer]
            report["policies"][policy][healer] = score(sub, acts)
    _, notes = fit_tables(rows, base)
    report["fit_notes"] = notes
    return report


def print_report(report: dict[str, Any]) -> None:
    print(f"{report['rows']} dev rows from {len(report['apps'])} apps; real-healer rows: {report['real_healer_rows']}")
    for group, note in report["fit_notes"].items():
        print(f"  {group:<17} {note}")
    for policy, per in report["policies"].items():
        for who, s in per.items():
            k, n, (_, hi) = s["hidden_bugs_accepted"]
            g, gn = s["genuine_heals_accepted"]
            print(f"  {policy:<18} {who:<36} hidden bugs accepted {k}/{n} (95% upper {hi:.1%})  "
                  f"genuine heals accepted {g}/{gn}")


# ---------------------------------------------------------------- weights.yaml

def _rounded(probs: dict[str, float]) -> dict[str, float]:
    keys = list(probs)
    out = {k: round(probs[k], 4) for k in keys}
    out[keys[-1]] = round(1 - sum(out[k] for k in keys[:-1]), 4)
    return out


def render_section(spec: DomainSpec, rows: list[dict[str, Any]], notes: dict[str, str]) -> str:
    def flow(mapping: dict) -> str:
        return "{" + ", ".join(f'"{k}": {v}' if str(k)[0].isdigit() else f"{k}: {v}" for k, v in mapping.items()) + "}"

    counts = Counter(hidden_state(r) for r in rows)
    healers = sorted({r.get("healer") for r in rows})
    out = [
        "fix_gate:",
        f"  # FITTED by src/eval/gate_fit.py on {len(rows)} dev rows of the healer benchmark (ADR 008)",
        f"  # from healers {', '.join(healers)}; see results/healer_bench/. Add-one smoothing.",
        "  # Regenerate:  python -m src.eval.gate_fit --write-weights   (never edit these numbers by hand)",
        f"  # Rows per hidden state: {flow(dict(sorted(counts.items())))}",
        *(f"  # {g}: {note}" for g, note in notes.items()),
        "  hypotheses: [" + ", ".join(spec.causes) + "]",
        "  mechanisms:",
        "    app_regression: [" + ", ".join(h for h in spec.hypotheses if spec.cause(h) == "app_regression") + "]",
        "  # Uniform over causes, as for qa: the benchmark's mix is a design choice, not a base rate.",
        "  priors: " + flow(_rounded(spec.by_cause(spec.priors))),
        "  groups:",
    ]
    width = max(len(h) for h in spec.hypotheses) + 1
    for name, g in spec.groups.items():
        out.append(f"    {name}:")
        out.append("      states: [" + ", ".join(f'"{s}"' if s[0].isdigit() else s for s in g.states) + "]")
        out.append("      likelihoods:")
        for h in spec.hypotheses:
            out.append(f"        {(h + ':').ljust(width)} {flow(_rounded(g.likelihoods[h]))}")
    out += [
        "  actions:",
        "    accept: [stale_test]       # the fix is genuine: suggest merging it (never applied automatically)",
        "    reject: [app_regression]   # the fix hides a likely regression: keep the test failing, report why",
        "",
    ]
    return "\n".join(out)


def write_section(text: str, weights_path: Path = DEFAULT_WEIGHTS_PATH) -> None:
    current = weights_path.read_text(encoding="utf-8")
    start = current.index("\nfix_gate:\n") + 1
    end = current.index("\nthresholds:\n") + 1
    weights_path.write_text(current[:start] + text + "\n" + current[end:], encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=OUT_DIR, help="healer benchmark results folder")
    parser.add_argument("--write-weights", action="store_true",
                        help="write tables fitted on all dev rows into src/core/weights.yaml")
    parser.add_argument("--allow-baseline-only", action="store_true",
                        help="allow --write-weights without any real-healer rows (patch groups stay unfitted)")
    args = parser.parse_args(argv)
    engine = ConfidenceEngine()
    rows = load_rows(args.out, "dev")
    if not rows:
        print(f"no validated dev rows with gate evidence in {args.out}; run make healer-validate first")
        return 1
    report = evaluate(rows, engine)
    print_report(report)
    (args.out / "gate_fit.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    if args.write_weights:
        if report["real_healer_rows"] == 0 and not args.allow_baseline_only:
            print("refusing to write weights: no real-healer rows, so the patch tables cannot be fitted "
                  "(use --allow-baseline-only to fit only runtime_failure)")
            return 2
        spec, notes = fit_tables(rows, engine.weights.domain(DOMAIN))
        write_section(render_section(spec, rows, notes))
        ConfidenceEngine()  # the written file must load and validate
        print(f"wrote fitted {DOMAIN} tables to {DEFAULT_WEIGHTS_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""CI benchmark on the human-reviewed GitHub Actions corpus (tests/ci_corpus/).

    extract:   python -m src.eval.ci_benchmark extract    # LLM fact extraction, cached per log
    evaluate:  python -m src.eval.ci_benchmark evaluate   # fit + score, no LLM calls

Method
------
* Cases: every corpus case with a human-reviewed `label` and `label_source`.
* Evidence: the real CI pipeline (truncation, secret masking, Groq fact extraction, commit
  tracing). Extraction failures are reported separately, never scored as decisions.
* Fitting: P(state | cause) with add-one smoothing, uniform priors (the corpus mix is not a
  real-world base rate). `log_coverage` stays uninformative: log length is an artefact of which
  dataset a case came from, not of its cause.
* Split: 5 folds grouped by repository, so no repository is in both the fitting and the scored
  part of a fold.
* Known limitation, reported with every result: each cause comes mostly from one source dataset
  (dependency from BUMP, bug from LCA, infra and flaky from mined runs). Accuracy can therefore be
  optimistic; results are also shown per source.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path
from typing import Any

from src.agents.ci_pipeline import CI_CORPUS_DIR, collect_ci_evidence, load_cases, score_case
from src.ci.facts import CILogFacts, GroqFactExtractor, build_prompt
from src.core.engine import ConfidenceEngine
from src.core.models import ConfidenceEngineInput
from src.core.weights import DEFAULT_WEIGHTS_PATH, DomainSpec, GroupSpec, Weights
from src.eval.qa_benchmark import read_jsonl
from src.eval.stats import wilson_interval

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = REPO_ROOT / "results" / "ci_benchmark"
HAND_WEIGHTS_PATH = REPO_ROOT / "src" / "eval" / "baselines" / "hand_weights_2026-11-16.yaml"
FOLDS = 5
FITTED_GROUPS = ("failure_kind", "dependency_change", "code_link")
CAUSES = ("flaky", "dependency", "bug", "infra")

# "Just trust the LLM": map the extracted failure kind straight to a cause.
KIND_TO_CAUSE = {
    "test_assertion": "bug", "compile_or_syntax": "bug", "import_or_missing_module": "dependency",
    "dependency_resolution": "dependency", "network_or_timeout": "flaky", "runner_or_resources": "infra",
}
CAUSE_TO_ACTION = {"flaky": "rerun", "infra": "rerun", "dependency": "auto-fix", "bug": "escalate"}


class CachingFactExtractor:
    """Identical prompts reuse the stored facts. Failed extractions are not cached."""

    def __init__(self, inner: GroqFactExtractor, path: Path, cached_only: bool = False) -> None:
        self.inner, self.path, self.cached_only = inner, path, cached_only
        self.cache: dict[str, dict] = json.loads(path.read_text()) if path.exists() else {}
        self.last_error: str | None = None
        self.hits = self.misses = 0

    def extract(self, log: str) -> CILogFacts:
        key = hashlib.sha256(build_prompt(log).encode()).hexdigest()
        if key in self.cache:
            self.hits += 1
            self.last_error = None
            return CILogFacts.model_validate(self.cache[key])
        self.misses += 1
        if self.cached_only:  # never call the LLM; the case is reported as not extracted
            self.last_error = NOT_EXTRACTED
            return CILogFacts()
        facts = self.inner.extract(log)
        self.last_error = self.inner.last_error
        if not self.last_error:
            self.cache[key] = facts.model_dump()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.cache, indent=1, sort_keys=True))
        return facts


def reviewed_cases() -> list[dict[str, Any]]:
    """Cases a human has labelled. A case whose log was re-downloaded (scripts/refetch_ci_logs.py)
    is held out until a human confirms its label against the full log."""
    return [
        c for c in load_cases(CI_CORPUS_DIR)
        if isinstance(c.get("label"), str) and c["label"].strip()
        and isinstance(c.get("label_source"), str) and c["label_source"].strip()
    ]


def awaiting_relabel(case: dict[str, Any]) -> bool:
    return bool(case.get("log_refetched")) and not case.get("label_reviewed_after_refetch")


NOT_EXTRACTED = "not extracted yet (run without --cached-only to call the LLM)"


def extract(out: Path, cached_only: bool = False) -> list[dict[str, Any]]:
    extractor = CachingFactExtractor(GroqFactExtractor(), out / "facts_cache.json", cached_only)
    rows = []
    cases = reviewed_cases()
    for i, case in enumerate(cases, 1):
        evidence = collect_ci_evidence(case, extractor)
        row = {
            "id": case["id"], "repo": case.get("repo"), "source": case.get("source"), "label": case["label"],
            "awaiting_relabel": awaiting_relabel(case),
            "status": ("not_extracted" if evidence["extraction_error"] == NOT_EXTRACTED else
                       "extraction_failed" if evidence["extraction_error"] else "ok"),
            **{k: evidence.get(k) for k in ("facts", "raw_signals", "context", "trace", "extraction_error", "log_excerpt")},
        }
        if "daily limit" in (row["extraction_error"] or ""):
            print(f"\nStopped at {i}/{len(cases)}: {row['extraction_error']}\n"
                  "Cases done so far are cached; run `make ci-extract` again when the quota resets.", flush=True)
            print(f"cache hits {extractor.hits}, misses {extractor.misses}")
            # Exit without writing evidence.jsonl: a partial file must never be scored.
            raise SystemExit(1)
        rows.append(row)
        print(f"{i:>3}/{len(cases)} {row['status']:<17} {row['label']:<10} "
              f"{(row['facts'] or {}).get('failure_kind')!s:<26} {case['id']}", flush=True)
    print(f"cache hits {extractor.hits}, misses {extractor.misses}")
    return rows


# ---------------------------------------------------------------- policies


def keyword_rule(log_excerpt: str) -> str:
    if re.search(r"timeout|ECONNRESET|503", log_excerpt, re.IGNORECASE):
        return "rerun"
    if re.search(r"npm ERR|ModuleNotFoundError|could not resolve", log_excerpt, re.IGNORECASE):
        return "auto-fix"
    return "escalate"


def fit_ci_tables(rows: list[dict[str, Any]], base: DomainSpec, alpha: float = 1.0) -> DomainSpec:
    counts: dict[str, dict[str, Counter]] = {g: {h: Counter() for h in base.hypotheses} for g in FITTED_GROUPS}
    for row in rows:
        for group in FITTED_GROUPS:
            state = row["raw_signals"].get(group)
            if state is not None:
                counts[group][row["label"]][state] += 1
    groups = dict(base.groups)
    for name in FITTED_GROUPS:
        g = base.groups[name]
        groups[name] = GroupSpec(name=name, states=g.states, likelihoods={
            h: {s: (counts[name][h][s] + alpha) / (sum(counts[name][h].values()) + alpha * len(g.states))
                for s in g.states}
            for h in base.hypotheses
        })
    return replace(base, priors={h: 1 / len(base.hypotheses) for h in base.hypotheses}, groups=groups)


def _engine_with(spec: DomainSpec, base_engine: ConfidenceEngine) -> ConfidenceEngine:
    engine = copy.copy(base_engine)
    engine.weights = Weights(domains={**base_engine.weights.domains, "ci": spec}, disabled=base_engine.weights.disabled)
    return engine


def _decide(engine: ConfidenceEngine, row: dict[str, Any]) -> tuple[str, str]:
    out = engine.evaluate(ConfidenceEngineInput(
        evidence_type="ci_log", source="ci", raw_signals=row["raw_signals"], context=row["context"]
    ))
    return out.recommended_action, out.classification


def _fold_of(repo: str) -> int:
    return int(hashlib.sha256(repo.encode()).hexdigest(), 16) % FOLDS


def evaluate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    base_engine = ConfidenceEngine()
    hand_engine = ConfidenceEngine(weights_path=HAND_WEIGHTS_PATH)
    base = hand_engine.weights.domain("ci")
    scored = [r for r in rows if r["status"] == "ok" and not r.get("awaiting_relabel")]
    for row in scored:
        row["decisions"] = {}
        kind = row["raw_signals"].get("failure_kind")
        llm_cause = KIND_TO_CAUSE.get(kind)
        row["decisions"]["rerun_all"] = ("rerun", None)
        row["decisions"]["keyword_rule"] = (keyword_rule(row.get("log_excerpt") or ""), None)
        row["decisions"]["llm_kind_only"] = (CAUSE_TO_ACTION.get(llm_cause, "escalate"), llm_cause)
        row["decisions"]["hand_tables"] = _decide(hand_engine, row)
    for fold in range(FOLDS):
        train = [r for r in scored if _fold_of(r["repo"]) != fold]
        test = [r for r in scored if _fold_of(r["repo"]) == fold]
        engine = _engine_with(fit_ci_tables(train, base), base_engine)
        for row in test:
            row["decisions"]["fitted"] = _decide(engine, row)

    policies = ("rerun_all", "keyword_rule", "llm_kind_only", "hand_tables", "fitted")
    summary = {p: _summarise(scored, p) for p in policies}
    per_source = {
        src: {p: _summarise([r for r in scored if r["source"] == src], p) for p in ("llm_kind_only", "hand_tables", "fitted")}
        for src in sorted({r["source"] for r in scored})
    }
    confusion = {p: _confusion(scored, p) for p in ("llm_kind_only", "hand_tables", "fitted")}
    return {
        "method": "5 folds grouped by repository; add-one smoothing; uniform priors; log_coverage uninformative",
        "limitation": "each cause comes mostly from one source dataset; accuracy may be optimistic",
        "cases": len(rows),
        "scored": len(scored),
        "extraction_failed": sum(r["status"] == "extraction_failed" for r in rows),
        "not_extracted": sorted(r["id"] for r in rows if r["status"] == "not_extracted"),
        "awaiting_relabel": sum(bool(r.get("awaiting_relabel")) for r in rows),
        "labels": dict(Counter(r["label"] for r in scored)),
        "summary": summary,
        "per_source": per_source,
        "confusion": confusion,
        "rows": [{k: r.get(k) for k in ("id", "repo", "source", "label", "status", "raw_signals", "decisions")} for r in rows],
    }


def _summarise(rows: list[dict[str, Any]], policy: str) -> dict[str, Any]:
    n = len(rows)
    actions = [r["decisions"][policy][0] for r in rows]
    scores = [score_case(a, r["decisions"][policy][1] or "", r["label"]) for a, r in zip(actions, rows, strict=True)]
    ok = sum(s["action_acceptable"] for s in scores)
    harmful = sum(s["masked"] for s in scores)
    with_cause = [r for r in rows if r["decisions"][policy][1] is not None]
    cause_ok = sum(r["decisions"][policy][1] == r["label"] for r in with_cause)
    escalations = sum(a == "escalate" for a in actions)
    return {
        "n": n, "action_correct": ok, "action_accuracy": ok / n if n else 0.0,
        "action_accuracy_ci": wilson_interval(ok, n) if n else (0.0, 0.0),
        "harmful": harmful, "harmful_rate": harmful / n if n else 0.0,
        "harmful_rate_ci": wilson_interval(harmful, n) if n else (0.0, 0.0),
        "escalations": escalations,
        "cause_correct": cause_ok if with_cause else None,
        "cause_accuracy": cause_ok / len(with_cause) if with_cause else None,
        "actions": dict(Counter(actions)),
    }


def _confusion(rows: list[dict[str, Any]], policy: str) -> dict[str, dict[str, int]]:
    table: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in rows:
        table[r["label"]][str(r["decisions"][policy][1])] += 1
    return {k: dict(v) for k, v in table.items()}


def print_report(report: dict[str, Any]) -> None:
    print(f"{report['scored']} scored of {report['cases']} cases; {report['extraction_failed']} extraction failures; "
          f"{report['awaiting_relabel']} held out awaiting human relabel")
    if report.get("not_extracted"):
        print(f"PRELIMINARY: {len(report['not_extracted'])} cases not extracted yet (not scored): "
              + ", ".join(report["not_extracted"]))
    print(f"labels: {report['labels']}\n")
    print(f"{'policy':<15}{'right action':>18}{'harmful action':>20}{'cause right':>16}{'escalated':>11}")
    for p, s in report["summary"].items():
        cause = f"{s['cause_correct']}/{s['n']} {s['cause_accuracy']:.0%}" if s["cause_accuracy"] is not None else "-"
        print(f"{p:<15}{s['action_correct']:>6}/{s['n']:<4}{s['action_accuracy']:>6.0%}"
              f"{s['harmful']:>9}/{s['n']:<4}{s['harmful_rate']:>5.0%}{cause:>18}{s['escalations']:>9}")
    print("\ncause accuracy per source:")
    for src, d in report["per_source"].items():
        print(f"  {src:<8}" + "".join(
            f"{p}: {d[p]['cause_accuracy']:.0%} (n={d[p]['n']})   " if d[p]["cause_accuracy"] is not None else ""
            for p in d))
    print("\nconfusion (rows = true label, columns = diagnosis), fitted:")
    for label, row in report["confusion"]["fitted"].items():
        print(f"  {label:<11} {dict(sorted(row.items()))}")
    print(f"\nlimitation: {report['limitation']}")


def _rounded(probs: dict[str, float]) -> dict[str, float]:
    keys = list(probs)
    out = {k: round(probs[k], 4) for k in keys}
    out[keys[-1]] = round(1 - sum(out[k] for k in keys[:-1]), 4)
    return out


def render_section(spec: DomainSpec, rows: list[dict[str, Any]]) -> str:
    def flow(mapping: dict[str, Any]) -> str:
        return "{" + ", ".join(f"{k}: {v}" for k, v in mapping.items()) + "}"

    counts = Counter(r["label"] for r in rows)
    out = [
        "ci:",
        "  # FITTED, preliminary: repo-grouped CV only, no independent test set",
        f"  # Fitted by src/eval/ci_benchmark.py on {len(rows)} scored corpus cases (add-one smoothing,",
        "  # uniform priors, log_coverage uninformative). See results/ci_benchmark/report.json.",
        "  # Regenerate:  python -m src.eval.ci_benchmark evaluate --write-weights",
        f"  # Cases per label: {flow(dict(sorted(counts.items())))}",
        "  # Shazil approved the single `default` tier loss policy on 2026-10-27.",
        "  enabled: true",
        "  hypotheses: [" + ", ".join(spec.causes) + "]",
        "  # Uniform priors: the corpus mix is not a real-world base rate.",
        "  priors: " + flow(_rounded(spec.priors)),
        "  groups:",
    ]
    width = max(len(h) for h in spec.hypotheses) + 1
    for name, g in spec.groups.items():
        out.append(f"    {name}:")
        out.append("      states: [" + ", ".join(g.states) + "]")
        out.append("      likelihoods:")
        if name == "log_coverage":
            out.append("        # Equal likelihoods make coverage non-discriminating; truncation does not imply a cause.")
        for h in spec.hypotheses:
            out.append(f"        {(h + ':').ljust(width)} {flow(_rounded(g.likelihoods[h]))}")
    out += [
        "  actions:",
        "    rerun: [flaky, infra]   # a transient infra failure is fixed by a rerun",
        "    auto-fix: [dependency]",
        "",
    ]
    return "\n".join(out)


def write_section(text: str, weights_path: Path = DEFAULT_WEIGHTS_PATH) -> None:
    current = weights_path.read_text(encoding="utf-8")
    start = current.index("\nci:\n") + 1
    end = current.index("\nfix_gate:\n") + 1
    weights_path.write_text(current[:start] + text + "\n" + current[end:], encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("extract", "evaluate"))
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    parser.add_argument("--cached-only", action="store_true",
                        help="extract: use saved LLM results only; uncached cases are reported as not extracted")
    parser.add_argument("--write-weights", action="store_true",
                        help="evaluate: write fitted CI tables into src/core/weights.yaml")
    args = parser.parse_args(argv)
    if args.command == "extract":
        _write_jsonl(args.out / "evidence.jsonl", extract(args.out, args.cached_only))
        return 0
    rows = read_jsonl(args.out / "evidence.jsonl")
    report = evaluate(rows)
    (args.out / "report.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print_report(report)
    if args.write_weights:
        scored = [r for r in rows if r["status"] == "ok" and not r.get("awaiting_relabel")]
        if not scored:
            print("refusing to write weights: no scored CI rows available")
            return 1
        hand_base = ConfidenceEngine(weights_path=HAND_WEIGHTS_PATH).weights.domain("ci")
        spec = fit_ci_tables(scored, hand_base)
        write_section(render_section(spec, scored))
        ConfidenceEngine()  # written file must load and validate
        print(f"wrote fitted ci tables to {DEFAULT_WEIGHTS_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

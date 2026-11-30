# TriageCore developer commands. Run from the repo root.
# Override the interpreter if needed, e.g.  make test PY=python3

PY ?= .venv/bin/python

.PHONY: help setup test test-engine lint weights sensitivity eval api ui verify \
	qa-validate qa-collect qa-fit qa-test ci-extract ci-bench

help:
	@echo "setup test test-engine lint weights sensitivity eval api ui verify"
	@echo "benchmark: qa-validate qa-collect qa-fit qa-test ci-extract ci-bench (see docs/evaluation.md)"

setup:
	python3 -m venv .venv
	$(PY) -m pip install -e ".[dev]"
	$(PY) -m playwright install chromium
	cd frontend && npm install

test:
	$(PY) -m pytest -q

test-engine:
	$(PY) -m pytest -q tests/test_engine.py

lint:
	$(PY) -m ruff check src tests

weights:
	$(PY) -m src.core.weights

sensitivity:
	$(PY) -m src.core.sensitivity

eval:
	$(PY) -m src.eval.evaluate

api:
	$(PY) -m uvicorn src.api.app:app --port 8000

ui:
	cd frontend && npm run dev

verify: test weights
	cd frontend && npm run lint && npm run build

# --- Benchmarks (results/qa_benchmark, results/ci_benchmark) -----------------------------------
# QA: validate mutants (no LLM) -> collect evidence (Groq) -> fit + leave-one-app-out -> held-out test.
qa-validate:
	$(PY) -m src.eval.qa_benchmark validate

qa-collect:
	GROQ_MAX_WAIT_SECONDS=600 $(PY) -m src.eval.qa_benchmark collect

qa-fit:
	$(PY) -m src.eval.qa_fit

qa-test:
	$(PY) -m src.eval.qa_benchmark validate --split test
	GROQ_MAX_WAIT_SECONDS=600 $(PY) -m src.eval.qa_benchmark collect --split test
	$(PY) -m src.eval.qa_fit --frozen --evidence results/qa_benchmark/evidence_test.jsonl --out results/qa_benchmark/report_test.json

# CI: LLM fact extraction over the reviewed corpus (cached), then fit + grouped evaluation.
ci-extract:
	GROQ_MAX_WAIT_SECONDS=600 $(PY) -m src.eval.ci_benchmark extract

ci-bench:
	$(PY) -m src.eval.ci_benchmark evaluate

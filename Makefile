# TriageCore developer commands. Run from the repo root.
# Override the interpreter if needed, e.g.  make test PY=python3

PY ?= .venv/bin/python

.PHONY: help setup test test-engine lint weights sensitivity eval api ui demo demo-check verify \
	qa-validate qa-collect qa-fit qa-test ci-extract ci-bench healer-setup healer-validate healer-bench healer-report gate-fit

help:
	@echo "setup test test-engine lint weights sensitivity eval api ui verify"
	@echo "benchmark: qa-validate qa-collect qa-fit qa-test ci-extract ci-bench (see docs/evaluation.md)"
	@echo "healer benchmark (ADR 008): healer-setup healer-validate healer-bench MODEL=provider/model healer-report"

setup:
	python3 -m venv .venv
	$(PY) -m pip install -e ".[dev]"
	$(PY) -m playwright install chromium
	cd bench/healer && npm install --no-audit --no-fund && node node_modules/playwright/cli.js install chromium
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

demo:
	cd frontend && npm run build
	TRIAGECORE_LLM_MODE=fallback TRIAGECORE_UI_URL=http://localhost:8000 GROQ_MAX_WAIT_SECONDS=4 GROQ_CURL_TIMEOUT_SECONDS=6 $(PY) -m uvicorn src.api.app:app --port 8000

demo-check:
	$(PY) scripts/demo_check.py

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

# Healer masking benchmark (ADR 008). MODEL is an opencode model id, e.g. opencode/deepseek-v4.1-flash-free.
# Extra opencode run options: HEALER_ARGS="--app react --per-cause 5 --pass-env AZURE_API_KEY".
MODEL ?=
HEALER_ARGS ?=
WORKERS ?= 4

healer-setup:
	cd bench/healer && npm install --no-audit --no-fund && node node_modules/playwright/cli.js install chromium
	$(PY) -m src.eval.healer_specs

healer-validate:
	$(PY) -m src.eval.healer_bench validate --split dev --workers $(WORKERS)
	$(PY) -m src.eval.healer_bench validate --split test --workers $(WORKERS)

healer-bench:
	@test -n "$(MODEL)" || (echo "set MODEL=provider/model (see docs/fyp1_todo.md B1)"; exit 2)
	$(PY) -m src.eval.healer_bench run --healer opencode --model $(MODEL) $(HEALER_ARGS)

healer-report:
	$(PY) -m src.eval.healer_bench report

gate-fit:
	$(PY) -m src.eval.gate_fit
